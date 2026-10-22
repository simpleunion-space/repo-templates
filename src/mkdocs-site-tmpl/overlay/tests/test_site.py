"""Check that the generated MkDocs navigation and public pages remain valid."""

import os
import unittest
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]


class SiteTests(unittest.TestCase):
    def test_navigation_pages_exist(self):
        config = yaml.safe_load((ROOT / "mkdocs.yml").read_text(encoding="utf-8"))
        pages = [entry for group in config.get("nav", []) for entry in group.values()]
        self.assertTrue(pages)
        for page in pages:
            self.assertTrue((ROOT / "src" / "site" / page).is_file(), page)

    def test_built_public_urls_are_preserved(self):
        config = yaml.safe_load((ROOT / "mkdocs.yml").read_text(encoding="utf-8"))
        self.assertEqual("src/site", config["docs_dir"])
        self.assertFalse(config["use_directory_urls"])
        site = Path(os.environ.get("TEMPLATE_MKDOCS_TEST_SITE", ROOT / "builds/site/debug"))
        for page in ("index.html", "index_EN.html"):
            with self.subTest(page=page):
                self.assertTrue((site / page).is_file())


if __name__ == "__main__":
    unittest.main()
