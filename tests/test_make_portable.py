"""Exercise build, verification and environment dispatch through Make."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.scripts.run_compose import command_timeout, process_tree, run_command, task_environment

ROOT = Path(__file__).resolve().parents[1]
GENERATOR = ROOT / "tools/generators/generate_repository.py"

DOCKER_PROGRAM = """\
import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]
offline = next((Path(arg) for arg in args if Path(arg).name == "offline.yaml"), None)
with Path(os.environ["FAKE_DOCKER_LOG"]).open("a", encoding="utf-8") as stream:
    print(json.dumps({
        "args": args,
        "configuration": os.getenv("TEMPLATE_BUILD_CONFIGURATION"),
        "output": os.getenv("TEMPLATE_BUILD_OUTPUT"),
        "offline": offline.read_text(encoding="utf-8") if offline else None,
    }), file=stream)
if args[-3:] == ["config", "--format", "json"]:
    print(os.environ.get("FAKE_DOCKER_CONFIG", '{"services":{"check":{}}}'))
if args[-2:] == ["config", "--environment"]:
    print(os.environ.get("FAKE_DOCKER_COMPOSE_ENV", ""))
if args[-4:] == ["ps", "--all", "--format", "json"]:
    print(os.environ.get("FAKE_DOCKER_PS", "[]"))
if "run" in args and "--rm" in args and args[-1] == os.environ.get("FAKE_DOCKER_FAILURE"):
    sys.exit(int(os.environ.get("FAKE_DOCKER_EXIT", "17")))
