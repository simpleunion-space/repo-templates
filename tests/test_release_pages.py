"""Exercise local documentation validation for release preparation."""

import tempfile
import unittest
from pathlib import Path

from tools.release import release_pages as pages

ROOT = Path(__file__).resolve().parents[1]


def fixture_site(version):
    files = {
        ".nojekyll": b"",
        "assets/docs.css": b"body {}",
        "assets/theme.js": b"(() => {})()",
    }
    for path, lang in pages.PAGES.items():
        if path.startswith("issue-templates/"):
            files[path] = b"Fixture template"
        if lang:
            files[path] = (
                f'<html lang="{lang}"><select id="site-theme"></select>'
                f"<main><h1>Catalog</h1><h2>{version}</h2></main></html>"
            ).encode()
    return files


class SitePreparationTests(unittest.TestCase):
    def setUp(self):
        (ROOT / "builds/tmp/tests").mkdir(parents=True, exist_ok=True)
        self.directory = Path(
            self.enterContext(tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests"))
        )
        self.site = self.directory / "site"
        self.site.mkdir()

    def write_site(self, files):
        for name, contents in files.items():
            path = self.site / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(contents)

    def test_site_inventory_rejects_local_files_and_wrong_version(self):
        files = fixture_site("1.1.1")
        self.write_site(files)
        self.assertEqual(pages.read_site(self.site), files)
        self.assertEqual("1.1.1", pages.validate_site(files, "1.1.1"))
        with self.assertRaisesRegex(ValueError, "version"):
            pages.validate_site(files, "1.1.2")
        local = self.site / ".env.example"
        local.write_bytes(b"local fixture")
        with self.assertRaisesRegex(ValueError, "Local or hidden"):
            pages.read_site(self.site)

    def test_site_inventory_rejects_links(self):
        self.write_site(fixture_site("1.1.1"))
        link = self.site / "linked.html"
        try:
            link.symlink_to(self.site / "index.html")
        except OSError:
            self.skipTest("This filesystem cannot create a test symlink")
        with self.assertRaisesRegex(ValueError, "Link"):
            pages.read_site(self.site)

    def test_validation_requires_both_languages_and_assets(self):
        files = fixture_site("1.1.1")
        for name in pages.PAGES:
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "missing"):
                incomplete = {key: value for key, value in files.items() if key != name}
                pages.validate_site(incomplete, "1.1.1")
        files["changelog_EN/index.html"] = fixture_site("1.1.2")["changelog_EN/index.html"]
        with self.assertRaisesRegex(ValueError, "changelogs must match"):
            pages.validate_site(files, "1.1.1")

    def test_prepared_site_rejects_broken_links_and_anchors(self):
        files = fixture_site("1.1.1")
        html = files["index.html"]
        files["index.html"] = html + b'<a href="development/#missing">link</a>'
        with self.assertRaisesRegex(ValueError, "Missing static site anchor"):
            pages.validate_site(files, "1.1.1")
        files["index.html"] = html + b'<a href="missing/">link</a>'
        with self.assertRaisesRegex(ValueError, "Broken static site link"):
            pages.validate_site(files, "1.1.1")


if __name__ == "__main__":
    unittest.main()
