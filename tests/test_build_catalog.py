import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urljoin, urlsplit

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
                    f"{ARCHIVE_ROOT}/src/base-tmpl/.template/template.json",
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
            template = catalog / "src" / "alpha-tmpl"
            template.mkdir(parents=True)
            template.joinpath("marker.txt").write_text("one\n", encoding="utf-8")
            catalog.joinpath("README.md").write_text("Catalog\n", encoding="utf-8")
            catalog.joinpath("VERSION").write_text("1.0.0\n", encoding="utf-8")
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
            for baseurl in ("", "/repo-templates"):
                with self.subTest(baseurl=baseurl):
                    site = Path(temporary) / (baseurl.strip("/") or "root")
                    result = self.run_jekyll(site, baseurl)
                    self.assertEqual(0, result.returncode, result.stdout + result.stderr)
                    for name in ("releases", "hosting", "github"):
                        for suffix in ("", "_EN"):
                            route = f"{name}{suffix}"
                            self.assertFalse((site / route).exists(), route)
                            self.assertFalse((site / f"{route}.md").exists(), route)
                    for russian, english in (
                        ("", "index_EN/"),
                        ("architecture/", "architecture_EN/"),
                        ("changelog/", "changelog_EN/"),
                    ):
                        for page, language, alternate, alternate_lang in (
                            (russian, "ru", english, "en"),
                            (english, "en", russian, "ru"),
                        ):
                            html = (site / page / "index.html").read_text(encoding="utf-8")
                            self.assertIn(f'<html lang="{language}">', html)
                            self.assertIn(f'<span lang="{language}" aria-current="true">', html)
                            self.assertIn('<select id="site-theme">', html)
                            for option in ("system", "light", "dark"):
                                self.assertIn(f'<option value="{option}">', html)
                            links = re.findall(rf'<a href="([^"]+)" lang="{alternate_lang}" ', html)
                            origin = f"https://pages.example.test{baseurl}/{page}"
                            self.assertEqual(
                                [f"{baseurl}/{alternate}"],
                                [urlsplit(urljoin(origin, href)).path for href in links],
                                page,
                            )

                    for page in site.rglob("*.html"):
                        page_path = page.relative_to(site).as_posix()
                        origin = f"https://pages.example.test{baseurl}/{page_path}"
                        for link in re.findall(
                            r'(?:href|src)="([^"]+)"', page.read_text(encoding="utf-8")
                        ):
                            url = urlsplit(urljoin(origin, link))
                            if url.netloc != "pages.example.test":
                                continue
                            self.assertTrue(url.path.startswith(f"{baseurl}/"), (page_path, link))
                            local_path = url.path.removeprefix(f"{baseurl}/")
                            self.assertNotEqual(".md", Path(local_path).suffix, (page_path, link))
                            target = site / local_path
                            if url.path.endswith("/"):
                                target /= "index.html"
                            self.assertTrue(target.is_file(), (page_path, link, target))

    @unittest.skipIf(os.name == "nt", "the executable Python Jekyll fixture uses a POSIX shebang")
    def test_build_script_isolates_outputs_and_rejects_invalid_path(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT / ".tmp") as temporary:
            project = Path(temporary)
            bin_dir = project / "bin"
            bin_dir.mkdir()
            tools = project / "tools"
            tools.mkdir()
            stub = """\
import sys
from pathlib import Path

target = Path(sys.argv[sys.argv.index(OPTION) + 1])
target.mkdir(parents=True, exist_ok=True)
(target / "result").write_text(ARTIFACT)
"""
            (tools / "build_catalog.py").write_text(
                'OPTION = "--output-dir"\nARTIFACT = "catalog"\n' + stub, encoding="utf-8"
            )
            jekyll = bin_dir / "jekyll"
            jekyll.write_text(
                '#!/usr/bin/env python3\nOPTION = "--destination"\nARTIFACT = "site"\n' + stub,
                encoding="utf-8",
            )
            jekyll.chmod(0o755)
            env = dict(os.environ, PATH=str(bin_dir) + os.pathsep + os.environ["PATH"])
            command = [sys.executable, str(ROOT / "tools/scripts/build.py")]
            for config in ("Debug", "Release"):
                env["TEMPLATE_BUILD_CONFIGURATION"] = config
                result = subprocess.run(
                    command, cwd=project, env=env, capture_output=True, check=False
                )
                self.assertEqual(0, result.returncode, result.stderr)
                for artifact in ("catalog", "site"):
                    marker = project / "builds" / artifact / config.lower() / "result"
                    self.assertEqual(artifact, marker.read_text().strip())
                    marker.write_text(config)
            env["TEMPLATE_BUILD_CONFIGURATION"] = "Debug"
            self.assertEqual(
                0, subprocess.run(command, cwd=project, env=env, check=False).returncode
            )
            for artifact in ("catalog", "site"):
                self.assertEqual(
                    "Release", (project / "builds" / artifact / "release/result").read_text()
                )
            env["TEMPLATE_BUILD_CONFIGURATION"] = "../other"
            self.assertNotEqual(
                0, subprocess.run(command, cwd=project, env=env, check=False).returncode
            )
            self.assertFalse((project / "other").exists())

    @staticmethod
    def run_jekyll(site: Path, baseurl: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                "jekyll",
                "build",
                "--disable-disk-cache",
                "--source",
                "docs",
                "--destination",
                str(site),
                "--baseurl",
                baseurl,
            ],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
        )


if __name__ == "__main__":
    unittest.main()
