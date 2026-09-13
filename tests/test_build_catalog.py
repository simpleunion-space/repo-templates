#!/usr/bin/env python3
import json
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

from tools.build_catalog import (
    ARCHIVE_NAME,
    ARCHIVE_ROOT,
    ARTIFACT_TYPE,
    CHECKSUMS_NAME,
    MANIFEST_NAME,
    MANIFEST_SCHEMA_VERSION,
    PROFILES,
    build_catalog_assets,
    sha256_file,
)

ROOT = Path(__file__).resolve().parents[1]


class CatalogBuildTests(unittest.TestCase):
    def test_local_catalog_assets_are_deterministic_and_describe_all_profiles(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            temporary_root = Path(temporary)
            first = build_catalog_assets(ROOT, temporary_root / "first")
            second = build_catalog_assets(ROOT, temporary_root / "second")

            self.assertEqual(first.archive.read_bytes(), second.archive.read_bytes())
            self.assertEqual(first.manifest.read_bytes(), second.manifest.read_bytes())
            self.assertEqual(
                first.checksums.read_bytes(),
                second.checksums.read_bytes(),
            )

            manifest = json.loads(first.manifest.read_text(encoding="utf-8"))
            self.assertEqual(ARTIFACT_TYPE, manifest["artifact_type"])
            self.assertEqual(MANIFEST_SCHEMA_VERSION, manifest["schema_version"])
            self.assertNotIn("commit", manifest)
            self.assertNotIn("tag", manifest)
            self.assertNotIn("timestamp", manifest)
            self.assertEqual(
                list(PROFILES),
                [profile["name"] for profile in manifest["profiles"]],
            )
            self.assertTrue(manifest["catalog_content_sha256"])
            self.assertTrue(
                all(profile["content_sha256"] for profile in manifest["profiles"]),
            )

            with tarfile.open(first.archive, mode="r:gz") as package:
                names = package.getnames()
                self.assertIn(f"{ARCHIVE_ROOT}/README.md", names)
                self.assertIn(
                    f"{ARCHIVE_ROOT}/src/base-template/.template/template.json",
                    names,
                )
                self.assertNotIn(f"{ARCHIVE_ROOT}/build/catalog/{ARCHIVE_NAME}", names)
                self.assertTrue(
                    all(member.mtime == 0 for member in package.getmembers()),
                )

            self.assertEqual(
                [
                    f"{sha256_file(first.archive)}  {ARCHIVE_NAME}",
                    f"{sha256_file(first.manifest)}  {MANIFEST_NAME}",
                ],
                first.checksums.read_text(encoding="utf-8").splitlines(),
            )
            self.assertEqual(CHECKSUMS_NAME, first.checksums.name)

    def test_builder_runs_without_a_git_directory_and_hashes_content_changes(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            temporary_root = Path(temporary)
            catalog = temporary_root / "catalog"
            template = catalog / "src" / "alpha-template"
            template.mkdir(parents=True)
            template.joinpath("marker.txt").write_text("one\n", encoding="utf-8")
            catalog.joinpath("README.md").write_text("Catalog\n", encoding="utf-8")
            generated = catalog / "release-assets"
            generated.mkdir()
            generated.joinpath("ignored.txt").write_text(
                "local state\n",
                encoding="utf-8",
            )

            before = build_catalog_assets(
                catalog,
                temporary_root / "before",
                profiles=("alpha",),
            )
            template.joinpath("marker.txt").write_text("two\n", encoding="utf-8")
            after = build_catalog_assets(
                catalog,
                temporary_root / "after",
                profiles=("alpha",),
            )

            before_manifest = json.loads(before.manifest.read_text(encoding="utf-8"))
            after_manifest = json.loads(after.manifest.read_text(encoding="utf-8"))
            self.assertNotEqual(
                before_manifest["catalog_content_sha256"],
                after_manifest["catalog_content_sha256"],
            )
            self.assertNotEqual(before.archive.read_bytes(), after.archive.read_bytes())
            self.assertFalse((catalog / ".git").exists())
            with tarfile.open(before.archive, mode="r:gz") as package:
                self.assertNotIn(
                    f"{ARCHIVE_ROOT}/release-assets/ignored.txt",
                    package.getnames(),
                )

    def test_jekyll_builds_the_bilingual_pages_site(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            site = Path(temporary) / "site"
            result = self.run_jekyll(site)

            self.assertEqual(0, result.returncode, result.stdout + result.stderr)
            self.assertTrue((site / "index.html").is_file())
            self.assertTrue((site / "index_EN" / "index.html").is_file())

    def test_build_script_replaces_only_its_output_directories(self) -> None:
        build_script = (ROOT / "tools" / "scripts" / "build.sh").read_text(
            encoding="utf-8",
        )

        self.assertIn("rm -rf build/catalog build/site", build_script)
        self.assertNotIn("rm -rf build\n", build_script)
        self.assertIn('mv "$temporary_root/catalog" build/catalog', build_script)
        self.assertIn('mv "$temporary_root/site" build/site', build_script)

    @staticmethod
    def run_jekyll(site: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                "jekyll",
                "build",
                "--disable-disk-cache",
                "--source",
                "docs",
                "--destination",
                str(site),
            ],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
        )


if __name__ == "__main__":
    unittest.main()
