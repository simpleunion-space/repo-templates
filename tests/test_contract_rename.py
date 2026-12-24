"""Verify template tokens and Git worktree checks."""

import json
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from tools.scripts import template_receipt, verify_template

ROOT = Path(__file__).resolve().parents[1]
LEGACY_TOKEN = "PROJECT_" + "NAME"


class RenamedContractTests(unittest.TestCase):
    def test_profile_manifests_and_paths_use_new_names(self):
        profiles = sorted((ROOT / "src").glob("*-tmpl"))
        self.assertEqual(len(profiles), 20)
        manifests = [ROOT / "src/base-tmpl/.template/template.json"] + [
            profile / ".template/profile.json"
            for profile in profiles
            if profile.name != "base-tmpl"
        ]
        for path in manifests:
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["id"], path.parents[1].name.removesuffix("-tmpl"))
            self.assertIn("PRJ_NAME", data["requiredTokens"], str(path))
            self.assertNotIn(LEGACY_TOKEN, data["requiredTokens"], str(path))
        for path in (ROOT / "src").rglob("*"):
            self.assertNotIn("{{" + LEGACY_TOKEN + "}}", path.name)
            self.assertNotIn("-template", path.name.casefold())
        self.assertTrue((ROOT / "src/base-tmpl/tools/scripts/verify_template.py").is_file())
        self.assertTrue((ROOT / "tools/scripts/verify_template.py").is_file())
        self.assertTrue((ROOT / "repo-template.code-workspace").is_file())

    def test_receipt_requires_profile_graph_effective_settings_and_base_paths(self):
        generation = {
            "mode": "profiles",
            "name": "Demo",
            "profiles": ["net-library"],
            "versions": {"DotnetSdkVersion": "10.0.302", "TargetFramework": "net10.0"},
        }
        receipt = {
            "schemaVersion": 1,
            "source": "release",
            "templates": [
                {"profile": name, "version": "1.1.2"} for name in ("base", "net", "net-library")
            ],
            "generation": generation,
            "contract": {
                "pathRequirements": [
                    {"path": name, "kind": kind, "status": "required"}
                    for name, kind in template_receipt.minimum_contract(
                        generation, legacy=False
                    ).items()
                ]
            },
        }
        self.assertEqual(receipt, template_receipt.normalized_receipt(receipt))
        mutations = (
            (
                lambda value: value["templates"].append(
                    {"profile": "invented", "version": "1.1.2"}
                ),
                "templates disagrees",
            ),
            (lambda value: value["templates"].pop(1), "templates disagrees"),
            (
                lambda value: value["generation"]["versions"].update(PythonVersion="3.13"),
                "settings unrelated",
            ),
            (
                lambda value: value["generation"]["versions"].update(DotnetSdkVersion="bogus"),
                "DOTNET_SDK_VERSION",
            ),
            (lambda value: value["contract"]["pathRequirements"].pop(0), "Missing required base"),
            (lambda value: value["generation"].update(profiles=["invented"]), "disagrees"),
        )
        for mutate, error in mutations:
            with self.subTest(error=error):
                invalid = deepcopy(receipt)
                mutate(invalid)
                with self.assertRaisesRegex(ValueError, error):
                    template_receipt.normalized_receipt(invalid)
        named = deepcopy(receipt)
        named["generation"].pop("profiles")
        named["generation"].update(
            mode="components", components=[{"profile": "net", "name": "Core"}]
        )
        with self.assertRaisesRegex(ValueError, "Named components"):
            template_receipt.normalized_receipt(named)

    def test_legacy_ansible_optional_docs_contract_can_be_replayed(self):
        generation = {"mode": "profiles", "name": "Legacy", "profiles": ["ansible"]}
        profiles = {"base", "iac-base", "ansible"}
        requirements = [
            {"path": path, "kind": kind, "status": "required"}
            for path, kind in template_receipt.minimum_contract(generation, True, profiles).items()
        ]
        requirements.append({"path": "docs", "kind": "directory", "status": "optional"})
        receipt = {
            "schemaVersion": 1,
            "source": "release",
            "templates": [{"profile": name, "version": "1.0.6"} for name in sorted(profiles)],
            "generation": generation,
            "contract": {"pathRequirements": requirements},
        }
        self.assertEqual(receipt, template_receipt.normalized_receipt(receipt))

    def test_portable_parent_rules_match_the_profile_manifests(self):
        parents = {}
        for profile in (ROOT / "src").glob("*-tmpl"):
            manifest = profile / ".template/profile.json"
            if manifest.exists():
                profile = json.loads(manifest.read_text(encoding="utf-8"))
                parents[profile["id"]] = profile["parentProfile"]
        self.assertEqual(parents, template_receipt.PROFILE_PARENTS)

    def test_receipt_requires_new_profile_infrastructure_from_113(self):
        profiles_and_versions = (
            ("python", {"PythonVersion": "3.12"}),
            ("mkdocs-site", {"PythonVersion": "3.12"}),
            (
                "net-unity",
                {
                    "DotnetSdkVersion": "10.0.302",
                    "TargetFramework": "net10.0",
                    "UnityVersion": "6000.3.28f1",
                },
            ),
        )
        for profile, versions in profiles_and_versions:
            generation = {
                "mode": "profiles",
                "name": "Demo",
                "profiles": [profile],
                "versions": versions,
            }
            applied = template_receipt.expected_profiles(generation)
            required = template_receipt.minimum_contract(
                generation, False, applied, release_numbers=(1, 1, 3)
            )
            receipt = {
                "schemaVersion": 1,
                "source": "release",
                "templates": [{"profile": name, "version": "1.1.3"} for name in sorted(applied)],
                "generation": generation,
                "contract": {
                    "pathRequirements": [
                        {"path": path, "kind": kind, "status": "required"}
                        for path, kind in required.items()
                    ]
                },
            }
            self.assertEqual(receipt, template_receipt.normalized_receipt(receipt))
            for path in template_receipt.PROFILE_FILES_113[profile]:
                with self.subTest(profile=profile, path=path):
                    invalid = deepcopy(receipt)
                    invalid["contract"]["pathRequirements"] = [
                        row
                        for row in invalid["contract"]["pathRequirements"]
                        if row["path"] != path
                    ]
                    with self.assertRaisesRegex(
                        ValueError, "Missing required profile path requirement"
                    ):
                        template_receipt.normalized_receipt(invalid)
                    for entry in invalid["templates"]:
                        entry["version"] = "1.1.2"
                    self.assertEqual(invalid, template_receipt.normalized_receipt(invalid))

    def test_generated_verifier_rejects_unresolved_legacy_token(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary:
            output = Path(temporary) / "project"
            result = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "tools/generators/generate_repository.py"),
                    "--profile",
                    "base",
                    "--name",
                    "Demo",
                    "--destination",
                    str(output),
                ],
                cwd=ROOT,
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            with (output / "README.md").open("a", encoding="utf-8") as stream:
                stream.write("\n{{" + LEGACY_TOKEN + "}}\n")
            result = subprocess.run(
                [sys.executable, "tools/scripts/verify_template.py"],
                cwd=output,
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Unresolved template tokens", result.stderr)


class GitWorktreeTests(unittest.TestCase):
    def setup_paths(self):
        root = Path(
            self.enterContext(tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests"))
        ).resolve()
        checkout = root / "checkout"
        checkout.mkdir()
        return root, checkout

    def git(self, root, *args):
        subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=True)

    def test_skip_inaccessible_linked_metadata_but_keep_contract_checks(self):
        root, checkout = self.setup_paths()
        (checkout / ".git").write_text(
            f"gitdir: {root / 'unmounted/.git/worktrees/checkout'}\n", encoding="utf-8"
        )
        generation = {"mode": "profiles", "name": "Demo", "profiles": ["base"]}
        requirements = [
            {"path": name, "kind": kind, "status": "required"}
            for name, kind in template_receipt.minimum_contract(generation, legacy=True).items()
        ]
        for item in requirements:
            path = checkout / item["path"]
            if item["kind"] == "directory":
                path.mkdir(exist_ok=True, parents=True)
            else:
                path.parent.mkdir(exist_ok=True, parents=True)
                path.touch()
        (checkout / "templates.json").write_text(
            json.dumps(
                {
                    "schemaVersion": 1,
                    "source": "working-tree",
                    "templates": [{"profile": "base", "version": "1.0.6"}],
                    "generation": generation,
                    "contract": {"pathRequirements": requirements},
                }
            ),
            encoding="utf-8",
        )
        readme = checkout / "README.md"
        readme.write_text("fixture\n", encoding="utf-8")
        verifier = ROOT / "tools/scripts/verify_template.py"

        def check():
            return subprocess.run(
                [sys.executable, str(verifier)],
                cwd=checkout,
                text=True,
                capture_output=True,
                check=False,
            )

        result = check()
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertIn("SKIP: Git whitespace check", result.stdout)
        readme.unlink()
        result = check()
        self.assertNotEqual(0, result.returncode)
        self.assertIn("Required file is missing: README.md", result.stderr)

    def test_accessible_linked_worktree_checks_both_diffs(self):
        root, checkout = self.setup_paths()
        checkout.rmdir()
        repo = root / "main"
        repo.mkdir()
        self.git(repo, "init", "-q")
        (repo / "README.md").write_text("fixture\n", encoding="utf-8")
        self.git(repo, "add", "README.md")
        self.git(
            repo,
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "commit",
            "-qm",
            "fixture",
        )
        self.git(repo, "worktree", "add", "--detach", str(checkout), "HEAD")
        verify_template.verify_git(checkout)

        (checkout / "README.md").write_text("trailing space \n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "trailing whitespace") as unstaged:
            verify_template.verify_git(checkout)
        self.assertIsInstance(unstaged.exception.__cause__, subprocess.CalledProcessError)
        self.assertEqual(["diff", "--check"], unstaged.exception.__cause__.cmd[-2:])
        self.git(checkout, "add", "README.md")
        with self.assertRaisesRegex(ValueError, "trailing whitespace") as staged:
            verify_template.verify_git(checkout)
        self.assertIsInstance(staged.exception.__cause__, subprocess.CalledProcessError)
        self.assertEqual(["diff", "--cached", "--check"], staged.exception.__cause__.cmd[-3:])

    def test_malformed_link_fails(self):
        _, checkout = self.setup_paths()
        (checkout / ".git").write_text("gitdir: \n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Invalid Git worktree link"):
            verify_template.verify_git(checkout)