"""


class PortableMakeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(
            self.enterContext(tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests"))
        )
        self.log = self.root / "docker.jsonl"

    def project(self, profile, name="project"):
        project = self.root / name
        result = subprocess.run(
            [
                sys.executable,
                str(GENERATOR),
                "--profile",
                profile,
                "--name",
                "Example",
                "--destination",
                str(project),
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        return project

    def make(self, project, target, *variables, env=None):
        return subprocess.run(
            ["make", "-f", "make/Makefile", f"PYTHON={sys.executable}", target, *variables],
            cwd=project,
            env=env,
            text=True,
            capture_output=True,
            check=False,
        )

    def docker(self):
        if os.name == "nt":
            self.skipTest("the executable Python Docker fixture uses a POSIX shebang")
        fake = self.root / "docker"
        fake.write_text("#!/usr/bin/env python3\n" + DOCKER_PROGRAM, encoding="utf-8")
        fake.chmod(0o755)
        env = dict(
            os.environ,
            PATH=str(self.root) + os.pathsep + os.environ["PATH"],
            FAKE_DOCKER_LOG=str(self.log),
        )
        return env

    def calls(self):
        calls = [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]
        self.log.unlink()
        for call in calls:
            args = call["args"]
            if "run" in args and "--rm" in args:
                position = args.index("--name")
                self.assertRegex(args[position + 1], r"^template-task-[a-f0-9]{32}$")
                del args[position : position + 2]
        return calls

    def test_cancelled_task_removes_only_its_own_container(self):
        module = sys.modules[command_timeout.__module__]
        for failure in (KeyboardInterrupt(), subprocess.TimeoutExpired("compose", 3)):
            with (
                self.subTest(failure=failure),
                patch.object(module, "run_command", side_effect=[failure, None]) as run,
                self.assertRaises(type(failure)),
            ):
                module.execute_tasks(
                    ["docker", "compose"], {"tests": ([], [], [])}, {}, offline=False
                )
            launch, cleanup = run.call_args_list
            args = launch.args[0]
            name = args[args.index("--name") + 1]
            self.assertRegex(name, r"^template-task-[0-9a-f]{32}$")
            self.assertEqual(["docker", "container", "rm", "--force", name], cleanup.args[0])
            self.assertEqual(30, cleanup.kwargs["timeout"])

    def test_command_timeout_is_positive_and_stops_a_child_process(self):
        self.assertEqual(3600, command_timeout({}))
        self.assertEqual(2, command_timeout({"TEMPLATE_TASK_TIMEOUT": "2"}))
        for value in ("0", "-1", "nan", "1.5"):
            with self.assertRaises(ValueError):
                command_timeout({"TEMPLATE_TASK_TIMEOUT": value})
        child = (
            "import subprocess,sys,time; "
            "subprocess.Popen([sys.executable,'-c','import time; time.sleep(20)']); "
            "time.sleep(20)"
        )
        with self.assertRaises(subprocess.TimeoutExpired):
            run_command(
                [sys.executable, "-c", child],
                timeout=1,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )

    def test_command_owns_descendants_after_its_leader_exits(self):
        marker = self.root / "survived"
        child = (
            f"import time; from pathlib import Path; time.sleep(3); Path({str(marker)!r}).touch()"
        )
        leader = f"import subprocess,sys; subprocess.Popen([sys.executable,'-c',{child!r}])"
        with process_tree(
            [sys.executable, "-c", leader], stdout=subprocess.PIPE, stderr=subprocess.PIPE
        ) as (process, stop):
            self.assertEqual(0, process.wait(timeout=10))
            with self.assertRaises(subprocess.TimeoutExpired):
                process.communicate(timeout=0.1)
            stop()
            # The descendant holds the pipe until it exits. EOF without the
            # marker proves that cancellation killed it after the leader exited.
            process.communicate(timeout=2)
        self.assertFalse(marker.exists())

    def test_profiles_inherit_make_and_environments_use_compose(self):
        for profile in ("net-tmpl", "python-tmpl", "mkdocs-site-tmpl"):
            with self.subTest(profile=profile):
                self.assertFalse((ROOT / "src" / profile / "overlay/make/Makefile").exists())
        for makefile in (ROOT / "make/Makefile", ROOT / "src/base-tmpl/make/Makefile"):
            self.assertIn("include make/common.mk", makefile.read_text(encoding="utf-8"))
        for common in (ROOT / "make/common.mk", ROOT / "src/base-tmpl/make/common.mk"):
            text = common.read_text(encoding="utf-8")
            self.assertIn('@"$(PYTHON)" tools/scripts/run_compose.py', text)
            self.assertIn('@docker compose -f "$(runtime_file)"', text)
            for retired in ("HAS_BUILD", "RELEASE_EXTRA", "run_environment.py", "LOCAL_HANDLER"):
                self.assertNotIn(retired, text)

    def test_catalog_and_base_share_identical_make_and_python_files(self):
        for name in (
            "make/common.mk",
            "tools/scripts/build_output.py",
            "tools/scripts/build_inputs.py",
            "tools/scripts/template_receipt.py",
            "tools/scripts/verify_template.py",
        ):
            with self.subTest(path=name):
                self.assertEqual(
                    (ROOT / name).read_bytes(), (ROOT / "src/base-tmpl" / name).read_bytes()
                )

    def test_tasks_hide_root_dotenv_without_creating_a_file_or_reading_values(self):
        project = self.root
        environment = {
            "COMPOSE_DISABLE_ENV_FILE": "0",
            "COMPOSE_ENV_FILES": ".env",
            "TEMPLATE_DOTENV_MASK": "wrong",
            "UNITY_ENV_FILE": "shared/.env",
            "UNITY_SERVICE_ACCOUNT_ID": "fixture",
            "UNITY_SERVICE_ACCOUNT_SECRET": "fixture",
            "GITHUB_API_TOKEN": "fixture",
            "GITVERSE_API_TOKEN": "fixture",
            "CONFIG": "Debug",
        }
        source = project / ".env"
        (project / ".env.example").write_text("PUBLIC=fixture\n", encoding="utf-8")
        masked = task_environment(project, environment)
        self.assertEqual(".dockerignore", masked["TEMPLATE_DOTENV_MASK"])
        self.assertFalse(source.exists())
        source.write_bytes(b"COMPOSE_DISABLE_ENV_FILE=0\n\xff")
        masked = task_environment(project, environment)
        self.assertEqual(
            {"COMPOSE_DISABLE_ENV_FILE": "1", "TEMPLATE_DOTENV_MASK": ".env", "CONFIG": "Debug"},
            masked,
        )
        self.assertEqual("fixture", environment["UNITY_SERVICE_ACCOUNT_SECRET"])
        source.unlink()
        source.mkdir()
        with self.assertRaisesRegex(ValueError, "root .env"):
            task_environment(project, environment)

    def test_verify_runs_baseline_first_and_only_independent_services(self):
        project = self.project("base")
        env = self.docker()
        (project / "extra.yaml").touch()
        env["FAKE_DOCKER_CONFIG"] = '{"services":{"db":{},"check":{"depends_on":{"db":{}}}}}'
        env["FAKE_DOCKER_PS"] = '{"Service":"db","State":"running","ExitCode":0}'
        result = self.make(project, "verify", "VERIFY_EXTRA_COMPOSE_FILE=extra.yaml", env=env)
        self.assertEqual(0, result.returncode, result.stderr)
        calls = [call["args"] for call in self.calls()]
        self.assertEqual(10, len(calls))
        projects = []
        for path, group in zip(
            ("tools/docker/verify.yaml", "extra.yaml"), (calls[:5], calls[5:]), strict=True
        ):
            command = ["compose", "-f", path]
            config, build, run, ps, cleanup = group
            self.assertEqual([*command, "config", "--format", "json"], config)
            self.assertEqual([*command, "-p"], run[:4])
            projects.append(run[4])
            isolated = [*command, "-p", run[4]]
            self.assertEqual([*isolated, "build"], build)
            self.assertEqual([*isolated, "run", "--rm", "check"], run)
            self.assertEqual([*isolated, "ps", "--all", "--format", "json"], ps)
            self.assertEqual([*isolated, "down", "--rmi", "local"], cleanup)
        self.assertNotEqual(*projects)
        reports = list((project / "reports/verify").glob("*/report.md"))
        self.assertTrue(reports)
        self.assertTrue(all("PASS" in report.read_text(encoding="utf-8") for report in reports))
        env["FAKE_DOCKER_FAILURE"] = "check"
        result = self.make(project, "verify", "VERIFY_EXTRA_COMPOSE_FILE=extra.yaml", env=env)
        self.assertNotEqual(0, result.returncode)
        self.assertTrue(all("extra.yaml" not in call["args"] for call in self.calls()))
        self.assertTrue(
            any(
                "FAIL" in p.read_text(encoding="utf-8")
                for p in (project / "reports/verify").glob("*/report.md")
            )
        )

    def test_explicit_compose_tasks_fail_on_a_one_off_helper_and_cleanup(self):
        project = self.project("base")
        env = self.docker()
        env["FAKE_DOCKER_CONFIG"] = json.dumps(
            {
                "name": "example",
                "services": {
                    "unused": {"labels": {"io.repo-template.role": "helper"}},
                    "init": {},
                    "check": {
                        "labels": {"io.repo-template.role": "task"},
                        "depends_on": {"init": {"condition": "service_completed_successfully"}},
                    },
                    "other": {"labels": {"io.repo-template.role": "task"}},
                },
            }
        )
        env["FAKE_DOCKER_PS"] = '{"Service":"init","State":"exited","ExitCode":19}'
        result = self.make(project, "verify", env=env)
        self.assertNotEqual(0, result.returncode)
        self.assertIn("Compose helper init exited with code 19", result.stderr)
        calls = [call["args"] for call in self.calls()]
        self.assertEqual(["build", "--with-dependencies", "check", "other"], calls[1][-4:])
        self.assertEqual(["run", "--rm", "check"], calls[2][-3:])
        self.assertIn("example-check-", calls[2][4])
        self.assertEqual(["down", "--rmi", "local"], calls[-1][-3:])
        self.assertFalse(any(call[-3:] == ["run", "--rm", "other"] for call in calls))
        self.assertTrue(
            any(
                "FAIL" in p.read_text(encoding="utf-8") for p in (project / "reports").rglob("*.md")
            )
        )

    def test_verify_uses_prepared_images_when_build_is_disabled(self):
        project = self.project("base")
        result = self.make(project, "verify", "VERIFY_BUILD=0", env=self.docker())
        self.assertEqual(0, result.returncode, result.stderr)
        compose = ["compose", "-f", "tools/docker/verify.yaml"]
        config, run = self.calls()
        self.assertEqual([*compose, "config", "--format", "json"], config["args"])
        self.assertEqual([*compose, "-f"], run["args"][:4])
        self.assertEqual(["run", "--pull", "never", "--rm", "check"], run["args"][5:])
        self.assertIn("pull_policy: never", run["offline"])

    def test_verify_offline_preserves_images_and_cleans_only_containers_and_networks(self):
        project = self.project("base")
        env = self.docker()
        env["FAKE_DOCKER_COMPOSE_ENV"] = "COMPOSE_COMPATIBILITY=true"
        env["FAKE_DOCKER_PS"] = '{"Service":"helper","State":"running","ExitCode":0}'
        env["FAKE_DOCKER_CONFIG"] = json.dumps(
            {
                "name": "prepared",
                "services": {
                    "helper": {"build": {"context": "."}, "pull_policy": "always"},
                    "check": {
                        "image": "local-check:latest",
                        "depends_on": {"helper": {}},
                        "pull_policy": "always",
                    },
                },
            }
        )
        result = self.make(project, "verify", "VERIFY_BUILD=0", env=env)
        self.assertEqual(0, result.returncode, result.stderr)
        config, variables, run, ps, cleanup = self.calls()
        self.assertEqual(["config", "--format", "json"], config["args"][-3:])
        self.assertEqual(["config", "--environment"], variables["args"][-2:])
        self.assertEqual(["run", "--pull", "never", "--rm", "check"], run["args"][-5:])
        self.assertEqual(["ps", "--all", "--format", "json"], ps["args"][-4:])
        self.assertEqual([*run["args"][:-5], "down"], cleanup["args"])
        self.assertIn("prepared-check-", run["args"][-6])
        self.assertIn('image: "prepared_helper"', run["offline"])
        self.assertIn('image: "local-check:latest"', run["offline"])
        self.assertIn("build: !reset null", run["offline"])
        self.assertEqual(2, run["offline"].count("pull_policy: never"))

    def test_verify_stops_before_compose_if_report_directory_is_invalid(self):
        project = self.project("base")
        (project / "reports").touch()
        result = self.make(project, "verify", env=self.docker())
        self.assertNotEqual(0, result.returncode)
        self.assertIn("Cannot create a Markdown report under reports/verify", result.stderr)
        self.assertFalse(self.log.exists())

    def test_empty_base_tests_report_skip(self):
        project = self.project("base")
        env = {
            **self.docker(),
            "FAKE_DOCKER_CONFIG": '{"services":{"tests":{}}}',
            "FAKE_DOCKER_FAILURE": "tests",
            "FAKE_DOCKER_EXIT": "77",
        }
        result = self.make(project, "tests", env=env)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("SKIP", result.stdout)
        report = next((project / "reports/tests").glob("*/report.md")).read_text(encoding="utf-8")
        self.assertIn("Status: **SKIP**", report)
        self.assertIn("TESTS_COMPOSE_FILE", report)

    def test_verify_rejects_missing_or_unhealthy_required_helpers(self):
        project = self.project("base")
        env = self.docker()
        env["FAKE_DOCKER_CONFIG"] = json.dumps(
            {
                "services": {
                    "db": {},
                    "check": {"depends_on": {"db": {"condition": "service_healthy"}}},
                }
            }
        )
        for containers in (
            [],
            [{"Service": "db", "State": "running", "Health": "unhealthy"}],
            [{"Service": "db", "State": "exited", "ExitCode": 0}],
        ):
            result = self.make(
                project, "verify", env={**env, "FAKE_DOCKER_PS": json.dumps(containers)}
            )
            self.assertNotEqual(0, result.returncode, result.stdout)
            self.assertEqual("down", self.calls()[-1]["args"][-3])

    def test_mixed_pass_and_skip_cannot_pass_overall(self):
        project = self.project("base")
        env = {
            **self.docker(),
            "FAKE_DOCKER_CONFIG": '{"services":{"check":{},"other":{}}}',
            "FAKE_DOCKER_FAILURE": "other",
            "FAKE_DOCKER_EXIT": "77",
        }
        result = self.make(project, "tests", env=env)
        self.assertNotEqual(0, result.returncode, result.stderr)
        report = next((project / "reports/tests").glob("*/report.md")).read_text(encoding="utf-8")
        self.assertIn("Status: **FAIL**", report)
        self.assertIn("other reported no applicable checks", report)

    def test_tests_create_safe_temporary_directory_before_compose(self):
        project = self.project("base")
        env = self.docker()
        result = self.make(project, "tests", env=env)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertTrue((project / ".tmp").is_dir())
        self.calls()
        (project / ".tmp").rmdir()
        outside = self.root / "outside"
        outside.mkdir()
        try:
            (project / ".tmp").symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest("This filesystem cannot create a test symlink.")
        result = self.make(project, "tests", env=env)
        self.assertNotEqual(0, result.returncode, result.stdout)
        self.assertIn("Expected a real temporary directory", result.stderr)
        self.assertFalse(self.log.exists())

    def test_nested_unittest_discovery_and_zero_tests(self):
        for profile in ("base", "ansible", "salt"):
            project = self.project(profile, name=profile)
            if profile != "base" and os.name != "nt":
                linter = self.root / ("ansible-lint" if profile == "ansible" else "salt-lint")
                linter.write_text("#!/usr/bin/env python3\nimport sys\nprint(sys.argv[1:])\n")
                linter.chmod(0o755)
            if profile != "base" and os.name == "nt":
                continue
            env = {
                **os.environ,
                "PATH": str(self.root) + os.pathsep + os.environ["PATH"],
                "PYTHONPATH": "",
            }
            command = [sys.executable, "tools/scripts/tests.py"]
            if profile == "base":
                result = subprocess.run(
                    command, cwd=project, env=env, capture_output=True, text=True, check=False
                )
                self.assertEqual(77, result.returncode, result.stdout + result.stderr)
                self.assertIn("SKIP", result.stdout)
            nested = project / "tests" / "nested"
            nested.mkdir()
            test = nested / "test_nested.py"
            test.write_text("# present, but contains no tests\n", encoding="utf-8")
            empty = subprocess.run(
                command, cwd=project, env=env, capture_output=True, text=True, check=False
            )
            self.assertNotEqual(0, empty.returncode)
            self.assertIn("unittest collected no tests", empty.stderr)
            (project / "src/example_logic.py").write_text("value = 3\n", encoding="utf-8")
            test.write_text(
                "import unittest\n"
                "from src.example_logic import value\n"
                "class Check(unittest.TestCase):\n"
                "    def test_value(self): self.assertEqual(3, value)\n",
                encoding="utf-8",
            )
            package = nested / "package"
            package.mkdir()
            (package / "__init__.py").write_text("", encoding="utf-8")
            (package / "helper.py").write_text("expected = 3\n", encoding="utf-8")
            (package / "test_imports.py").write_text(
                "import unittest\n"
                "from src.example_logic import value\n"
                "from .helper import expected\n"
                "class Check(unittest.TestCase):\n"
                "    def test_value(self): self.assertEqual(expected, value)\n",
                encoding="utf-8",
            )
            if profile == "salt":
                for folder in ("src/states", "src/pillar"):
                    destination = project / folder / "nested" / "example.sls"
                    destination.parent.mkdir()
                    destination.write_text("example: true\n", encoding="utf-8")
            result = subprocess.run(
                command, cwd=project, env=env, capture_output=True, text=True, check=False
            )
            self.assertEqual(0, result.returncode, result.stdout + result.stderr)
            self.assertEqual(2, result.stderr.count("Ran 1 test"))
            if profile == "salt":
                self.assertIn(
                    "['src/pillar/nested/example.sls', 'src/states/nested/example.sls']",
                    result.stdout,
                )

    def test_unittest_rejects_incomplete_modules_even_when_another_module_passes(self):
        fixtures = {
            "empty": "# no tests collected\n",
            "skipped": (
                "import unittest\nclass Check(unittest.TestCase):\n"
                "    @unittest.skip('fixture')\n    def test_skip(self): self.fail()\n"
            ),
            "expected_failure": (
                "import unittest\nclass Check(unittest.TestCase):\n"
                "    @unittest.expectedFailure\n    def test_failure(self): self.fail()\n"
            ),
        }
        for profile in ("base", "ansible", "salt", "mkdocs-site"):
            project = self.project(profile, name=profile)
            if profile == "mkdocs-site":
                (project / "tests/test_site.py").unlink()
            (project / "tests/test_a_pass.py").write_text(
                "import unittest\nclass Check(unittest.TestCase):\n"
                "    def test_pass(self): self.assertTrue(True)\n",
                encoding="utf-8",
            )
            bad = project / "tests/test_z_incomplete.py"
            for kind, source in fixtures.items():
                with self.subTest(profile=profile, kind=kind):
                    bad.write_text(source, encoding="utf-8")
                    result = subprocess.run(
                        [
                            sys.executable,
                            "-B",
                            "-c",
                            (
                                "import sys; sys.path.insert(0,'tools/scripts'); "
                                "from run_unit_tests import run_project_tests; run_project_tests()"
                            ),
                        ],
                        cwd=project,
                        check=False,
                        capture_output=True,
                        text=True,
                    )
                    self.assertNotEqual(0, result.returncode)
                    self.assertIn(bad.name, result.stderr)

    def test_iac_placeholders_can_be_replaced_and_ansible_requires_docs(self):
        for profile, folders in (
            ("ansible", ("src/playbooks", "src/roles", "src/inventories", "tests")),
            ("salt", ("src/states", "src/pillar", "tests")),
        ):
            project = self.project(profile, name=profile)
            for name in folders:
                directory = project / name
                (directory / "fixture.md").write_text("Fixture\n", encoding="utf-8")
                (directory / ".gitkeep").unlink()
            command = [sys.executable, "tools/scripts/verify.py"]
            result = subprocess.run(
                command, cwd=project, capture_output=True, text=True, check=False
            )
            self.assertEqual(0, result.returncode, result.stdout + result.stderr)
            if profile == "ansible":
                (project / "docs").rename(project / "previous-docs")
                result = subprocess.run(
                    command, cwd=project, capture_output=True, text=True, check=False
                )
                self.assertNotEqual(0, result.returncode)
                self.assertIn("Required directory is missing: docs", result.stderr)

    def test_profile_build_modes_and_config_overrides(self):
        env = self.docker()
        for profile in ("net", "python", "mkdocs-site"):
            project = self.project(profile, name=profile)
            (project / "custom build.yaml").touch()
            (project / "other tests.yaml").touch()
            for config in ("Debug", "Release"):
                with self.subTest(profile=profile, config=config):
                    result = self.make(
                        project,
                        "build",
                        f"CONFIG={config}",
                        "BUILD_COMPOSE_FILE=custom build.yaml",
                        env=env,
                    )
                    self.assertEqual(0, result.returncode, result.stderr)
                    calls = self.calls()
                    self.assertEqual(
                        [
                            ["compose", "-f", "custom build.yaml", "config", "--format", "json"],
                            ["compose", "-f", "custom build.yaml", "build"],
                            ["compose", "-f", "custom build.yaml", "run", "--rm", "check"],
                        ],
                        [call["args"] for call in calls],
                    )
                    self.assertTrue(all(call["configuration"] == config for call in calls))
                    self.assertTrue(all(call["output"] == "builds" for call in calls))
            result = self.make(project, "tests", "TESTS_COMPOSE_FILE=other tests.yaml", env=env)
            self.assertEqual(0, result.returncode, result.stderr)
            self.assertTrue(all("other tests.yaml" in call["args"] for call in self.calls()))
            unsupported = self.make(project, "tests", "LOCAL_VM=1", env=env)
            self.assertNotEqual(0, unsupported.returncode)
            self.assertFalse(self.log.exists())

    def test_fresh_build_uses_pull_and_no_cache_except_for_offline_verify(self):
        project = self.project("base")
        env = self.docker()
        result = self.make(project, "verify", "TEMPLATE_FRESH_BUILD=1", env=env)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        calls = self.calls()
        self.assertIn(
            ["compose", "-f", "tools/docker/verify.yaml", "build", "--pull", "--no-cache"],
            [call["args"] for call in calls],
        )
        offline = self.make(project, "verify", "VERIFY_BUILD=0", "TEMPLATE_FRESH_BUILD=1", env=env)
        self.assertEqual(0, offline.returncode, offline.stdout + offline.stderr)
        calls = self.calls()
        self.assertFalse(any("build" in call["args"] for call in calls))
        self.assertTrue(any("run" in call["args"] and "never" in call["args"] for call in calls))
        invalid = self.make(project, "verify", "TEMPLATE_FRESH_BUILD=yes", env=env)
        self.assertNotEqual(0, invalid.returncode)
        self.assertIn("TEMPLATE_FRESH_BUILD must be 0 or 1", invalid.stderr)

    def test_empty_and_invalid_compose_configs_fail(self):
        project = self.project("base")
        env = self.docker()
        for content in (
            '{"services":{}}',
            "not json",
            '{"services":{"missing":{"depends_on":{"unknown":{}}}}}',
        ):
            with self.subTest(content=content):
                result = self.make(project, "tests", env={**env, "FAKE_DOCKER_CONFIG": content})
                self.assertNotEqual(0, result.returncode)
                self.assertFalse(any("run" in call["args"] for call in self.calls()))

    def test_build_rejects_linked_output_before_compose(self):
        project = self.project("net")
        outside = self.root / "existing-output"
        outside.mkdir()
        try:
            (project / "builds").symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest("This filesystem cannot create a test symlink.")
        result = self.make(project, "build")
        self.assertNotEqual(0, result.returncode)
        self.assertIn("Build output must be a real directory: builds", result.stderr)
        self.assertEqual([], list(outside.iterdir()))

    def test_environments_choose_independent_files_and_services(self):
        project = self.project("base")
        env = self.docker()
        for name in ("local services.yaml", "local docker.yaml"):
            (project / name).touch()
        overrides = (
            "LOCAL_COMPOSE_FILE=local services.yaml",
            "LOCAL_COMPOSE_SERVICES=api",
            "LOCAL_DOCKER_COMPOSE_FILE=local docker.yaml",
            "LOCAL_DOCKER_COMPOSE_SERVICES=api worker",
        )
        for mode, target in (
            ("local", "up"),
            ("local_docker", "up"),
            ("local", "down"),
            ("local_docker", "down"),
        ):
            result = self.make(project, target, f"ENV={mode}", *overrides, env=env)
            self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(
            [
                ["compose", "-f", "local services.yaml", "up", "-d", "api"],
                ["compose", "-f", "local docker.yaml", "up", "--build", "-d", "api", "worker"],
                ["compose", "-f", "local services.yaml", "stop", "api"],
                ["compose", "-f", "local docker.yaml", "stop", "api", "worker"],
            ],
            [call["args"] for call in self.calls()],
        )

    def test_runtime_passes_root_dotenv_to_compose(self):
        project = self.project("base")
        (project / "tools/docker/compose.yaml").touch()
        (project / ".env").write_text("FIXTURE=1\n", encoding="utf-8")
        env = self.docker()
        for target in ("up", "down"):
            result = self.make(project, target, env=env)
            self.assertEqual(0, result.returncode, result.stderr)
        command = ["compose", "-f", "tools/docker/compose.yaml", "--env-file", ".env"]
        self.assertEqual(
            [[*command, "up", "-d"], [*command, "stop"]],
            [call["args"] for call in self.calls()],
        )

    def test_compose_file_enables_build_in_base(self):
        project = self.project("base")
        env = self.docker()
        self.assertFalse((project / "tools/docker/build.yaml").exists())
        self.assertFalse((project / "tools/scripts/build.py").exists())

        result = self.make(project, "build", env=env)
        self.assertNotEqual(0, result.returncode)
        self.assertIn("Not applicable", result.stderr)
        self.assertFalse(self.log.exists())
        [report] = (project / "reports/build").glob("*/report.md")
        self.assertIn("Status: **SKIP**", report.read_text(encoding="utf-8"))
        self.assertIn("Exit code: 2", report.read_text(encoding="utf-8"))

        selection = "BUILD_COMPOSE_FILE=custom build.yaml"
        result = self.make(project, "build", selection, env=env)
        self.assertNotEqual(0, result.returncode)
        self.assertIn("Build Compose file is missing: custom build.yaml", result.stderr)
        self.assertFalse(self.log.exists())

        (project / "custom build.yaml").touch()
        result = self.make(project, "build", selection, env=env)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(
            [
                ["compose", "-f", "custom build.yaml", "config", "--format", "json"],
                ["compose", "-f", "custom build.yaml", "build"],
                ["compose", "-f", "custom build.yaml", "run", "--rm", "check"],
            ],
            [call["args"] for call in self.calls()],
        )

    def test_no_runtime_is_inapplicable(self):
        project = self.project("base")
        env = self.docker()
        for target in ("up", "down"):
            result = self.make(project, target, env=env)
            self.assertNotEqual(0, result.returncode)
            self.assertIn("Not applicable", result.stdout)
        self.assertFalse(self.log.exists())


if __name__ == "__main__":
    unittest.main()
