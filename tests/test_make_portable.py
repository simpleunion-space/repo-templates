"""Exercise build, verification and environment dispatch through Make."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GENERATOR = ROOT / "tools/generators/generate_repository.py"

DOCKER_PROGRAM = """\
import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]
with Path(os.environ["FAKE_DOCKER_LOG"]).open("a", encoding="utf-8") as stream:
    print(json.dumps({
        "args": args,
        "configuration": os.getenv("TEMPLATE_BUILD_CONFIGURATION"),
        "output": os.getenv("TEMPLATE_BUILD_OUTPUT"),
    }), file=stream)
if args[-3:] == ["config", "--format", "json"]:
    print(os.environ.get("FAKE_DOCKER_CONFIG", '{"services":{"check":{}}}'))
if args[-3:-1] == ["run", "--rm"] and args[-1] == os.environ.get("FAKE_DOCKER_FAILURE"):
    sys.exit(17)
"""


class PortableMakeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT / ".tmp")))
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
        return calls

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

    def test_verify_runs_baseline_first_and_only_independent_services(self):
        project = self.project("base")
        env = self.docker()
        (project / "extra.yaml").touch()
        env["FAKE_DOCKER_CONFIG"] = '{"services":{"db":{},"check":{"depends_on":{"db":{}}}}}'
        result = self.make(project, "verify", "VERIFY_EXTRA_COMPOSE_FILE=extra.yaml", env=env)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(
            [
                ["compose", "-f", path, *suffix]
                for path in ("tools/docker/verify.yaml", "extra.yaml")
                for suffix in (["config", "--format", "json"], ["run", "--rm", "check"])
            ],
            [call["args"] for call in self.calls()],
        )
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
