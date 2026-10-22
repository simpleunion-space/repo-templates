"""Named Python component composition and safety checks."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.generators import generate_repository, named
from tools.generators.manifest import DEFAULT_VERSIONS

ROOT = Path(__file__).resolve().parents[1]


class NamedPythonTests(unittest.TestCase):
    def assert_imports_pass_ruff(self, repository):
        result = subprocess.run(
            [sys.executable, "-m", "ruff", "check", "--select", "I001", "src", "tests"],
            cwd=repository,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)

    def test_profile_imports_with_and_without_library(self):
        apps = ["python-apiapp", "python-cliapp", "python-webapp", "python-workerapp"]
        cases = [([profile], "Matrix") for profile in apps]
        cases += [([*apps, "python-library"], name) for name in ("Matrix", "Zeta")]
        with tempfile.TemporaryDirectory(dir=ROOT / ".tmp") as temporary:
            for index, (profiles, name) in enumerate(cases):
                with self.subTest(profiles=profiles, name=name):
                    repository = Path(temporary) / f"project-{index}"
                    generate_repository.build_tree(
                        ROOT, profiles, name, repository, DEFAULT_VERSIONS
                    )
                    self.assert_imports_pass_ruff(repository)

    def test_all_python_profiles_can_repeat(self):
        components = [
            ("python-library", "Shared"),
            ("python-library", "Extra"),
            ("python-cliapp", "Console"),
            ("python-cliapp", "Tools"),
            ("python-apiapp", "Public"),
            ("python-apiapp", "Private"),
            ("python-webapp", "Main"),
            ("python-webapp", "Admin"),
            ("python-workerapp", "Jobs"),
            ("python-workerapp", "Queue"),
        ]
        with tempfile.TemporaryDirectory(dir=ROOT / ".tmp") as temporary:
            output = Path(temporary) / "project"
            named.generate("Demo", components, output)
            manifest = json.loads((output / "templates.json").read_text())
            self.assertEqual(
                manifest["generation"]["components"],
                [{"profile": profile, "name": name} for profile, name in components],
            )
            for _, name in components:
                component = name.lower()
                self.assertTrue((output / "src" / component / "pyproject.toml").is_file())
                self.assertTrue((output / "tests" / component).is_dir())
            self.assertTrue((output / "src/shared/src/demo_shared_library/__init__.py").is_file())
            self.assertTrue((output / "src/extra/src/demo_extra_library/__init__.py").is_file())
            self.assertIn(
                "demo_shared_library",
                (output / "src/public/src/demo_public_api/urls.py").read_text(),
            )
            compose = (output / "tools/docker/compose.yaml").read_text()
            for service in (
                "api-public",
                "api-private",
                "web-main",
                "web-admin",
                "worker-jobs",
                "worker-queue",
            ):
                self.assertIn(f"  {service}:", compose)
            self.assertEqual(compose.count("    ports:"), 2)
            tests = [path.name for path in (output / "tests").rglob("test_*.py")]
            self.assertEqual(len(tests), len(set(tests)))
            self.assert_imports_pass_ruff(output)

    def test_mixed_branches_and_normalized_name_collisions_rejected(self):
        with tempfile.TemporaryDirectory(dir=ROOT / ".tmp") as temporary:
            target = Path(temporary) / "project"
            with self.assertRaises(ValueError):
                named.generate(
                    "Demo", [("python-apiapp", "First"), ("net-apiapp", "Second")], target
                )
            with self.assertRaises(ValueError):
                named.generate(
                    "Demo",
                    [("python-apiapp", "One_A"), ("python-apiapp", "One__A")],
                    target,
                )
            self.assertFalse(target.exists())

    def test_runtime_dockerfile_without_a_library(self):
        with tempfile.TemporaryDirectory(dir=ROOT / ".tmp") as temporary:
            target = Path(temporary) / "project"
            named.generate("Demo", [("python-apiapp", "PublicApi")], target)
            content = (target / "tools/docker/Dockerfile.api.publicapi").read_text()
            self.assertIn("install_runtime.py", content)
            self.assertIn('"src/publicapi"', content)
            self.assertNotIn("src/library", content)

    def test_runtime_paths_do_not_replace_each_other(self):
        with tempfile.TemporaryDirectory(dir=ROOT / ".tmp") as temporary:
            target = Path(temporary) / "project"
            named.generate(
                "Demo",
                [("python-library", "Apiapp"), ("python-apiapp", "Library")],
                target,
            )
            content = (target / "tools/docker/Dockerfile.api.library").read_text()
            self.assertIn("install_runtime.py", content)
            self.assertIn('"src/apiapp"', content)
            self.assertIn('"src/library"', content)
