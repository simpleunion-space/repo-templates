"""Exercise Coverlet smoke evidence and reject incomplete CLI stages."""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "src/net-tmpl/overlay/tools/coverage"
SCRATCH = ROOT / "builds/tmp/tests" / "cli-smoke-tests"
sys.path.insert(0, str(TOOLS))
spec = importlib.util.spec_from_file_location("net_coverage_runner", TOOLS / "run.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)
smoke_spec = importlib.util.spec_from_file_location("cli_smoke_helper", TOOLS / "cli_smoke.py")
smoke_helper = importlib.util.module_from_spec(smoke_spec)
smoke_spec.loader.exec_module(smoke_helper)


class CliSmokeTests(unittest.TestCase):
    def setUp(self):
        SCRATCH.mkdir(parents=True, exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=SCRATCH)
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.stage = self.root / ".tmp" / "run"
        self.stage.mkdir(parents=True)

        self.write_receipt(profiles=["net-cliapp"])

    def write_receipt(self, *, profiles=None, components=None):
        if components is not None:
            selection = {"mode": "components", "components": components}
            active = [item["profile"] for item in components]
            names = [item["name"] for item in components if item["profile"] == "net-cliapp"]
        else:
            selection = {"mode": "profiles", "profiles": profiles}
            active = profiles
            names = ["Example.CliApp"] if "net-cliapp" in profiles else []
        data = {
            "schemaVersion": 1,
            "generation": {"name": "Example", **selection},
            "templates": [{"profile": profile} for profile in set(active)],
        }
        (self.root / "templates.json").write_text(json.dumps(data), encoding="utf-8")
        self.policy = {
            "cli_smoke": [
                {"project": f"src/{name}/{name}.csproj", "expected": "Example"} for name in names
            ]
        }

    def collect(self, identities=None):
        projects = runner.configured_cli_projects(self.root, self.policy)
        return runner.collect_cli_smoke(
            self.root, self.stage, {} if identities is None else identities, projects
        )

    def project(self, name="Example.CliApp"):
        directory = self.root / "src" / name
        output = directory / "bin/Debug/net10.0"
        output.mkdir(parents=True)
        project = directory / f"{name}.csproj"
        project.write_text("<Project/>", encoding="utf-8")
        for suffix in ("dll", "pdb", "runtimeconfig.json", "deps.json"):
            (output / f"{name}.{suffix}").write_text("fixture", encoding="utf-8")
        return project

    def test_missing_collector_fails_without_starting_cli(self):
        self.project()
        env = dict(
            os.environ,
            TEMPLATE_CLI_STAGE=str(self.stage),
            TEMPLATE_COVERLET=str(self.root / "missing-coverlet"),
            PYTHONDONTWRITEBYTECODE="1",
        )
        result = subprocess.run(
            [
                sys.executable,
                str(TOOLS / "cli_smoke.py"),
                "--project",
                "src/Example.CliApp/Example.CliApp.csproj",
                "--expected",
                "Example",
            ],
            cwd=self.root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Coverlet Console is unavailable", result.stderr)
        self.assertFalse((self.stage / "target.json").exists())
        self.assertFalse((self.stage / "receipt.json").exists())

    def test_missing_collector_cannot_be_silently_skipped(self):
        self.project()
        with self.assertRaisesRegex(ValueError, "required CLI smoke collector is missing"):
            self.collect()

    def test_project_without_cli_does_not_require_smoke(self):
        self.write_receipt(profiles=["net-workerapp"])
        self.project("Unrelated.CliApp")
        self.assertEqual(self.collect(), [])

    def test_wrong_path_cannot_replace_receipt_project(self):
        project = self.root / "src/group/Example.CliApp/Example.CliApp.csproj"
        project.parent.mkdir(parents=True)
        project.write_text("<Project/>", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "required CLI project is missing"):
            self.collect()

    def test_named_collects_each_selected_cli_with_one_expected_repository_name(self):
        self.write_receipt(
            components=[
                {"profile": "net-cliapp", "name": "First"},
                {"profile": "net-workerapp", "name": "Worker"},
                {"profile": "net-cliapp", "name": "Second"},
            ]
        )
        first = self.project("First")
        second = self.project("Second")
        path = self.root / "tools/coverage/cli_smoke.py"
        path.parent.mkdir(parents=True)
        path.touch()
        identities = {}
        outputs = [self.stage / f"smoke-cli-{index}" for index in range(2)]
        reports = [output / "coverage.opencover.xml" for output in outputs]
        with mock.patch.object(runner, "collect_cli_project", side_effect=reports) as collect:
            self.assertEqual(reports, self.collect(identities))
        self.assertEqual(
            [
                mock.call(
                    self.root,
                    outputs[0],
                    identities,
                    path,
                    first,
                    "Example",
                    first.parent / "bin/Debug",
                ),
                mock.call(
                    self.root,
                    outputs[1],
                    identities,
                    path,
                    second,
                    "Example",
                    second.parent / "bin/Debug",
                ),
            ],
            collect.call_args_list,
        )

    def test_missing_named_cli_fails_before_collection_starts(self):
        self.write_receipt(
            components=[
                {"profile": "net-cliapp", "name": "First"},
                {"profile": "net-cliapp", "name": "Second"},
            ]
        )
        self.project("First")
        with (
            mock.patch.object(runner, "collect_cli_project") as collect,
            self.assertRaisesRegex(ValueError, r"required CLI project is missing.*Second"),
        ):
            self.collect()
        collect.assert_not_called()

    def test_cli_profile_and_generation_must_agree(self):
        receipt = self.root / "templates.json"
        data = json.loads(receipt.read_text(encoding="utf-8"))
        data["generation"]["profiles"] = ["net"]
        receipt.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "inconsistent CLI selection"):
            self.collect()

    def test_policy_requires_every_declared_cli_exactly_once(self):
        self.write_receipt(
            components=[
                {"profile": "net-cliapp", "name": "First"},
                {"profile": "net-cliapp", "name": "Second"},
            ]
        )
        self.project("First")
        self.project("Second")
        entries = self.policy["cli_smoke"].copy()
        for rows, message in (
            (entries[:1], r"missing=.*Second"),
            (entries + [entries[0]], "invalid or duplicate"),
            (
                entries + [{"project": "src/Other/Other.csproj", "expected": "Other"}],
                r"extra=.*Other",
            ),
        ):
            with self.subTest(rows=rows), self.assertRaisesRegex(ValueError, message):
                runner.configured_cli_projects(self.root, {"cli_smoke": rows})

    def test_expected_output_comes_from_policy(self):
        project = self.project()
        self.policy["cli_smoke"][0]["expected"] = "Custom message"
        self.assertEqual(
            [(project, "Custom message")], runner.configured_cli_projects(self.root, self.policy)
        )

    def test_missing_report_fails_after_target_marker(self):
        self.project("First")
        coverlet = self.root / "fake-coverlet"
        coverlet.write_text("fixture", encoding="utf-8")
        dotnet = self.root / "fake-dotnet"
        dotnet.write_text("fixture", encoding="utf-8")

        def fake_run(command, **kwargs):
            env = kwargs["env"]
            marker = {
                "pid": 123,
                "assembly": env["TEMPLATE_CLI_DLL"],
                "dotnet": env["TEMPLATE_CLI_DOTNET"],
            }
            (self.stage / "target.json").write_text(json.dumps(marker), encoding="utf-8")
            return SimpleNamespace(returncode=0, stdout="Example\n", stderr="")

        argv = [
            "cli_smoke.py",
            "--project",
            "src/First/First.csproj",
            "--expected",
            "Example",
        ]
        previous = Path.cwd()
        try:
            os.chdir(self.root)
            with (
                mock.patch.object(sys, "argv", argv),
                mock.patch.dict(
                    os.environ,
                    {
                        "TEMPLATE_CLI_STAGE": str(self.stage),
                        "TEMPLATE_COVERLET": str(coverlet),
                    },
                ),
                mock.patch.object(smoke_helper.shutil, "which", return_value=str(dotnet)),
                mock.patch.object(smoke_helper.os, "access", return_value=True),
                mock.patch.object(smoke_helper.subprocess, "run", side_effect=fake_run),
                self.assertRaisesRegex(ValueError, "coverage report is missing"),
            ):
                smoke_helper.main()
        finally:
            os.chdir(previous)
        self.assertFalse((self.stage / "receipt.json").exists())


if __name__ == "__main__":
    unittest.main()
