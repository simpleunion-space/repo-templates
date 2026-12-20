"""Exercise Pages publication using only fixture Git remotes and HTTP responses."""

import io
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.scripts import release_pages as pages

ROOT = Path(__file__).resolve().parents[1]


def fixture_site(version):
    files = {
        ".nojekyll": b"",
        "assets/docs.css": b"body {}",
        "assets/theme.js": b"(() => {})()",
    }
    for path, (_, lang) in pages.PAGES.items():
        if lang:
            files[path] = (
                f'<html lang="{lang}"><select id="site-theme"></select>'
                f"<main><h1>Catalog</h1><h2>{version}</h2></main></html>"
            ).encode()
    return files


class Response(io.BytesIO):
    status = 200

    def __init__(self, address, contents):
        super().__init__(contents)
        self.address = address

    def geturl(self):
        return self.address


class PagesPublicationTests(unittest.TestCase):
    def setUp(self):
        (ROOT / ".tmp").mkdir(exist_ok=True)
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT / ".tmp")))
        self.root = self.directory / "catalog"
        self.root.mkdir()
        self.remote = self.directory / "remote.git"
        self.remote.mkdir()
        self.git(self.root, "init", "--quiet", "--initial-branch=master")
        self.git(self.root, "config", "user.name", "Pages Fixture")
        self.git(self.root, "config", "user.email", "pages-fixture@example.invalid")
        self.git(self.root, "config", "commit.gpgsign", "false")
        (self.root / "VERSION").write_bytes(b"1.1.1\n")
        self.git(self.root, "add", "VERSION")
        self.git(self.root, "commit", "--quiet", "-m", "Fixture")
        self.git(self.remote, "init", "--quiet", "--bare")
        self.git(self.root, "push", str(self.remote), "master:master")
        self.site = self.directory / "site"
        self.site.mkdir()

    @staticmethod
    def git(root, *args):
        return pages.git_command(root, *args).stdout

    def write_site(self, files):
        for name, contents in files.items():
            path = self.site / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(contents)

    def test_only_pages_branch_is_updated_and_repeated_publish_is_noop(self):
        files = fixture_site("1.1.1")
        self.assertTrue(pages.push_site(self.root, str(self.remote), files, "1.1.1"))
        self.assertEqual(pages.branch_site(self.remote, pages.PAGES_BRANCH), files)
        self.assertFalse(pages.push_site(self.root, str(self.remote), files, "1.1.1"))
        # A newer version creates an ordinary child commit and leaves source history alone.
        newer = fixture_site("1.1.2")
        self.assertTrue(pages.push_site(self.root, str(self.remote), newer, "1.1.2"))
        with self.assertRaisesRegex(ValueError, "newer version 1.1.2"):
            pages.push_site(self.root, str(self.remote), files, "1.1.1")
        self.assertEqual(pages.branch_site(self.remote, pages.PAGES_BRANCH), newer)
        self.assertEqual(pages.branch_site(self.remote, pages.PAGES_BRANCH + "~1"), files)
        self.assertEqual(b"1.1.1\n", self.git(self.remote, "show", "master:VERSION"))
        self.assertEqual(b"master\n", self.git(self.root, "branch", "--show-current"))
        self.assertEqual(b"", self.git(self.root, "status", "--short", "--untracked-files=no"))

    def test_refuses_unrecognized_branch_and_changed_same_version(self):
        self.git(self.root, "push", str(self.remote), "master:gh-pages")
        with self.assertRaisesRegex(ValueError, "nojekyll"):
            pages.push_site(self.root, str(self.remote), fixture_site("1.1.1"), "1.1.1")
        self.assertEqual(b"1.1.1\n", self.git(self.remote, "show", "gh-pages:VERSION"))
        self.git(self.remote, "branch", "-D", "gh-pages")
        files = fixture_site("1.1.1")
        pages.push_site(self.root, str(self.remote), files, "1.1.1")
        modified = dict(files, **{"assets/docs.css": b"/* different */"})
        with self.assertRaisesRegex(ValueError, "different materials"):
            pages.push_site(self.root, str(self.remote), modified, "1.1.1")
        self.assertEqual(pages.branch_site(self.remote, pages.PAGES_BRANCH), files)

    def test_push_is_non_force_and_concurrent_conflict_propagates(self):
        real_git = pages.git_command

        def git(root, *args, **kwargs):
            if args[0] == "push":
                self.assertEqual(
                    args, ("push", str(self.remote), f"{pages.PAGES_BRANCH}:{pages.PAGES_BRANCH}")
                )
                raise subprocess.CalledProcessError(1, args)
            return real_git(root, *args, **kwargs)

        with (
            patch.object(pages, "git_command", side_effect=git),
            self.assertRaises(subprocess.CalledProcessError),
        ):
            pages.push_site(self.root, str(self.remote), fixture_site("1.1.1"), "1.1.1")

    def test_site_inventory_rejects_local_files_and_wrong_version(self):
        files = fixture_site("1.1.1")
        self.write_site(files)
        self.assertEqual(pages.read_site(self.site), files)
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

    def test_verification_retries_soft_404_and_checks_both_languages_assets(self):
        files = fixture_site("1.1.1")
        self.write_site(files)
        base = "https://owner.gitverse.site/project/"
        routes = {base + route: files[name] for name, (route, _) in pages.PAGES.items()}
        requests = []

        def fetch(address, **kwargs):
            requests.append(address)
            content = b"Page not found" if len(requests) == 1 else routes[address]
            return Response(address, content)

        with patch.object(pages, "urlopen", side_effect=fetch), patch.object(pages, "sleep"):
            pages.verify_site("gitverse", "owner/project", "1.1.1", self.site)
        self.assertEqual([base, *routes], requests)

        with (
            patch.object(pages, "urlopen", side_effect=lambda url, **_: Response(url, b"404")),
            patch.object(pages, "sleep"),
            patch.object(pages, "VERIFY_ATTEMPTS", 2),
            self.assertRaisesRegex(ValueError, "did not serve"),
        ):
            pages.verify_site("github", "owner/project", "1.1.1", self.site)

    def test_publication_uses_selected_host_and_verified_file_snapshot(self):
        files = fixture_site("1.1.1")
        self.write_site(files)
        with (
            patch.object(pages, "remote_url", return_value=str(self.remote)),
            patch.object(pages, "repository_for_remote", return_value="owner/project"),
            patch.object(pages, "verify_files") as verify,
        ):
            self.assertTrue(pages.publish_site(self.root, "github", self.site, "1.1.1"))
            verify.assert_called_once_with("github", "owner/project", "1.1.1", files)
        with self.assertRaisesRegex(ValueError, "Unsupported Pages"):
            pages.publish_site(self.root, "gitflic", self.site, "1.1.1")


if __name__ == "__main__":
    unittest.main()
