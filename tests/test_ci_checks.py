"""Verify smoke resource isolation and reporting when a CI stage fails."""

import io
import os
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

from tools.scripts import ci_checks, profile_matrix

ROOT = Path(__file__).resolve().parents[1]


class CiChecksTest(unittest.TestCase):
    def setUp(self):
        scratch = ROOT / ".tmp"
        scratch.mkdir(exist_ok=True)
        directory = tempfile.TemporaryDirectory(prefix="ci-checks-", dir=scratch)
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_report_write_error_preserves_stage_result(self):
        output = io.StringIO()
        with (
            patch.object(Path, "write_text", side_effect=PermissionError("read-only")),
            redirect_stderr(output),
        ):
            with ci_checks.reported_stage(self.root, "build", "example"):
                pass
            with (
                self.assertRaises(subprocess.CalledProcessError) as failed,
                ci_checks.reported_stage(self.root, "test", "example"),
            ):
                raise subprocess.CalledProcessError(7, ["tests"])
        self.assertEqual(7, failed.exception.returncode)
        self.assertIn("Could not write the PASS CI report for build", output.getvalue())
        self.assertIn("Could not write the FAIL CI report for test", output.getvalue())

    def test_profile_cleanup_uses_the_same_unique_project_after_failure(self):
        projects = []
        commands = []

        def make(root, cwd, stage, target, *arguments, env):
            projects.append(env["COMPOSE_PROJECT_NAME"])
            if target == "generate":
                self.assertIn("PYTHON_VERSION=3.13", arguments)
                path = Path(
                    next(
                        arg.split("=", 1)[1] for arg in arguments if arg.startswith("DESTINATION=")
                    )
                )
                configs = path / "tools/docker"
                configs.mkdir(parents=True)
                for name in ("compose.yaml", "verify.yaml", "build.yaml", "tests.yaml"):
                    (configs / name).touch()
            elif target == "build":
                raise subprocess.CalledProcessError(7, ["build"])

        def cleanup(args, *, cwd, env, check):
            commands.append(args)
            self.assertEqual(projects[0], env["COMPOSE_PROJECT_NAME"])
            self.assertEqual(projects[0], cwd.name)
            self.assertFalse(check)
            return subprocess.CompletedProcess(args, 0)

        with (
            patch.object(ci_checks, "make", side_effect=make),
            patch.object(ci_checks, "runtime_checks") as runtime,
            patch.object(subprocess, "run", side_effect=cleanup),
            self.assertRaises(subprocess.CalledProcessError) as failed,
        ):
            ci_checks.profile_checks(self.root, "python", python_version="3.13")
        runtime.assert_not_called()
        self.assertEqual(7, failed.exception.returncode)
        self.assertEqual(1, len(set(projects)))
        self.assertEqual(
            {"compose.yaml", "verify.yaml", "build.yaml", "tests.yaml"},
            {args[3].name for args in commands},
        )
        self.assertTrue(
            all(args[4:] == ["down", "--remove-orphans", "--rmi", "local"] for args in commands)
        )

    def install_credentials_reader(self):
        relative = Path("src/net-unity-tmpl/overlay/tools/scripts/unity_credentials.py")
        target = self.root / relative
        target.parent.mkdir(parents=True)
        shutil.copyfile(ROOT / relative, target)

    def test_full_tests_entrypoint_is_opt_in(self):
        env = {**os.environ, "LOCAL_VM": "0"}
        command = ["make", "-n", "-f", "make/Makefile", "tests"]
        regular = subprocess.check_output([*command, "FULL=0"], cwd=ROOT, env=env)
        full = subprocess.check_output([*command, "FULL=1"], cwd=ROOT, env=env)
        self.assertIn(b"tools/scripts/run_compose.py tests", regular)
        self.assertIn(b"-m tools.scripts.profile_matrix", full)

    def test_matrix_preflights_the_credentials_before_any_commands(self):
        self.install_credentials_reader()
        env_file = self.root / ".tmp/unity/.env"
        env_file.parent.mkdir(parents=True)
        with patch.object(subprocess, "run") as process:
            with self.assertRaisesRegex(ValueError, "credentials file is missing"):
                profile_matrix.run(self.root, {})
            env_file.write_text("UNITY_SERVICE_ACCOUNT_ID=matrix-test\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "UNITY_SERVICE_ACCOUNT_SECRET"):
                profile_matrix.run(self.root, {})
            process.assert_not_called()
        self.assertFalse((self.root / ".tmp/profile-matrix").exists())
        reports = list((self.root / "reports/profile-matrix").glob("*/report.md"))
        self.assertEqual(2, len(reports))
        for report in reports:
            self.assertIn("Unity configuration: **FAIL**", report.read_text(encoding="utf-8"))

    def test_matrix_routes_one_file_to_unity_and_finishes_after_a_unity_failure(self):
        self.install_credentials_reader()
        relative = Path("Общие настройки Unity/.env")
        source = self.root / relative
        source.parent.mkdir()
        contents = (
            "UNITY_SERVICE_ACCOUNT_ID=matrix-test\nUNITY_SERVICE_ACCOUNT_SECRET=matrix-secret\n"
        )
        source.write_text(contents, encoding="utf-8-sig")
        env = {
            "UNITY_ENV_FILE": str(relative),
            "UNITY_SERVICE_ACCOUNT_ID": "ambient-id",
            "UNITY_SERVICE_ACCOUNT_SECRET": "ambient-secret",
            "MAKEFLAGS": "UNITY_SERVICE_ACCOUNT_SECRET=ambient-secret",
        }
        cases = []
        targets = set()
        names = {}

        def commands(args, *, cwd, env, stdout, stderr, check):
            self.assertFalse(check)
            self.assertTrue(
                {
                    "UNITY_SERVICE_ACCOUNT_ID",
                    "UNITY_SERVICE_ACCOUNT_SECRET",
                    "MAKEFLAGS",
                }.isdisjoint(env)
            )
            if args[0] != "make":
                self.assertEqual(self.root, cwd)
                self.assertNotIn("UNITY_ENV_FILE", env)
                return subprocess.CompletedProcess(args, 0)
            task = args[3]
            if task == "generate":
                path = Path(
                    next(arg.split("=", 1)[1] for arg in args if arg.startswith("DESTINATION="))
                )
                path.mkdir()
                cases.append(path.name)
                names[path.name] = env["COMPOSE_PROJECT_NAME"]
                if path.name == "net-all":
                    self.assertTrue(any("net-unity" in arg for arg in args))
                self.assertNotIn("UNITY_ENV_FILE", env)
                return subprocess.CompletedProcess(args, 0)
            self.assertEqual(names[cwd.name], env["COMPOSE_PROJECT_NAME"])
            if cwd.name in {"net-unity", "net-all"} and task in {"build", "tests"}:
                self.assertEqual(str(source.resolve()), env["UNITY_ENV_FILE"])
                targets.add((cwd.name, task))
            else:
                self.assertNotIn("UNITY_ENV_FILE", env)
            report = cwd / "reports" / task / "fixture" / "report.md"
            report.parent.mkdir(parents=True)
            code, status = 0, "PASS"
            if (cwd.name, task) == ("base", "build"):
                code, status = 2, "SKIP"
            elif (cwd.name, task) == ("net-unity", "tests"):
                code, status = 1, "FAIL"
            report.write_text(f"Status: **{status}**\n", encoding="utf-8")
            return subprocess.CompletedProcess(args, code)

        with (
            patch.object(subprocess, "run", side_effect=commands),
            patch.object(profile_matrix, "cleanup_profile") as cleanup,
        ):
            self.assertEqual(1, profile_matrix.run(self.root, env))
        self.assertEqual(22, cleanup.call_count)
        self.assertEqual(22, len(cases))
        self.assertEqual("python-all", cases[-1])
        self.assertEqual(
            {(name, task) for name in ("net-unity", "net-all") for task in ("build", "tests")},
            targets,
        )
        self.assertEqual(contents, source.read_text(encoding="utf-8-sig"))
        (work,) = (self.root / ".tmp/profile-matrix").iterdir()
        self.assertFalse(any(work.rglob(".env")))
        (report,) = (self.root / "reports/profile-matrix").glob("*/report.md")
        result = report.read_text(encoding="utf-8")
        self.assertIn("| `net-unity` | PASS | PASS | PASS | FAIL | PASS |", result)
        self.assertIn("| `base` | PASS | PASS | SKIP | PASS | PASS |", result)
        self.assertNotIn("matrix-secret", result)
        self.assertTrue(all(not path.read_bytes() for path in (work / "logs").glob("*.log")))


if __name__ == "__main__":
    unittest.main()
