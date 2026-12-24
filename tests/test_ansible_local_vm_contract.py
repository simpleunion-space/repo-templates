"""The Ansible profile carries the shared Local VM stage contract."""

import runpy
import subprocess
import sys
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
RU = ROOT / "src/ansible-tmpl/overlay/docs/local-vm-contract.md"
EN = ROOT / "src/ansible-tmpl/overlay/docs/local-vm-contract_EN.md"


class AnsibleLocalVmContractTests(unittest.TestCase):
    def test_bilingual_contract_has_the_six_ordered_stages_and_statuses(self):
        expected_stages = (
            "preparation",
            "sources-build",
            "stand-preparation",
            "deployment",
            "acceptance",
            "completion",
        )
        for path in (RU, EN):
            text = path.read_text(encoding="utf-8")
            with self.subTest(path=path.name):
                positions = [text.index(f"`{stage}`") for stage in expected_stages]
                self.assertEqual(sorted(positions), positions)
                for status in ("PASS", "FAIL", "SKIP", "NOT_APPLICABLE"):
                    self.assertIn(status, text)
                for module in (
                    "run.py",
                    "runtime.py",
                    "preflight.py",
                    "sources_build.py",
                    "vm_lifecycle.py",
                    "deployment.py",
                    "acceptance.py",
                    "evidence.py",
                ):
                    self.assertIn(module, text)
                for target in ("verify", "tests", "build CONFIG=Release"):
                    self.assertIn(target, text)
                self.assertIn("tests LOCAL_VM=1", text)
                self.assertIn("reports/local_vm/<attemptId>/report.md", text)
        self.assertFalse((ROOT / "src/ansible-tmpl/overlay/tools/vagrant").exists())

    def test_profile_docs_link_to_local_vm_contract(self):
        ru_profile = (ROOT / "src/ansible-tmpl/overlay/docs/profile.md").read_text(encoding="utf-8")
        en_profile = (ROOT / "src/ansible-tmpl/overlay/docs/profile_EN.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("local-vm-contract.md", ru_profile)
        self.assertIn("local-vm-contract_EN.md", en_profile)

    def test_base_unittest_fails_when_every_discovered_case_is_skipped(self):
        script = ROOT / "src/base-tmpl/tools/scripts/tests.py"
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary:
            project = Path(temporary)
            cases = project / "tests/nested"
            cases.mkdir(parents=True)
            path = cases / "test_example.py"

            def tests():
                return subprocess.run(
                    [sys.executable, "-B", str(script)],
                    cwd=project,
                    check=False,
                    capture_output=True,
                )

            self.assertEqual(77, tests().returncode)
            path.write_text(
                "import unittest\n"
                "class Tests(unittest.TestCase):\n"
                "    @unittest.skip('demonstration')\n"
                "    def test_first(self):\n"
                "        pass\n",
                encoding="utf-8",
            )
            result = tests()
            self.assertEqual(1, result.returncode)
            self.assertIn(b"all cases were skipped", result.stderr)
            path.write_text(
                "import unittest\n"
                "class SkippedClass(unittest.TestCase):\n"
                "    @classmethod\n"
                "    def setUpClass(cls):\n"
                "        raise unittest.SkipTest('optional environment')\n"
                "    def test_skip(self):\n"
                "        pass\n"
                "class ExecutedTests(unittest.TestCase):\n"
                "    def test_passes(self):\n"
                "        with self.subTest('optional'):\n"
                "            self.skipTest('optional subtest')\n"
                "        with self.subTest('required'):\n"
                "            self.assertTrue(True)\n",
                encoding="utf-8",
            )
            self.assertEqual(0, tests().returncode)

    def test_empty_iac_skips_but_nonempty_sources_trigger_lint(self):
        fixtures = (
            (
                "ansible",
                "src/playbooks/smoke.yml",
                "---\n- name: Smoke\n  hosts: localhost\n  gather_facts: false\n  tasks: []\n",
                ["ansible-lint", "--offline", "src"],
            ),
            (
                "salt",
                "src/pillar/smoke.sls",
                "enabled: true\n",
                ["salt-lint", "src/pillar/smoke.sls"],
            ),
        )
        for profile, filename, content, command in fixtures:
            with (
                self.subTest(profile=profile),
                tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as tmp,
            ):
                script = ROOT / f"src/{profile}-tmpl/overlay/tools/scripts/tests.py"
                unit = SimpleNamespace(NO_TESTS=77, run_project_tests=lambda: False)
                with chdir(tmp), patch.dict(sys.modules, {"run_unit_tests": unit}):
                    with (
                        patch.object(subprocess, "run") as mock,
                        self.assertRaises(SystemExit) as skipped,
                    ):
                        runpy.run_path(str(script), run_name="__main__")
                    self.assertEqual(77, skipped.exception.code)
                    mock.assert_not_called()
                    path = Path(filename)
                    path.parent.mkdir(parents=True)
                    path.write_text(content, encoding="utf-8")
                    with (
                        patch.object(
                            subprocess, "run", return_value=SimpleNamespace(returncode=0)
                        ) as mock,
                        self.assertRaises(SystemExit) as passed,
                    ):
                        runpy.run_path(str(script), run_name="__main__")
                    self.assertEqual(0, passed.exception.code)
                    mock.assert_called_once_with(command, check=False)


if __name__ == "__main__":
    unittest.main()
