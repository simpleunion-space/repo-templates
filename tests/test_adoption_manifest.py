"""Checks for truthful first-time template adoption records."""

from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "adoption_manifest", ROOT / "tools/generators/adoption_manifest.py"
)
adoption = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(adoption)
AdoptionError = adoption.AdoptionError
validate_adoption = adoption.validate_adoption
repository_tree_sha256 = adoption.repository_tree_sha256


def digest(char: str = "a") -> str:
    return char * 64


class AdoptionManifestTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for name in ("src", "tests", "tools", "docs", "make", ".template"):
            (self.root / name).mkdir()
        for name in ("AGENTS.md", "README.md"):
            (self.root / name).write_text("project\n", encoding="utf-8")
        (self.root / "make/Makefile").write_text(
            "\n".join(
                f"{target}:\n\t@echo {target}"
                for target in (
                    "help",
                    "verify",
                    "tests",
                    "build",
                    "up",
                    "down",
                )
            )
            + "\n",
            encoding="utf-8",
        )
        self.manifest_path = self.root / ".template/initial-adoption.json"
        self.manifest = {
            "schemaVersion": 1,
            "applicationType": "initial-adoption",
            "project": {"name": "Example", "repository": "example"},
            "templateSnapshot": {
                "repository": "repo-template",
                "baseRevision": "1" * 40,
                "kind": "working-tree-catalog",
                "catalogManifestSha256": digest("b"),
                "catalogContentSha256": digest("c"),
                "archiveSha256": digest("d"),
                "repositoryTreeSha256": digest("e"),
                "profiles": [
                    {"name": "base", "contentSha256": digest("1")},
                    {"name": "net", "contentSha256": digest("2")},
                    {"name": "net-library", "contentSha256": digest("3")},
                ],
            },
            "composition": [
                {"profile": "base", "components": []},
                {"profile": "net", "components": []},
                {"profile": "net-library", "components": ["Domain"]},
            ],
            "projectDifferences": [
                {"area": "solution", "paths": ["src/Domain"], "reason": "Existing domain module."}
            ],
        }
        self.write_manifest()

    def write_manifest(self) -> None:
        self.manifest_path.write_text(json.dumps(self.manifest), encoding="utf-8")

    def test_valid_initial_adoption_passes(self) -> None:
        message = validate_adoption(self.root)
        self.assertIn("first-time adoption", message)

    def test_rejects_claim_that_project_was_generated(self) -> None:
        self.manifest["applicationType"] = "generated"
        self.write_manifest()
        with self.assertRaisesRegex(AdoptionError, "applicationType"):
            validate_adoption(self.root)

    def test_rejects_mixed_profile_families(self) -> None:
        self.manifest["templateSnapshot"]["profiles"].append(
            {"name": "python", "contentSha256": digest("4")}
        )
        self.manifest["composition"].append({"profile": "python", "components": []})
        self.write_manifest()
        with self.assertRaisesRegex(AdoptionError, "mixes template branches"):
            validate_adoption(self.root)

    def test_rejects_unsafe_difference_path(self) -> None:
        self.manifest["projectDifferences"][0]["paths"] = ["../outside"]
        self.write_manifest()
        with self.assertRaisesRegex(AdoptionError, "safe repository-relative"):
            validate_adoption(self.root)

    def test_rejects_missing_common_make_goal(self) -> None:
        (self.root / "make/Makefile").write_text("help:\n", encoding="utf-8")
        with self.assertRaisesRegex(AdoptionError, "does not declare required targets"):
            validate_adoption(self.root)

    def test_rejects_missing_profile_checksum(self) -> None:
        self.manifest["templateSnapshot"]["profiles"][0]["contentSha256"] = "bad"
        self.write_manifest()
        with self.assertRaisesRegex(AdoptionError, "invalid name or checksum"):
            validate_adoption(self.root)

    def test_rejects_profile_order_that_does_not_apply_foundation_first(self) -> None:
        self.manifest["composition"][1], self.manifest["composition"][2] = (
            self.manifest["composition"][2],
            self.manifest["composition"][1],
        )
        self.write_manifest()
        with self.assertRaisesRegex(AdoptionError, "foundation immediately after base"):
            validate_adoption(self.root)

    def test_template_tree_hash_ignores_generated_output_and_tracks_source(self) -> None:
        source = self.root / "src/example.txt"
        source.write_text("one\n", encoding="utf-8")
        first = repository_tree_sha256(self.root)
        (self.root / ".tmp").mkdir()
        (self.root / ".tmp/generated.txt").write_text("volatile\n", encoding="utf-8")
        self.assertEqual(first, repository_tree_sha256(self.root))
        source.write_text("two\n", encoding="utf-8")
        self.assertNotEqual(first, repository_tree_sha256(self.root))


if __name__ == "__main__":
    unittest.main()
