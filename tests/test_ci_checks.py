"""Verify smoke resource isolation and reporting when a CI stage fails."""

import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

from tools.checks import ci_checks, profile_matrix
from tools.checks.check_progress import CheckProgress

ROOT = Path(__file__).resolve().parents[1]


class CiChecksTest(unittest.TestCase):
    def setUp(self):
        scratch = ROOT / "builds/tmp/tests"
        scratch.mkdir(parents=True, exist_ok=True)
        directory = tempfile.TemporaryDirectory(prefix="ci-checks-", dir=scratch)
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_report_write_error_preserves_stage_result(self):
        output = io.StringIO()
        with (
            patch.object(Path, "write_text", side_effect=PermissionError("read-only")),
            redirect_stderr(output),
        ):
            with (
                self.assertRaises(PermissionError),
                ci_checks.reported_stage(self.root, "build", "example"),
            ):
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

        def cleanup(args, *, cwd, env, check, timeout):
            commands.append(args)
            self.assertEqual(projects[0], env["COMPOSE_PROJECT_NAME"])
            self.assertEqual(projects[0], cwd.name)
            self.assertFalse(check)
            self.assertEqual(120, timeout)
            return subprocess.CompletedProcess(args, 0)

        with (
            patch.object(ci_checks, "make", side_effect=make),
            patch.object(ci_checks, "runtime_checks") as runtime,
            patch.object(ci_checks, "run_command", side_effect=cleanup),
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

    def test_runtime_health_checks_component_identity(self):
        state = {"Publishers": [{"URL": "127.0.0.1", "TargetPort": 8080, "PublishedPort": 12345}]}
        expected = {"status": "ok", "project": "{project}", "component": "orders"}
        with patch.object(ci_checks, "urlopen") as opener:
            response = opener.return_value.__enter__.return_value
            response.status = 200
            response.read.return_value = b'{"status":"ok","project":"fixture","component":"other"}'
            self.assertFalse(ci_checks.endpoint_ready(state, 8080, "/health", expected, "fixture"))
            response.read.return_value = b'{"status":"ok","project":"fixture","component":"orders"}'
            self.assertTrue(ci_checks.endpoint_ready(state, 8080, "/health", expected, "fixture"))

    def test_local_release_checks_use_the_full_matrix_and_local_images(self):
        source = self.root / "shared keys" / ".env"
        environment = {
            "GITHUB_API_TOKEN": "fixture",
            "GITVERSE_API_TOKEN": "fixture",
            "GITFLIC_API_TOKEN": "fixture",
            "UNITY_SERVICE_ACCOUNT_SECRET": "fixture",
            "PUBLISH_ENV_FILE": "fixture",
            "MAKEFLAGS": "fixture",
            "COMPOSE_FILE": "fixture",
            "UNITY_ENV_FILE": str(source),
            "PYTHON_VERSION": "3.13",
        }
        with (
            patch.object(ci_checks, "require_release_tools", return_value={}),
            patch.object(ci_checks, "check_inventory") as inventory,
            patch.object(ci_checks, "check_whitespace") as whitespace,
            patch.object(ci_checks, "make") as make,
            patch.object(ci_checks, "portable_checks") as native,
            patch.object(ci_checks, "profile_checks") as profiles,
            patch.object(ci_checks, "command") as compose,
            patch.object(ci_checks, "cleanup_profile") as cleanup,
            patch.object(ci_checks.platform, "system", return_value="Windows"),
        ):
            ci_checks.local_release_checks(self.root, environment)

        self.assertEqual(
            [
                ("verify", "CONFIG=Release"),
                ("tests", "FULL=1", "CONFIG=Release"),
                ("build", "CONFIG=Release"),
            ],
            [call.args[3:] for call in make.call_args_list],
        )
        self.assertEqual(
            [
                ("dotnet",),
                ("python",),
                ("python",),
                ("mkdocs-site",),
                ("ansible",),
                ("salt",),
                ("roadmap",),
            ],
            [call.args[1:] for call in profiles.call_args_list],
        )
        self.assertEqual("3.13", profiles.call_args_list[2].kwargs["python_version"])
        self.assertEqual(
            [
                ("build", "wheel"),
                ("run", "--rm", "wheel"),
                ("build", "--pull", "--no-cache", "browser"),
                ("run", "--rm", "browser"),
            ],
            [call.args[8:] for call in compose.call_args_list],
        )
        for call in (
            inventory.call_args,
            whitespace.call_args,
            *make.call_args_list,
            native.call_args,
            *profiles.call_args_list,
            *compose.call_args_list,
        ):
            settings = call.kwargs["env"]
            self.assertTrue(
                (set(environment) - {"UNITY_ENV_FILE"}).isdisjoint(settings),
                "Publication credentials or ambient overrides reached a local check",
            )
            self.assertEqual("1", settings["COMPOSE_DISABLE_ENV_FILE"])
            self.assertEqual(
                inventory.call_args.kwargs["env"]["COMPOSE_PROJECT_NAME"],
                settings["COMPOSE_PROJECT_NAME"],
            )
            if call == make.call_args_list[1]:
                self.assertEqual(str(source.resolve()), settings["UNITY_ENV_FILE"])
            else:
                self.assertNotIn("UNITY_ENV_FILE", settings)
        cleanup.assert_called_once()
        (skip,) = (self.root / "reports" / "ci").glob("*/report.md")
        self.assertIn("Status: **SKIP**", skip.read_text(encoding="utf-8"))

    def test_local_release_checks_block_build_after_matrix_failure(self):
        with (
            patch.object(ci_checks, "require_release_tools", return_value={}),
            patch.object(ci_checks, "check_inventory"),
            patch.object(ci_checks, "check_whitespace"),
            patch.object(ci_checks, "portable_checks"),
            patch.object(
                ci_checks, "make", side_effect=[None, subprocess.CalledProcessError(1, ["tests"])]
            ) as make,
            patch.object(ci_checks, "profile_checks") as profiles,
            patch.object(ci_checks, "command") as compose,
            patch.object(ci_checks, "cleanup_profile") as cleanup,
            self.assertRaises(subprocess.CalledProcessError),
        ):
            ci_checks.local_release_checks(self.root, {})
        self.assertEqual(2, make.call_count)
        profiles.assert_not_called()
        compose.assert_not_called()
        cleanup.assert_called_once()

    def test_full_tests_entrypoint_is_opt_in(self):
        env = {**os.environ, "LOCAL_VM": "0"}
        command = ["make", "-n", "-f", "make/Makefile", "tests"]
        regular = subprocess.check_output([*command, "FULL=0"], cwd=ROOT, env=env)
        full = subprocess.check_output([*command, "FULL=1"], cwd=ROOT, env=env)
        self.assertIn(b"tools/scripts/run_compose.py tests", regular)
        self.assertIn(b"-m tools.checks.profile_matrix", full)

    def test_root_make_keeps_dotenv_out_of_compose(self):
        (self.root / "make").mkdir()
        (self.root / "tools/docker").mkdir(parents=True)
        (self.root / "tools/docker/compose.yaml").touch()
        (self.root / ".env").write_text("GITHUB_API_TOKEN=fixture-token\n", encoding="utf-8")
        for name in ("Makefile", "common.mk"):
            shutil.copyfile(ROOT / "make" / name, self.root / "make" / name)
        (self.root / "probe.mk").write_text(
            'probe:\n\t@"$(PYTHON)" -c "import os; '
            "print(os.environ.get('COMPOSE_DISABLE_ENV_FILE')); "
            "print(os.environ.get('COMPOSE_ENV_FILES'))\"\n",
            encoding="utf-8",
        )
        command = ["make", "-f", "make/Makefile", "-f", "probe.mk", f"PYTHON={sys.executable}"]
        ambient = {**os.environ, "COMPOSE_DISABLE_ENV_FILE": "0", "COMPOSE_ENV_FILES": ".env"}
        output = subprocess.check_output([*command, "probe"], cwd=self.root, env=ambient)
        self.assertEqual([b"1", b"None"], output.strip().splitlines())
        for target in ("up", "down"):
            output = subprocess.check_output([*command, "-n", target], cwd=self.root)
            self.assertIn(b"docker compose", output)
            self.assertNotIn(b"--env-file", output)
        shutil.copyfile(ROOT / "src/base-tmpl/make/Makefile", self.root / "make/Makefile")
        output = subprocess.check_output([*command, "-n", "up"], cwd=self.root)
        self.assertIn(b"--env-file .env", output)

    def test_matrix_preflights_the_credentials_before_any_commands(self):
        self.install_credentials_reader()
        env_file = self.root / ".env"
        with patch.object(subprocess, "run") as process:
            with self.assertRaisesRegex(ValueError, "credentials file is missing"):
                profile_matrix.run(self.root, {})
            env_file.write_text("UNITY_SERVICE_ACCOUNT_ID=matrix-test\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "UNITY_SERVICE_ACCOUNT_SECRET"):
                profile_matrix.run(self.root, {})
            process.assert_not_called()
        self.assertFalse((self.root / ".tmp/profile-matrix").exists())
        reports = [self.root / "reports/full.md"]
        self.assertEqual(1, len(reports))
        for report in reports:
            self.assertIn("Unity configuration: **FAIL**", report.read_text(encoding="utf-8"))

    def test_shared_root_dotenv_survives_recreating_temporary_projects(self):
        self.install_credentials_reader()
        source = self.root / ".env"
        contents = (
            "UNITY_SERVICE_ACCOUNT_ID=matrix-test\nUNITY_SERVICE_ACCOUNT_SECRET=matrix-secret\n"
            "GITHUB_API_TOKEN=fixture-gh\nGITVERSE_API_TOKEN=fixture-gv\nGITFLIC_API_TOKEN=fixture-gf\n"
        )
        source.write_text(contents, encoding="utf-8-sig")

        def logged_catalog(command, cwd, env, log):
            report = cwd / "reports/tests.md"
            report.parent.mkdir(parents=True, exist_ok=True)
            report.write_text("# tests\n\nStatus: **PASS**\n\nExit code: 0\n", encoding="utf-8")
            return 0

        def finish_profile(root, work, name, selection, env, unity_file):
            self.assertIsNone(work)
            return dict.fromkeys(profile_matrix.STAGES, "PASS")

        with (
            patch.object(
                profile_matrix, "selections", return_value={"net-unity": ["PROFILE=net-unity"]}
            ),
            patch.object(profile_matrix, "logged_call", side_effect=logged_catalog) as logged,
            patch.object(profile_matrix, "replace_projects"),
            patch.object(profile_matrix, "profile", side_effect=finish_profile) as profile,
        ):
            for _ in range(2):
                self.assertEqual(0, profile_matrix.run(self.root, {}))
                self.assertEqual(source.resolve(), profile.call_args.args[-1])
                self.assertEqual("1", logged.call_args.args[2]["COMPOSE_DISABLE_ENV_FILE"])
                self.assertFalse((self.root / ".tmp").exists())
                self.assertEqual(contents, source.read_text(encoding="utf-8-sig"))

    def test_local_stages_ignore_concurrent_foreign_profile_and_cleanup(self):
        from tools.checks import check_progress

        progress = CheckProgress(self.root, validator=check_progress.release_evidence)

        def build():
            ci_checks.write_stage_report(self.root, "Catalog build", "Make", "PASS", "Complete")
            ci_checks.write_stage_report(
                self.root, "clean up python", "Compose", "FAIL", "Another run"
            )
            for folder in ("build/host", "profile-matrix/first/profiles/base/build/check"):
                report = self.root / "reports" / folder / "report.md"
                report.parent.mkdir(parents=True)
                report.write_text("# build\nStatus: **PASS**\nExit code: 0\n", encoding="utf-8")

        progress.run("catalog build", build)
        self.assertFalse((self.root / "stages.json").exists())
        self.assertEqual(len(progress.records["catalog build"]["reports"]), 2)

    def test_new_attempt_reruns_every_check_without_loading_saved_state(self):
        state = self.root / "state.json"
        progress = CheckProgress(self.root)
        report = self.root / "reports" / "fixture" / "report.md"
        count = 0

        def check():
            nonlocal count
            count += 1
            if report.exists():
                report.unlink()
            result = report.with_name(f"attempt-{count}") / "report.md"
            result.parent.mkdir(parents=True)
            result.write_text("Status: **PASS**\n", encoding="utf-8")
            return count

        self.assertEqual(1, progress.run("stage", check))
        state.write_bytes(b"malformed legacy progress")
        progress = CheckProgress(self.root)
        self.assertEqual(2, progress.run("stage", check))
        self.assertEqual(b"malformed legacy progress", state.read_bytes())
        self.assertEqual(
            ["reports/fixture/attempt-2/report.md"], list(progress.records["stage"]["reports"])
        )
        self.assertEqual(3, progress.run("stage", check))

    def test_release_host_python_minimum_does_not_bypass_version_validation(self):
        (self.root / "VERSION").write_text("invalid", encoding="utf-8")
        for version, reason in (
            ((3, 10, 14), r"Python 3\.11 or later"),
            ((3, 11, 9), "VERSION invalid"),
            ((3, 12, 0), "VERSION invalid"),
            ((3, 13, 1), "VERSION invalid"),
        ):
            with (
                self.subTest(version=version),
                patch.object(sys, "version_info", version),
                self.assertRaisesRegex(ValueError, reason),
            ):
                ci_checks.require_release_tools(self.root, {}, self.root / ".env")

    def test_automatic_editor_and_override_require_the_actual_version_and_module(self):
        editor = self.root / "host path" / "Editor"
        editor.parent.mkdir()
        editor.write_bytes(b"fixture")
        required = ci_checks.DEFAULT_VERSIONS["UnityVersion"]
        item = {"version": required, "location": str(editor), "moduleNames": ["Linux"]}
        settings = {"UNITY_EDITOR_PATH": str(editor)}
        actual = ci_checks.editor_identity([item], settings)
        self.assertEqual(required, actual["editor"])
        self.assertEqual(actual, ci_checks.editor_identity([item], {}))
        with self.assertRaisesRegex(ValueError, "must match"):
            ci_checks.editor_identity([{**item, "version": "2022.3.1f1"}], settings)
        with (
            patch.object(ci_checks.platform, "system", return_value="Windows"),
            self.assertRaisesRegex(ValueError, "Linux"),
        ):
            ci_checks.editor_identity([{**item, "moduleNames": []}], settings)
        editor.write_bytes(b"another editor at the same path")
        self.assertNotEqual(actual, ci_checks.editor_identity([item], settings))

    def test_release_checks_reject_records_from_previous_attempt(self):
        progress = CheckProgress(self.root)
        progress.records["inventory"] = {}
        with (
            patch.object(ci_checks, "require_release_tools") as tools,
            self.assertRaisesRegex(ValueError, "fresh check evidence"),
        ):
            ci_checks.local_release_checks(self.root, {}, progress=progress)
        tools.assert_not_called()

    def test_release_evidence_uses_only_attempt_directory(self):
        from tools.checks.check_progress import evidence_directory

        scripts = self.root / "tools/scripts"
        scripts.mkdir(parents=True)
        (scripts / "layout.py").write_text(
            "def session_directory(root, prefix): pass\n", encoding="utf-8"
        )
        first = CheckProgress(self.root)
        second = CheckProgress(self.root)
        self.assertEqual(self.root / "builds/tmp", first.area.parent)
        self.assertNotEqual(first.area, second.area)
        env = {
            "TEMPLATE_EVIDENCE": "1",
            "TEMPLATE_EVIDENCE_DIR": first.area.relative_to(self.root).as_posix(),
        }
        self.assertEqual(first.area, evidence_directory(self.root, env))
        for path in ("../escape", "builds/projects", "builds/tmp/e-0123456789ab/../logs"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                evidence_directory(self.root, {**env, "TEMPLATE_EVIDENCE_DIR": path})
        with self.assertRaises(ValueError):
            evidence_directory(self.root, {"TEMPLATE_EVIDENCE": "1"})
        self.assertEqual(self.root, evidence_directory(self.root, {}))

    def test_each_worker_cycle_must_have_its_own_stopping_event(self):
        started = b"2026-01-03T00:01:10.000000000Z"
        case = self.root / "named"
        case.mkdir()
        reports = [
            {"Service": "worker", "State": "running", "Health": "healthy"},
            {"Service": "worker", "State": "exited", "ExitCode": 0, "ID": "e" * 12},
        ]
        calls = []

        def docker(args, **kwargs):
            calls.append(args)
            if "config" in args:
                return subprocess.CompletedProcess(args, 0, b'{"services":{"worker":{}}}')
            if "inspect" in args:
                return subprocess.CompletedProcess(args, 0, started)
            self.assertEqual(["docker", "logs", "--since", started.decode(), "e" * 12], args)
            output = b"Worker started"
            if calls.count(args) == 1:
                output += b"\nWorker stopped"
            return subprocess.CompletedProcess(args, 0, output)

        with (
            patch.object(
                ci_checks, "compose_status", side_effect=[[item] for item in reports * 2] + [[]]
            ),
            patch.object(ci_checks, "run_command", side_effect=docker),
            patch.object(ci_checks, "make") as make,
            self.assertRaisesRegex(ValueError, "startup and shutdown"),
        ):
            ci_checks.runtime_checks(self.root, case, "python", {"worker": None}, {})
        self.assertEqual(
            ["ENV=local_docker", "ENV=local", "ENV=local_docker"],
            [call.args[4] for call in make.call_args_list if call.args[3] == "down"],
        )

    def test_matrix_requires_coverage_and_real_unity_counts(self):
        from tools.checks import check_progress

        with self.assertRaises(ValueError):
            check_progress.require_coverage(
                "# Catalog Python coverage\nStatus: **PASS**\nLines: 90%\n"
            )
        for value in ("0/0", "1/2", "2/2"):
            with self.subTest(counts=value):
                line = f"Unity NUnit: {value} passed; 0 failed.\n"
                if value == "2/2":
                    profile_matrix.require_unity_results("net-all", line)
                else:
                    with self.assertRaises(ValueError):
                        profile_matrix.require_unity_results("net-all", line)

    def test_failure_on_the_21st_profile_restarts_all_22_profiles_and_catalog(self):
        self.install_credentials_reader()
        (self.root / ".env").write_text(
            "UNITY_SERVICE_ACCOUNT_ID=fixture\nUNITY_SERVICE_ACCOUNT_SECRET=fixture\n",
            encoding="utf-8",
        )
        environment = {
            "TEMPLATE_EVIDENCE": "1",
            "TEMPLATE_EVIDENCE_DIR": "builds/tmp/e-0123456789ab",
        }
        scripts = self.root / "tools/scripts"
        scripts.mkdir(parents=True)
        (scripts / "layout.py").write_text("def session_directory(): pass", encoding="utf-8")
        from tools.checks.check_progress import release_evidence

        progress = CheckProgress(self.root, validator=release_evidence)
        output = progress.area
        environment["TEMPLATE_EVIDENCE_DIR"] = output.relative_to(self.root).as_posix()
        cases = profile_matrix.selections()
        self.assertEqual(len(cases), 22)
        run_count = 0
        visited = []

        def catalog(command, cwd, env, log):
            nonlocal run_count
            run_count += 1
            log.write_text("fixture", encoding="utf-8")
            self.assertEqual(env["TEMPLATE_EVIDENCE_DIR"], environment["TEMPLATE_EVIDENCE_DIR"])
            report = output / "reports" / "tests" / str(run_count) / "report.md"
            report.parent.mkdir(parents=True, exist_ok=True)
            report.write_text("# tests\nStatus: **PASS**\nExit code: 0\n", encoding="utf-8")
            coverage = output / "reports" / "catalog-coverage" / str(run_count) / "report.md"
            coverage.parent.mkdir(parents=True, exist_ok=True)
            coverage.write_text(
                "# Catalog Python coverage\nStatus: **PASS**\nLines: 86%\nBranches: 75%\n",
                encoding="utf-8",
            )
            return 0

        def profile(root, work, name, selection, env, unity_file):
            visited.append(name)
            ci_checks.write_stage_report(
                root, "clean up another profile", "Compose", "FAIL", "Concurrent check"
            )
            stages = {
                **dict.fromkeys(("generate", "cleanup"), "PASS"),
                **{
                    task: profile_matrix.expected_outcome(name, task)[0]
                    for task in profile_matrix.TASKS
                },
            }
            if len(visited) == 21:
                stages["tests"] = "FAIL"
            else:
                for task in profile_matrix.TASKS:
                    report = (
                        output
                        / "reports/profile-matrix"
                        / work.name
                        / "profiles"
                        / name
                        / task
                        / "case/report.md"
                    )
                    report.parent.mkdir(parents=True, exist_ok=True)
                    status, code = profile_matrix.expected_outcome(name, task)
                    text = f"# {task}\nStatus: **{status}**\nExit code: {code}\n"
                    if task == "tests" and name in profile_matrix.UNITY_PROFILES:
                        text += "Unity NUnit: 1/1 passed; 0 failed.\n"
                    report.write_text(text, encoding="utf-8")
                ci_checks.write_stage_report(
                    root, f"clean up {name}", "Compose", "PASS", "Complete"
                )
            return stages

        with (
            patch.object(profile_matrix, "logged_call", side_effect=catalog) as run_catalog,
            patch.object(profile_matrix, "replace_projects") as regenerate,
            patch.object(profile_matrix, "profile", side_effect=profile),
        ):
            self.assertEqual(1, profile_matrix.run(self.root, environment))

            def second_attempt():
                self.assertEqual(0, profile_matrix.run(self.root, environment))
                ci_checks.write_stage_report(
                    self.root, "Full profile matrix", "Make", "PASS", "Complete"
                )

            progress.run("matrix", second_attempt)
            self.assertEqual([*cases, *cases], visited)
            receipt = progress.records["matrix"]["reports"]
            self.assertFalse(any("another profile" in report for report in receipt.values()))
            self.assertEqual(1 + 2 + 22 * 4 + 1, len(receipt))
            self.assertEqual(2, run_catalog.call_count)
            self.assertEqual(2, regenerate.call_count)
        self.assertFalse(list(self.root.rglob("completed.json")))
        self.assertFalse((self.root / "builds/.work").exists())
        self.assertTrue((self.root / "reports/full.md").is_file())
        self.assertIn(
            "logs/catalog-tests.log", (self.root / "reports/full.md").read_text(encoding="utf-8")
        )

    def test_matrix_routes_one_file_to_unity_and_finishes_after_a_unity_failure(self):
        self.install_credentials_reader()
        relative = Path("Общие настройки Unity/.env")
        source = self.root / relative
        source.parent.mkdir()
        contents = (
            "UNITY_SERVICE_ACCOUNT_ID=matrix-test\nUNITY_SERVICE_ACCOUNT_SECRET=matrix-secret\n"
            "GITHUB_API_TOKEN=fixture-gh\nGITVERSE_API_TOKEN=fixture-gv\nGITFLIC_API_TOKEN=fixture-gf\n"
        )
        source.write_text(contents, encoding="utf-8-sig")
        env = {
            "UNITY_ENV_FILE": str(relative),
            "UNITY_SERVICE_ACCOUNT_ID": "ambient-id",
            "UNITY_SERVICE_ACCOUNT_SECRET": "ambient-secret",
            "GITHUB_API_TOKEN": "ambient-gh",
            "GITVERSE_API_TOKEN": "ambient-gv",
            "GITFLIC_API_TOKEN": "ambient-gf",
            "PUBLISH_ENV_FILE": str(relative),
            "COMPOSE_ENV_FILES": str(relative),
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
                    "GITHUB_API_TOKEN",
                    "GITVERSE_API_TOKEN",
                    "GITFLIC_API_TOKEN",
                    "PUBLISH_ENV_FILE",
                    "COMPOSE_ENV_FILES",
                    "MAKEFLAGS",
                }.isdisjoint(env)
            )
            if args[0] != "make":
                self.assertEqual(self.root, cwd)
                self.assertNotIn("UNITY_ENV_FILE", env)
                report = cwd / "reports/tests.md"
                report.parent.mkdir(parents=True, exist_ok=True)
                report.write_text("# tests\n\nStatus: **PASS**\n\nExit code: 0\n", encoding="utf-8")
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
            status, code = profile_matrix.expected_outcome(cwd.name, task)
            if (cwd.name, task) == ("net-unity", "tests"):
                code, status = 1, "FAIL"
            report.write_text(f"Status: **{status}**\nExit code: {code}\n", encoding="utf-8")
            return subprocess.CompletedProcess(args, code)

        with (
            patch.object(profile_matrix, "run_command", side_effect=commands),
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
        work = self.root / "builds/projects"
        self.assertFalse(any(work.rglob(".env")))
        report = self.root / "reports/full.md"
        result = report.read_text(encoding="utf-8")
        self.assertIn("| `net-unity` | PASS | PASS | PASS | FAIL | PASS |", result)
        self.assertIn("| `base` | PASS | PASS | SKIP | SKIP | PASS |", result)
        self.assertNotIn("matrix-secret", result)
        self.assertTrue(all(not path.read_bytes() for path in (work / "logs").glob("*.log")))
        per_task = work
        self.assertEqual(66, len(list(per_task.rglob("report.md"))))

    def test_matrix_requires_one_consistent_report_and_expected_status(self):
        path = self.root / "reports" / "tests" / "fixture" / "report.md"
        path.parent.mkdir(parents=True)
        for content, code in (
            ("Status: **FAIL**\nExit code: 0\n", 0),
            ("Status: **SKIP**\nExit code: 0\n", 0),
            ("Status: **PASS**\nExit code: 1\n", 0),
            ("Status: **PASS**\n", 0),
            ("Status: **PASS**\nStatus: **FAIL**\nExit code: 0\n", 0),
            ("Status: **PASS**\nExit code: 0\n", 2),
        ):
            with self.subTest(content=content, code=code):
                path.write_text(content, encoding="utf-8")
                with self.assertRaises(ValueError):
                    profile_matrix.task_status(self.root, "tests", code, "net-all")
        path.write_text("Status: **PASS**\nExit code: 0\n", encoding="utf-8")
        self.assertEqual("PASS", profile_matrix.task_status(self.root, "tests", 0, "net-all"))
        with self.assertRaises(ValueError):
            profile_matrix.task_status(self.root, "tests", 0, "net-all", previous={path})
        # A failed command cannot claim a skipped build, even if its status says SKIP.
        path.write_text("Status: **SKIP**\nExit code: 1\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            profile_matrix.task_status(self.root, "tests", 2, "base")

    def test_ci_make_rejects_successful_command_with_skipped_or_missing_report(self):
        for status in ("SKIP", None):
            with self.subTest(status=status):

                def run(args, *, status=status, **kwargs):
                    if status:
                        report = self.root / "reports" / "verify" / "skip" / "report.md"
                        report.parent.mkdir(parents=True, exist_ok=True)
                        report.write_text(f"Status: **{status}**\nExit code: 0\n", encoding="utf-8")
                    return subprocess.CompletedProcess(args, 0)

                with (
                    patch.object(ci_checks, "run_command", side_effect=run),
                    self.assertRaises(ValueError),
                ):
                    ci_checks.make(self.root, self.root, "verify stage", "verify")


if __name__ == "__main__":
    unittest.main()
