"""The Ansible profile carries the shared Local VM stage contract."""

import unittest
from pathlib import Path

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
                    "run.ps1",
                    "runtime.ps1",
                    "preflight.ps1",
                    "sources-build.ps1",
                    "vm-lifecycle.ps1",
                    "deployment.ps1",
                    "acceptance.ps1",
                    "evidence.ps1",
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


if __name__ == "__main__":
    unittest.main()
