"""Check that the generated MkDocs navigation and public pages remain valid."""

import os
import subprocess
import sys
import unittest
from contextlib import chdir
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

import yaml
from mkdocs.exceptions import Abort
from mkdocs.structure.files import File

ROOT = Path(__file__).resolve().parents[1]


def navigation_pages(node):
    """Yield the local files from arbitrarily nested MkDocs navigation."""
    if isinstance(node, str):
        target = urlsplit(node)
        if not (target.scheme or target.netloc) and node:
            yield node
    elif isinstance(node, dict):
        for value in node.values():
            yield from navigation_pages(value)
    elif isinstance(node, list):
        for value in node:
            yield from navigation_pages(value)


class SiteTests(unittest.TestCase):
    def test_build_keeps_local_files_out_of_public_site(self):
        scratch = ROOT / ".tmp"
        scratch.mkdir(exist_ok=True)
        sys.path.insert(0, str(ROOT / "tools/scripts"))
        from build import build_site

        with TemporaryDirectory(prefix="mkdocs-local-inputs-", dir=scratch) as temporary:
            path = Path(temporary).resolve()
            docs = path / "src/site"
            docs.mkdir(parents=True)
            (docs / "index.md").write_text("# Home\n", encoding="utf-8")
            (docs / "public.txt").write_text("public asset\n", encoding="utf-8")
            (docs / "fixture.pem").write_text("synthetic local secret\n", encoding="utf-8")
            (docs / ".env").write_text("SYNTHETIC_KEY=local\n", encoding="utf-8")
            config = yaml.safe_load((ROOT / "mkdocs.yml").read_text(encoding="utf-8"))
            config["nav"] = ["index.md"]
            (path / "mkdocs.yml").write_text(yaml.safe_dump(config), encoding="utf-8")
            output = path / "site"
            with chdir(path):
                build_site(output)
            self.assertTrue((output / "index.html").is_file())
            self.assertTrue((output / "public.txt").is_file())
            self.assertFalse((output / "fixture.pem").exists())
            self.assertFalse((output / ".env").exists())
            self.assertTrue((docs / "fixture.pem").is_file())
            self.assertTrue((docs / ".env").is_file())
            (docs / "index.md").write_text(
                "# Home\n\n[broken](#missing-anchor)\n", encoding="utf-8"
            )
            with (
                chdir(path),
                self.assertLogs("mkdocs", level="WARNING") as diagnostic,
                self.assertRaises(Abort),
            ):
                build_site(path / "broken-site")
            self.assertTrue(any("missing-anchor" in message for message in diagnostic.output))

    def test_navigation_pages_exist(self):
        config = yaml.safe_load((ROOT / "mkdocs.yml").read_text(encoding="utf-8"))
        pages = list(navigation_pages(config.get("nav", [])))
        self.assertTrue(pages)
        docs = (ROOT / config["docs_dir"]).resolve()
        for page in pages:
            path = (docs / page).resolve()
            self.assertTrue(path.is_relative_to(docs) and path.is_file(), page)

    def test_navigation_can_include_nested_groups_and_external_links(self):
        nav = [
            "index.md",
            {
                "Guides": [
                    {"Install": "guides/install.md"},
                    {"More": [{"Configuration": "guides/config file.md"}]},
                ]
            },
            {"Source": "https://example.test/"},
        ]
        self.assertEqual(
            ["index.md", "guides/install.md", "guides/config file.md"], list(navigation_pages(nav))
        )

        scratch = ROOT / ".tmp"
        scratch.mkdir(exist_ok=True)
        with TemporaryDirectory(prefix="mkdocs-navigation-", dir=scratch) as temporary:
            path = Path(temporary)
            docs = path / "site"
            (docs / "guides").mkdir(parents=True)
            (docs / "guides/install.md").write_text(
                "# Install\n\n## Requirements\n", encoding="utf-8"
            )
            (docs / "guides/config file.md").write_text("# Configuration\n", encoding="utf-8")
            config = yaml.safe_load((ROOT / "mkdocs.yml").read_text(encoding="utf-8"))
            config.update(docs_dir="site", site_dir="build", nav=nav)
            settings = path / "mkdocs.yml"
            settings.write_text(yaml.safe_dump(config), encoding="utf-8")
            command = [sys.executable, "-m", "mkdocs", "build", "--strict", "-f", str(settings)]
            for anchor, valid in (("requirements", True), ("missing-anchor", False)):
                with self.subTest(anchor=anchor):
                    (docs / "index.md").write_text(
                        f"# Home\n\n[Install](guides/install.md#{anchor})\n", encoding="utf-8"
                    )
                    result = subprocess.run(
                        command, capture_output=True, text=True, encoding="utf-8", check=False
                    )
                    self.assertEqual(valid, result.returncode == 0, result.stdout + result.stderr)
                    if not valid:
                        self.assertIn("missing-anchor", result.stderr)

    def test_built_public_urls_are_preserved(self):
        config = yaml.safe_load((ROOT / "mkdocs.yml").read_text(encoding="utf-8"))
        self.assertEqual("src/site", config["docs_dir"])
        self.assertFalse(config["use_directory_urls"])
        site = Path(os.environ.get("TEMPLATE_MKDOCS_TEST_SITE", ROOT / "builds/site/debug"))
        docs = ROOT / config["docs_dir"]
        pages = {"index.md", *navigation_pages(config.get("nav", []))}
        for page in sorted(pages):
            with self.subTest(page=page):
                path = Path(
                    File(page, str(docs), str(site), use_directory_urls=False).abs_dest_path
                )
                self.assertTrue(
                    path.resolve().is_relative_to(site.resolve()) and path.is_file(), path
                )


if __name__ == "__main__":
    unittest.main()
