"""Verify deterministic releases and publication retries with local Git and API fixtures."""

import io
import json
import os
import subprocess
import tarfile
import tempfile
import unittest
from contextlib import redirect_stdout
from http.client import IncompleteRead
from pathlib import Path
from unittest.mock import call, patch
from urllib.error import HTTPError

from tools.scripts import release_config
from tools.scripts import release_publish as publisher
from tools.scripts import release_workflow as workflow
from tools.scripts.ci_checks import reported_stage
from tools.scripts.release_workflow import LEGACY_INVENTORY_HEADER, LEGACY_INVENTORY_NAME

TAG = "v1.0.0-rc.1+build.2"
REPOSITORY = "/repos/org/repo"
RELEASES = f"{REPOSITORY}/releases"
RELEASE_PAGE = f"{RELEASES}?per_page=30&page=1"
GITVERSE_RELEASE_BY_TAG = f"{RELEASES}/tags/v1.0.0-rc.1%2Bbuild.2"


class ReleaseWorkflowTests(unittest.TestCase):
    def setUp(self):
        Path(".tmp").mkdir(exist_ok=True)
        self.directory = Path(
            self.enterContext(tempfile.TemporaryDirectory(prefix="release-test-", dir=".tmp"))
        ).resolve()
        self.root = self.directory / "origin"
        self.root.mkdir()
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    key: value
                    for key, value in os.environ.items()
                    if not key.startswith("GIT_CONFIG_")
                },
                clear=True,
            )
        )
        self.git("init", "--quiet")
        self.git("config", "user.name", "Release Fixture")
        self.git("config", "user.email", "release-fixture@example.invalid")
        self.git("config", "core.autocrlf", "false")
        self.git("config", "commit.gpgsign", "false")
        self.git("config", "tag.gpgsign", "false")
        (self.root / "VERSION").write_bytes(b"1.0.0\n")
        self.git("add", "VERSION")
        self.git("commit", "--quiet", "-m", "Initial")
        self.git("tag", "-a", "v1.0.0", "-m", "Initial")
        self.git("remote", "add", "origin", ".")

    def git(self, *args):
        return workflow.git(self.root, *args).decode().strip()

    def test_source_uses_version_in_the_named_tag(self):
        self.git("tag", "-a", "v2.0.0", "-m", "Wrong version")
        (self.root / "VERSION").write_text("2.0.0\n", encoding="ascii")
        self.git("commit", "-a", "--quiet", "-m", "New working version")
        self.assertEqual("refs/tags/v1.0.0", workflow.source(self.root, "v1.0.0"))
        with self.assertRaisesRegex(ValueError, "must equal v1.0.0"):
            workflow.source(self.root, "v2.0.0")
        for tag in ("1.0.0", "v01.0.0", "v1.0.0-01", "v1.0.0+"):
            with self.subTest(tag=tag), self.assertRaises(ValueError):
                workflow.source(self.root, tag)
        with self.assertRaisesRegex(ValueError, "Local release tag v4.0.0"):
            workflow.source(self.root, "v4.0.0")

    def test_lightweight_release_tag_is_accepted_by_name(self):
        self.git("tag", "-f", "v1.0.0")
        self.assertEqual("refs/tags/v1.0.0", workflow.source(self.root, "v1.0.0"))

    def test_failed_stage_records_the_service_without_exc_details(self):
        error = publisher.ApiError("POST", "https://example.invalid/fixture-secret", 502)
        with (
            self.assertRaises(publisher.ApiError),
            reported_stage(self.root, "Publish release", "example API"),
        ):
            raise error
        (report,) = (self.root / "reports" / "ci").glob("*/report.md")
        content = report.read_text(encoding="utf-8")
        self.assertIn("Service: example API", content)
        self.assertIn("Status: **FAIL**", content)
        self.assertIn("HTTP 502", content)
        self.assertNotIn("fixture-secret", content)

    def prepare_fixture(self):
        self.select_tracked_archive(extra=(".gitignore",))
        (self.root / ".gitignore").write_text(".tmp/\nbuilds/\nreports/\n.env\n", encoding="utf-8")
        self.git("commit", "-a", "--quiet", "-m", "Ignore local outputs")
        self.git("tag", "-d", "v1.0.0")
        (self.root / ".env").write_text(
            "UNITY_SERVICE_ACCOUNT_ID=fixture-id\nUNITY_SERVICE_ACCOUNT_SECRET=fixture-secret\n"
            "GITHUB_API_TOKEN=fixture-gh\nGITVERSE_API_TOKEN=fixture-gv\nGITFLIC_API_TOKEN=fixture-gf\n",
            encoding="utf-8",
        )

        def local_checks(checkout, env):
            self.assertEqual("", workflow.git(checkout, "tag", "--list").decode().strip())
            self.assertNotIn("GITHUB_API_TOKEN", env)
            self.assertNotIn("GITVERSE_API_TOKEN", env)
            self.assertNotIn("GITFLIC_API_TOKEN", env)
            self.assertEqual(str(self.root / ".env"), env["UNITY_ENV_FILE"])
            self.assertFalse((checkout / ".env").exists())
            site = checkout / "builds/site/release"
            for name in (
                "index.html",
                "index_EN/index.html",
                "changelog/index.html",
                "changelog_EN/index.html",
                ".nojekyll",
                "assets/docs.css",
                "assets/theme.js",
            ):
                file = site / name
                file.parent.mkdir(parents=True, exist_ok=True)
                if name == ".nojekyll":
                    file.touch()
                elif name.endswith(".html"):
                    language = "en" if "_EN" in name else "ru"
                    file.write_text(
                        f'<html lang="{language}"><main><h2>1.0.0</h2>'
                        '<select id="site-theme"></select></main></html>',
                        encoding="utf-8",
                    )
                else:
                    file.write_bytes(b"reviewed asset")

        with patch.object(workflow, "local_release_checks", side_effect=local_checks):
            self.assertEqual("v1.0.0", workflow.prepare(self.root, self.tokens()))
        return workflow.output_path(self.root, "v1.0.0")

    @staticmethod
    def tokens():
        return {
            key: "fixture-token"
            for key in ("GITHUB_API_TOKEN", "GITVERSE_API_TOKEN", "GITFLIC_API_TOKEN")
        }

    def test_prepare_before_tag_and_publish_reviewed_materials_on_all_hosts(self):
        prepared = self.prepare_fixture()
        original = (prepared / "repo-templates-v1.0.0.tar.gz").read_bytes()
        self.assertEqual("", self.git("tag", "--list"))
        self.git("tag", "-a", "v1.0.0", "-m", "Reviewed")
        with (
            patch.object(workflow, "verify_remote_tag") as remote,
            patch.object(workflow, "repository_for_remote", return_value="owner/repo"),
            patch.object(workflow, "preflight") as preflight,
            patch.object(workflow, "publish") as publish,
            patch.object(workflow, "verify_published") as verify,
            patch.object(workflow, "publish_site") as pages,
            patch.object(workflow, "local_release_checks") as checks,
        ):
            workflow.publish_prepared(self.root, "v1.0.0", self.tokens())
            self.assertEqual(
                list(publisher.RELEASE_HOSTS), [item.args[1] for item in remote.call_args_list]
            )
            self.assertEqual(
                list(publisher.RELEASE_HOSTS), [item.args[0] for item in preflight.call_args_list]
            )
            self.assertEqual(
                list(publisher.RELEASE_HOSTS), [item.args[0] for item in publish.call_args_list]
            )
            self.assertEqual(
                list(publisher.RELEASE_HOSTS), [item.args[0] for item in verify.call_args_list]
            )
            self.assertEqual(
                ["github", "gitverse"], [item.args[1] for item in pages.call_args_list]
            )
            self.assertEqual(original, publish.call_args.args[2].read_bytes())
            checks.assert_not_called()

    def test_publish_refuses_missing_tag_and_changed_prepared_materials(self):
        prepared = self.prepare_fixture()
        with patch.object(workflow, "publish") as publish:
            with self.assertRaisesRegex(ValueError, "Local release tag v1.0.0"):
                workflow.publish_prepared(self.root, "v1.0.0", self.tokens())
            self.git("tag", "-a", "v1.0.0", "-m", "Reviewed")
            (prepared / "site/index.html").write_bytes(b"changed site")
            with self.assertRaisesRegex(ValueError, "materials changed"):
                workflow.publish_prepared(self.root, "v1.0.0", self.tokens())
            publish.assert_not_called()

    def test_publish_refuses_tag_with_different_contents_at_the_same_version(self):
        self.prepare_fixture()
        (self.root / ".gitignore").write_text(
            ".tmp/\nbuilds/\nreports/\nchanged/\n", encoding="utf-8"
        )
        self.git("commit", "-a", "--quiet", "-m", "Different version contents")
        self.git("tag", "-a", "v1.0.0", "-m", "Different contents")
        with patch.object(workflow, "publish") as publish:
            with self.assertRaisesRegex(ValueError, "contents differ"):
                workflow.publish_prepared(self.root, "v1.0.0", self.tokens())
            publish.assert_not_called()

    def test_prepare_requires_clean_source_and_preserves_success_after_failed_retry(self):
        prepared = self.prepare_fixture()
        original = (prepared / "repo-templates-v1.0.0.tar.gz").read_bytes()
        with (
            patch.object(workflow, "local_release_checks", side_effect=ValueError("failed checks")),
            self.assertRaisesRegex(ValueError, "failed checks"),
        ):
            workflow.prepare(self.root, self.tokens())
        self.assertEqual(original, (prepared / "repo-templates-v1.0.0.tar.gz").read_bytes())
        (self.root / "VERSION").write_text("1.0.1\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Commit the catalog changes"):
            workflow.prepare(self.root, self.tokens())

    def test_remote_tag_content_is_checked_without_mutating_local_refs(self):
        prepared = self.prepare_fixture()
        self.git("tag", "-a", "v1.0.0", "-m", "Reviewed")
        remote = self.directory / "remote-check"
        remote.mkdir()
        workflow.git(remote, "init", "--quiet")
        with patch.object(workflow, "remote_url", return_value=str(self.root)):
            payload = prepared / "repo-templates-v1.0.0.tar.gz"
            workflow.verify_remote_tag(self.root, "github", "v1.0.0", remote, payload)
            self.git("tag", "-d", "v1.0.0")
            with self.assertRaisesRegex(ValueError, "push it before publication"):
                workflow.verify_remote_tag(self.root, "github", "v1.0.0", remote, payload)

    def test_archive_for_prerelease_and_metadata_is_reproducible(self):
        (self.root / "VERSION").write_bytes(f"{TAG[1:]}\n".encode("ascii"))
        self.git("add", "VERSION")
        self.git("commit", "--quiet", "-m", "Prerelease")
        self.git("tag", "-a", TAG, "-m", TAG)
        ref = workflow.source(self.root, TAG)
        workflow.archive(self.root, TAG, ref)
        archive = workflow.release_archive(self.root, TAG)
        self.assertEqual([archive], list(archive.parent.iterdir()))
        contents = archive.read_bytes()
        self.assertEqual("repo-templates-v1.0.0-rc.1_build.2.tar.gz", archive.name)
        with tarfile.open(archive) as stream:
            self.assertIn("comment", stream.pax_headers)
            member = f"{archive.name.removesuffix('.tar.gz')}/VERSION"
            self.assertEqual(f"{TAG[1:]}\n".encode(), stream.extractfile(member).read())
        (self.root / "VERSION").write_text("3.0.0\n", encoding="ascii")
        self.git("config", "tar.umask", "0077")
        workflow.archive(self.root, TAG, ref)
        self.assertEqual(contents, workflow.release_archive(self.root, TAG).read_bytes())
        archive.write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "release archive .* is required"):
            workflow.release_archive(self.root, TAG)

    def select_portable_archive(self, *, extra=(), inventory_extra=()):
        marker = self.root / workflow.ARCHIVE_FORMAT_FILE
        marker.parent.mkdir(parents=True)
        marker.write_bytes(b"2\n")
        inventory = self.root / LEGACY_INVENTORY_NAME
        paths = (LEGACY_INVENTORY_NAME, "VERSION", workflow.ARCHIVE_FORMAT_FILE, *inventory_extra)
        inventory.write_bytes(("\n".join((LEGACY_INVENTORY_HEADER, *paths)) + "\n").encode("utf-8"))
        for path in extra:
            (self.root / path).write_bytes(b"fixture\n")
        self.git("add", workflow.ARCHIVE_FORMAT_FILE, LEGACY_INVENTORY_NAME, *extra)
        self.git("commit", "--quiet", "-m", "Portable archive")
        self.git("tag", "-f", "v1.0.0")
        return workflow.source(self.root, "v1.0.0")

    def select_tracked_archive(self, *, extra=()):
        marker = self.root / workflow.ARCHIVE_FORMAT_FILE
        marker.parent.mkdir(parents=True)
        marker.write_bytes(b"3\n")
        for path in extra:
            (self.root / path).write_bytes(b"fixture\n")
        self.git("add", workflow.ARCHIVE_FORMAT_FILE, *extra)
        self.git("commit", "--quiet", "-m", "Tracked archive")
        self.git("tag", "-f", "v1.0.0")
        return workflow.source(self.root, "v1.0.0")

    def test_tracked_archive_reproduces_the_selected_version_without_inventory(self):
        tag = "v1.0.0"
        name = "space Ю.txt"
        ref = self.select_tracked_archive(extra=(name,))
        workflow.archive(self.root, tag, ref)
        archive = workflow.release_archive(self.root, tag)
        original = archive.read_bytes()
        with tarfile.open(archive) as package:
            self.assertNotIn("comment", package.pax_headers)
            self.assertTrue(all(member.mtime == 0 for member in package.getmembers()))
            prefix = "repo-templates-v1.0.0/"
            self.assertEqual(b"fixture\n", package.extractfile(prefix + name).read())
            self.assertNotIn(prefix + LEGACY_INVENTORY_NAME, package.getnames())
        (self.root / name).write_bytes(b"local change\n")
        (self.root / ".env").write_bytes(b"fixture-secret\n")
        workflow.archive(self.root, tag, ref)
        self.assertEqual(original, archive.read_bytes())
        workflow.verify_prepared_archive(self.root, tag, ref, archive)

    def test_tracked_release_rejects_secret_files_and_export_omissions(self):
        ref = self.select_tracked_archive(extra=("fixture.UlF",))
        with self.assertRaisesRegex(ValueError, "Local file is tracked"):
            workflow.archive(self.root, "v1.0.0", ref)
        self.git("rm", "fixture.UlF")
        (self.root / ".gitattributes").write_bytes(b"hidden.txt export-ignore\n")
        (self.root / "hidden.txt").write_bytes(b"tracked\n")
        self.git("add", ".gitattributes", "hidden.txt")
        self.git("commit", "--quiet", "-m", "Omit a tracked file")
        self.git("tag", "-f", "v1.0.0")
        with self.assertRaisesRegex(ValueError, "Public release inventory differs"):
            workflow.archive(self.root, "v1.0.0", ref)
        self.assertEqual([], list((self.root / workflow.ASSET_DIRECTORY).iterdir()))

    def test_portable_archive_omits_commit_metadata_and_normalizes_timestamps(self):
        tag = "v1.0.0"
        ref = self.select_portable_archive(extra=("space Ю.txt",), inventory_extra=("space Ю.txt",))
        workflow.archive(self.root, tag, ref)
        archive = workflow.release_archive(self.root, tag)
        first = archive.read_bytes()
        with tarfile.open(archive) as stream:
            self.assertNotIn("comment", stream.pax_headers)
            self.assertTrue(all("comment" not in member.pax_headers for member in stream))
            self.assertTrue(all(member.mtime == 0 for member in stream.getmembers()))
            self.assertEqual(
                b"fixture\n",
                stream.extractfile("repo-templates-v1.0.0/space Ю.txt").read(),
            )
        timestamp = "2001-01-03T00:00:00Z"
        subprocess.run(
            ["git", "commit", "--quiet", "--allow-empty", "-m", "Same archive contents"],
            cwd=self.root,
            env={**os.environ, "GIT_AUTHOR_DATE": timestamp, "GIT_COMMITTER_DATE": timestamp},
            check=True,
        )
        self.git("tag", "-f", tag)
        workflow.archive(self.root, tag, ref)
        self.assertEqual(first, archive.read_bytes())

    def test_portable_archive_rejects_undeclared_contents(self):
        ref = self.select_portable_archive(extra=("extra.txt",))
        with self.assertRaisesRegex(ValueError, "Public release inventory differs"):
            workflow.archive(self.root, "v1.0.0", ref)
        self.assertEqual([], list((self.root / workflow.ASSET_DIRECTORY).iterdir()))

    def test_portable_archive_rejects_declared_license_files(self):
        ref = self.select_portable_archive(extra=("fixture.UlF",), inventory_extra=("fixture.UlF",))
        with self.assertRaisesRegex(ValueError, "Invalid or duplicate snapshot inventory path"):
            workflow.archive(self.root, "v1.0.0", ref)
        self.assertEqual([], list((self.root / workflow.ASSET_DIRECTORY).iterdir()))

    def test_downloaded_archive_must_match_root_and_version(self):
        tag = "v1.0.0"
        output = self.root / workflow.ASSET_DIRECTORY
        output.mkdir()
        archive = output / workflow.artifact_name(tag)
        for root, message in (
            ("incorrect-root", "Unexpected public release archive root"),
            (archive.name.removesuffix(".tar.gz"), "Release archive VERSION"),
        ):
            with self.subTest(root=root):
                with tarfile.open(archive, "w:gz") as package:
                    entry = tarfile.TarInfo(f"{root}/VERSION")
                    entry.size = 6
                    package.addfile(entry, io.BytesIO(b"2.0.0\n"))
                with self.assertRaisesRegex(ValueError, message):
                    workflow.release_archive(self.root, tag)


class ReleaseConfigurationTests(unittest.TestCase):
    def test_platform_remote_urls(self):
        for host, url in (
            ("github", "git@github.com:org/repo.git"),
            ("gitverse", "https://gitverse.ru/org/repo.git"),
            ("gitflic", "https://gitflic.ru/project/org/repo.git"),
        ):
            self.assertEqual("org/repo", release_config.repository_name(url, host))
        for url in (
            "https://token@github.com/org/repo.git",
            "https://github.com.invalid/org/repo.git",
            "https://github.com/../repo.git",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                release_config.repository_name(url, "github")

    def test_publication_credentials_file_and_environment(self):
        Path(".tmp").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=".tmp") as directory:
            root = Path(directory).resolve()
            file = root / "keys with spaces.env"
            file.write_text(
                'GITHUB_API_TOKEN="fixture-gh"\nGITVERSE_API_TOKEN=fixture-gv\n',
                encoding="utf-8-sig",
            )
            env = {"PUBLISH_ENV_FILE": str(file), "GITFLIC_API_TOKEN": "fixture-gf"}
            values = release_config.credentials(root, env)
            self.assertEqual("fixture-gh", values["GITHUB_API_TOKEN"])
            self.assertEqual("fixture-gf", values["GITFLIC_API_TOKEN"])
            self.assertEqual({}, release_config.without_publication_credentials({**env, **values}))
            with self.assertRaisesRegex(ValueError, "GITFLIC_API_TOKEN"):
                release_config.credentials(root, {"PUBLISH_ENV_FILE": str(file)})

    def test_publication_reads_only_its_keys_from_shared_root_dotenv(self):
        Path(".tmp").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=".tmp") as directory:
            root = Path(directory).resolve()
            file = root / ".env"
            file.write_text(
                "UNITY_SERVICE_ACCOUNT_ID=fixture-id\nUNITY_SERVICE_ACCOUNT_SECRET=fixture-secret\n"
                "GITHUB_API_TOKEN=fixture-gh\nGITVERSE_API_TOKEN='fixture-gv'\nGITFLIC_API_TOKEN=fixture-gf\n",
                encoding="utf-8-sig",
            )
            values = release_config.credentials(root, {"GITHUB_API_TOKEN": "environment-gh"})
            self.assertEqual(
                {
                    "GITHUB_API_TOKEN": "environment-gh",
                    "GITVERSE_API_TOKEN": "fixture-gv",
                    "GITFLIC_API_TOKEN": "fixture-gf",
                },
                values,
            )


class PublicationTests(unittest.TestCase):
    def setUp(self):
        Path(".tmp").mkdir(exist_ok=True)
        root = Path(
            self.enterContext(tempfile.TemporaryDirectory(prefix="publish-test-", dir=".tmp"))
        )
        self.archive = root / workflow.artifact_name(TAG)
        self.archive.write_bytes(b"fixture archive")
        self.github_draft = {
            "id": 1,
            "tag_name": TAG,
            "html_url": "https://github.com/org/repo/releases/tag/untagged-abc",
            "upload_url": "https://uploads.github.com/repos/org/repo/releases/1/assets{?name,label}",
            "draft": True,
            "assets": [],
        }
        self.github_assets = [{"id": 3, "name": self.archive.name}]
        self.gitverse_draft = {"id": 2, "tag_name": TAG, "draft": True, "assets": []}
        self.gitverse_assets = [
            {
                "id": 4,
                "name": self.archive.name,
                "url": "https://api.gitverse.ru/public/api/attachments/4",
            }
        ]
        self.gitflic_release = {"id": "release-1", "tagName": TAG, "attachmentFiles": None}
        self.gitflic_assets = [{"uuid": "file-1", "name": self.archive.name}]
        self.gitflic_collection = "/project/org/repo/release"
        self.gitflic_page_url = f"{self.gitflic_collection}?page=0&size=30"
        self.api = self.enterContext(patch.object(publisher, "Api")).return_value
        self.api.request.return_value = self.archive.read_bytes()
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "GITHUB_REPOSITORY": "org/repo",
                    "GITHUB_API_TOKEN": "fixture",
                    "GITVERSE_REPOSITORY": "org/repo",
                    "GITVERSE_API_TOKEN": "fixture",
                    "GITFLIC_REPOSITORY": "org/repo",
                    "GITFLIC_API_TOKEN": "fixture",
                },
            )
        )

    def gitflic_page(self, records, *, number=0, total_pages=1):
        return {
            "_embedded": {"releaseTagModelList": records},
            "page": {
                "number": number,
                "totalPages": total_pages,
                "totalElements": len(records),
            },
        }

    def test_github_creates_a_draft_and_reads_back_the_single_archive(self):
        final = {**self.github_draft, "assets": self.github_assets}
        self.api.json.side_effect = [[], self.github_draft, final, {**final, "draft": False}]
        publisher.publish("github", TAG, self.archive)
        self.assertEqual(
            [
                call("GET", RELEASE_PAGE),
                call(
                    "POST",
                    RELEASES,
                    {
                        "tag_name": TAG,
                        "name": TAG,
                        "draft": True,
                        "prerelease": True,
                        "generate_release_notes": True,
                    },
                ),
                call("GET", f"{RELEASES}/1"),
                call("PATCH", f"{RELEASES}/1", {"draft": False}),
            ],
            self.api.json.call_args_list,
        )
        self.assertEqual(
            [
                call(
                    "POST",
                    f"{RELEASES}/1/assets?name={self.archive.name}",
                    base="https://uploads.github.com",
                    data=self.archive.read_bytes(),
                    content_type="application/octet-stream",
                ),
                call("GET", f"{RELEASES}/assets/3", accept="application/octet-stream"),
            ],
            self.api.request.call_args_list,
        )

    def test_github_resumes_a_draft_that_already_has_an_archive(self):
        draft = {**self.github_draft, "assets": self.github_assets}
        published = {**draft, "draft": False}
        self.api.json.side_effect = [[draft], draft, published, [published]]
        for _ in range(2):
            publisher.publish("github", TAG, self.archive)
        self.assertEqual(
            [call("GET", f"{RELEASES}/assets/3", accept="application/octet-stream")] * 3,
            self.api.request.call_args_list,
        )
        self.assertEqual(
            [
                call("GET", RELEASE_PAGE),
                call("GET", f"{RELEASES}/1"),
                call("PATCH", f"{RELEASES}/1", {"draft": False}),
                call("GET", RELEASE_PAGE),
            ],
            self.api.json.call_args_list,
        )

    def test_github_rejects_upload_url_for_another_host_or_release(self):
        for upload_url in (
            "https://example.invalid/repos/org/repo/releases/1/assets{?name,label}",
            "https://uploads.github.com/repos/org/repo/releases/2/assets{?name,label}",
        ):
            with self.subTest(upload_url=upload_url):
                self.api.json.return_value = [{**self.github_draft, "upload_url": upload_url}]
                with self.assertRaisesRegex(ValueError, "Unexpected GitHub asset upload URL"):
                    publisher.publish("github", TAG, self.archive)
        self.api.request.assert_not_called()

    def test_github_upload_conflict_is_reconciled_before_publication(self):
        final = {**self.github_draft, "assets": self.github_assets}
        self.api.json.side_effect = [[self.github_draft], final, final, {**final, "draft": False}]
        self.api.request.side_effect = [
            publisher.ApiError("POST", RELEASES, 422),
            self.archive.read_bytes(),
            self.archive.read_bytes(),
        ]
        publisher.publish("github", TAG, self.archive)
        self.assertEqual(
            ["POST", "GET", "GET"], [entry.args[0] for entry in self.api.request.call_args_list]
        )
        self.assertEqual(call("PATCH", f"{RELEASES}/1", {"draft": False}), self.api.json.call_args)

    def test_incomplete_upload_and_publish_responses_reconcile_without_reposting(self):
        final = {**self.github_draft, "assets": self.github_assets}
        published = {**final, "draft": False}
        self.api.json.side_effect = [
            [self.github_draft],
            final,
            final,
            IncompleteRead(b"partial fixture response"),
            published,
        ]
        self.api.request.side_effect = [
            IncompleteRead(b"partial fixture response"),
            self.archive.read_bytes(),
            self.archive.read_bytes(),
        ]
        publisher.publish("github", TAG, self.archive)
        self.assertEqual(
            ["POST", "GET", "GET"], [entry.args[0] for entry in self.api.request.call_args_list]
        )
        self.assertEqual(1, sum(entry.args[0] == "PATCH" for entry in self.api.json.call_args_list))

    def test_github_replaces_only_a_starter_in_a_draft(self):
        starter = {"id": 9, "name": self.archive.name, "state": "starter", "size": 0}
        draft = {**self.github_draft, "assets": [starter]}
        final = {**draft, "assets": self.github_assets}
        self.api.json.side_effect = [[draft], final, {**final, "draft": False}]
        publisher.publish("github", TAG, self.archive)
        self.assertEqual(call("DELETE", f"{RELEASES}/assets/9"), self.api.request.call_args_list[0])
        self.assertEqual(
            ["DELETE", "POST", "GET"], [entry.args[0] for entry in self.api.request.call_args_list]
        )

    def test_gitverse_completes_an_existing_draft_without_a_second_archive(self):
        draft = {**self.gitverse_draft, "assets": self.gitverse_assets + [{"name": "other.txt"}]}
        published = {**draft, "draft": False}
        self.api.json.side_effect = [draft, draft, published, published]
        for _ in range(2):
            publisher.publish("gitverse", TAG, self.archive)
        self.api.upload.assert_not_called()
        self.assertEqual(1, sum(call.args[0] == "PATCH" for call in self.api.json.call_args_list))
        self.assertEqual(
            [call("GET", "/public/api/attachments/4", accept=None)] * 3,
            self.api.request.call_args_list,
        )

    def test_gitverse_creates_a_release_for_the_named_version(self):
        missing = publisher.ApiError(
            "GET", GITVERSE_RELEASE_BY_TAG, 404, "RELEASE_OR_TAG_NOT_FOUND"
        )
        final = {**self.gitverse_draft, "assets": self.gitverse_assets}
        create = call(
            "POST",
            RELEASES,
            {
                "tag_name": TAG,
                "name": TAG,
                "draft": True,
                "prerelease": True,
                "body": f"Catalog release {TAG}.",
            },
        )
        self.api.json.side_effect = [missing, self.gitverse_draft, final, {**final, "draft": False}]
        publisher.publish("gitverse", TAG, self.archive)
        self.assertEqual(
            [
                call("GET", GITVERSE_RELEASE_BY_TAG),
                create,
                call("GET", f"{RELEASES}/2"),
                call("PATCH", f"{RELEASES}/2", {"draft": False}),
            ],
            self.api.json.call_args_list,
        )
        self.api.upload.assert_called_once_with(
            f"{RELEASES}/2/assets?name={self.archive.name}",
            "attachment",
            self.archive,
            name=self.archive.name,
        )

    def test_gitverse_create_conflict_is_recovered_by_exact_tag(self):
        missing = publisher.ApiError(
            "GET", GITVERSE_RELEASE_BY_TAG, 404, "RELEASE_OR_TAG_NOT_FOUND"
        )
        conflict = publisher.ApiError("POST", RELEASES, 409, "CONFLICT")
        published = {**self.gitverse_draft, "draft": False, "assets": self.gitverse_assets}
        self.api.json.side_effect = [missing, conflict, published]
        publisher.publish("gitverse", TAG, self.archive)
        self.assertEqual(
            [
                ("GET", GITVERSE_RELEASE_BY_TAG),
                ("POST", RELEASES),
                ("GET", GITVERSE_RELEASE_BY_TAG),
            ],
            [operation.args[:2] for operation in self.api.json.call_args_list],
        )
        self.api.upload.assert_not_called()
        self.api.json.side_effect = [missing, conflict, {**published, "tag_name": "v2.0.0"}]
        with self.assertRaisesRegex(ValueError, "Unexpected GitVerse release"):
            publisher.publish("gitverse", TAG, self.archive)

    def test_gitverse_repo_not_found_stops_lookup_and_reports_create_errors(self):
        not_found = publisher.ApiError("GET", GITVERSE_RELEASE_BY_TAG, 404, "REPO_NOT_FOUND")
        self.api.json.side_effect = not_found
        with self.assertRaisesRegex(ValueError, "GET .*HTTP 404, REPO_NOT_FOUND"):
            publisher.publish("gitverse", TAG, self.archive)
        self.api.json.assert_called_once_with("GET", GITVERSE_RELEASE_BY_TAG)

        self.api.json.side_effect = [
            publisher.ApiError("GET", GITVERSE_RELEASE_BY_TAG, 404, "RELEASE_OR_TAG_NOT_FOUND"),
            publisher.ApiError("POST", RELEASES, 404, "REPO_NOT_FOUND"),
        ]
        with self.assertRaisesRegex(ValueError, "POST .*HTTP 404, REPO_NOT_FOUND"):
            publisher.publish("gitverse", TAG, self.archive)
        self.api.upload.assert_not_called()

    def test_removed_hosts_are_rejected_before_contacting_a_release_host(self):
        for operation, args in (
            (publisher.preflight, ("gitlab", TAG)),
            (publisher.publish, ("gitlab", TAG, self.archive)),
            (publisher.verify_published, ("gitlab", TAG, self.archive)),
        ):
            with self.assertRaisesRegex(ValueError, "Unsupported release host"):
                operation(*args)
        publisher.Api.assert_not_called()

    def test_conflicting_archives_fail_before_upload(self):
        self.api.json.return_value = [{**self.github_draft, "assets": self.github_assets}]
        self.api.request.return_value = b"another archive"
        with self.assertRaisesRegex(ValueError, "Conflicting release asset"):
            publisher.publish("github", TAG, self.archive)
        self.api.request.assert_called_once_with(
            "GET", f"{RELEASES}/assets/3", accept="application/octet-stream"
        )
        self.api.json.assert_called_once_with("GET", RELEASE_PAGE)

    def test_existing_published_release_needs_its_archive(self):
        self.api.json.return_value = {**self.gitverse_draft, "draft": False}
        with self.assertRaisesRegex(ValueError, "Missing release archive"):
            publisher.publish("gitverse", TAG, self.archive)
        self.api.request.assert_not_called()
        self.api.upload.assert_not_called()

    def test_gitflic_creates_release_and_uploads_only_the_prepared_archive(self):
        final = {**self.gitflic_release, "attachmentFiles": self.gitflic_assets}
        self.api.json.side_effect = [
            {"page": {"number": 0, "totalPages": 0, "totalElements": 0}},
            self.gitflic_release,
            final,
            self.gitflic_page([final]),
        ]

        publisher.publish("gitflic", TAG, self.archive)
        publisher.verify_published("gitflic", TAG, self.archive)

        path = f"{self.gitflic_collection}/release-1"
        self.assertEqual(
            [
                call("GET", self.gitflic_page_url),
                call(
                    "POST",
                    self.gitflic_collection,
                    {
                        "title": TAG,
                        "description": f"Catalog release {TAG}.",
                        "tagName": TAG,
                        "preRelease": True,
                        "attachProjectArchive": False,
                    },
                ),
                call("GET", path),
                call("GET", self.gitflic_page_url),
            ],
            self.api.json.call_args_list,
        )
        self.api.upload.assert_called_once_with(
            f"{path}/file", "files", self.archive, name=self.archive.name
        )
        self.assertEqual(
            [call("GET", f"{path}/file/file-1", accept="application/octet-stream")] * 2,
            self.api.request.call_args_list,
        )

    def test_gitflic_finds_existing_release_on_later_pages_and_resumes_upload(self):
        final = {**self.gitflic_release, "attachmentFiles": self.gitflic_assets}
        first_page = self.gitflic_page([{"tagName": "v9.0.0"}], total_pages=2)
        second_page = self.gitflic_page([self.gitflic_release], number=1, total_pages=2)
        self.api.json.side_effect = [
            first_page,
            second_page,
            final,
            first_page,
            self.gitflic_page([final], number=1, total_pages=2),
        ]
        publisher.publish("gitflic", TAG, self.archive)
        publisher.publish("gitflic", TAG, self.archive)
        self.api.upload.assert_called_once()
        self.assertTrue(
            all(operation.args[0] == "GET" for operation in self.api.json.call_args_list)
        )
        self.assertEqual(2, self.api.request.call_count)

    def test_gitflic_recovers_from_ambiguous_create_and_upload(self):
        final = {**self.gitflic_release, "attachmentFiles": self.gitflic_assets}
        self.api.json.side_effect = [
            self.gitflic_page([]),
            publisher.ApiError("POST", self.gitflic_collection, 409),
            self.gitflic_page([self.gitflic_release]),
            final,
        ]
        self.api.upload.side_effect = IncompleteRead(b"partial fixture response")
        publisher.publish("gitflic", TAG, self.archive)
        self.assertEqual(1, sum(entry.args[0] == "POST" for entry in self.api.json.call_args_list))
        self.api.upload.assert_called_once()
        self.api.request.assert_called_once()

    def test_gitflic_existing_different_or_duplicate_archive_is_a_conflict(self):
        for assets in (self.gitflic_assets, self.gitflic_assets * 2):
            with (
                self.subTest(assets=assets),
                self.assertRaisesRegex(ValueError, "Conflicting release asset"),
            ):
                self.api.json.return_value = self.gitflic_page(
                    [{**self.gitflic_release, "attachmentFiles": assets}]
                )
                self.api.request.return_value = b"different bytes"
                publisher.publish("gitflic", TAG, self.archive)
        self.api.upload.assert_not_called()

    def test_gitflic_duplicate_exact_tag_is_a_conflict(self):
        self.api.json.side_effect = [
            self.gitflic_page([self.gitflic_release], total_pages=2),
            self.gitflic_page([self.gitflic_release], number=1, total_pages=2),
        ]
        with self.assertRaisesRegex(ValueError, "Multiple releases use"):
            publisher.publish("gitflic", TAG, self.archive)
        self.api.upload.assert_not_called()


class ReleaseHttpTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "GITHUB_REPOSITORY": "org/repo",
                    "GITHUB_API_TOKEN": "fixture-token",
                    "GITVERSE_REPOSITORY": "org/repo",
                    "GITVERSE_API_TOKEN": "fixture-token",
                    "GITFLIC_REPOSITORY": "org/repo",
                    "GITFLIC_API_TOKEN": "fixture-token",
                },
                clear=True,
            )
        )
        self.opener = self.enterContext(patch.object(publisher, "build_opener")).return_value

    def test_get_retry_does_not_repeat_a_non_idempotent_request(self):
        address = "https://api.github.com/health"

        def unavailable():
            return HTTPError(address, 502, "Unavailable", {}, io.BytesIO())

        api = publisher.Api("https://api.github.com", "fixture", accept="application/json")
        self.opener.open.side_effect = [unavailable(), io.BytesIO(b"ok"), unavailable()]
        with patch.object(publisher, "sleep") as delay:
            self.assertEqual(b"ok", api.request("GET", "/health"))
            with self.assertRaises(publisher.ApiError):
                api.request("POST", "/health")
        delay.assert_called_once_with(1)
        self.assertEqual(3, self.opener.open.call_count)

    def test_get_retries_truncated_body(self):
        response = self.opener.open.return_value.__enter__.return_value
        response.read.side_effect = [IncompleteRead(b"partial fixture response"), b"ok"]
        api = publisher.Api("https://api.github.com", None, accept="application/octet-stream")
        with patch.object(publisher, "sleep") as delay:
            self.assertEqual(b"ok", api.request("GET", "/archive"))
        delay.assert_called_once_with(1)
        self.assertEqual(2, self.opener.open.call_count)

    def test_asset_download_uses_the_host_media_type_and_compares_bytes(self):
        payload = b"\x1f\x8b\x00\xff"
        Path(".tmp").mkdir(exist_ok=True)
        root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=".tmp")))
        file = root / workflow.artifact_name(TAG)
        file.write_bytes(payload)
        gitverse_path = f"{RELEASES}/download/{TAG}/{file.name}"
        release = {
            "tag_name": TAG,
            "id": 2,
            "draft": False,
            "assets": [
                {"name": file.name, "id": 3, "url": f"https://api.gitverse.ru{gitverse_path}"}
            ],
        }
        gitflic_release = {
            "id": "release-1",
            "tagName": TAG,
            "attachmentFiles": [{"uuid": "file-1", "name": file.name}],
        }
        gitflic_page = {
            "_embedded": {"releaseTagModelList": [gitflic_release]},
            "page": {"number": 0, "totalPages": 1, "totalElements": 1},
        }
        for host, metadata, url, accept in (
            (
                "github",
                [release],
                f"https://api.github.com{RELEASES}/assets/3",
                "application/octet-stream",
            ),
            (
                "gitverse",
                release,
                f"https://api.gitverse.ru{gitverse_path}",
                "application/vnd.gitverse.object+json;version=1",
            ),
            (
                "gitflic",
                gitflic_page,
                "https://api.gitflic.ru/project/org/repo/release/release-1/file/file-1",
                "application/octet-stream",
            ),
        ):
            with self.subTest(host=host):
                self.opener.open.reset_mock()
                self.opener.open.side_effect = [
                    io.BytesIO(json.dumps(metadata).encode()),
                    io.BytesIO(payload),
                ]
                publisher.verify_published(host, TAG, file)
                requests = [operation.args[0] for operation in self.opener.open.call_args_list]
                self.assertEqual(["GET", "GET"], [request.get_method() for request in requests])
                download = requests[-1]
                self.assertEqual(url, download.full_url)
                self.assertEqual(accept, download.get_header("Accept"))
                scheme = "token" if host == "gitflic" else "Bearer"
                self.assertEqual(f"{scheme} fixture-token", download.get_header("Authorization"))

                self.opener.open.side_effect = [
                    io.BytesIO(json.dumps(metadata).encode()),
                    io.BytesIO(b"different asset"),
                ]
                with self.assertRaisesRegex(ValueError, "Conflicting release asset"):
                    publisher.verify_published(host, TAG, file)

    def test_gitverse_preflight_reads_repository_and_release_by_tag(self):
        release = {"tag_name": TAG, "id": 2}
        self.opener.open.side_effect = [
            io.BytesIO(b'{"full_name":"org/repo"}'),
            io.BytesIO(json.dumps(release).encode()),
        ]
        with redirect_stdout(io.StringIO()) as stdout:
            publisher.preflight("gitverse", TAG)
        self.assertIn(f"GitVerse release for {TAG} is accessible", stdout.getvalue())
        requests = [operation.args[0] for operation in self.opener.open.call_args_list]
        self.assertEqual(
            [f"https://api.gitverse.ru{path}" for path in (REPOSITORY, GITVERSE_RELEASE_BY_TAG)],
            [request.full_url for request in requests],
        )
        self.assertTrue(all(request.get_method() == "GET" for request in requests))
        self.assertTrue(
            all(
                request.get_header("Authorization") == "Bearer fixture-token"
                for request in requests
            )
        )

    def test_gitverse_preflight_reports_missing_release_for_verified_tag(self):
        url = f"https://api.gitverse.ru{GITVERSE_RELEASE_BY_TAG}"
        error = HTTPError(
            url,
            404,
            "Not Found",
            {},
            io.BytesIO(b'{"error":{"code":"RELEASE_OR_TAG_NOT_FOUND"}}'),
        )
        self.opener.open.side_effect = [io.BytesIO(b'{"full_name":"org/repo"}'), error]
        with redirect_stdout(io.StringIO()) as stdout:
            publisher.preflight("gitverse", TAG)
        self.assertIn(f"GitVerse has no release for the verified tag {TAG}", stdout.getvalue())
        self.assertEqual(
            ["GET", "GET"],
            [operation.args[0].get_method() for operation in self.opener.open.call_args_list],
        )

    def test_gitverse_preflight_fails_at_the_denied_endpoint(self):
        for code, route, error_code in (
            (401, REPOSITORY, "UNAUTHORIZED"),
            (403, REPOSITORY, "FORBIDDEN"),
            (404, REPOSITORY, "REPO_NOT_FOUND"),
            (404, GITVERSE_RELEASE_BY_TAG, "REPO_NOT_FOUND"),
            (404, GITVERSE_RELEASE_BY_TAG, "NOT_FOUND"),
        ):
            with self.subTest(code=code, route=route):
                self.opener.open.reset_mock()
                url = f"https://api.gitverse.ru{route}"
                body = {"error": {"code": error_code, "message": "raw fixture response"}}
                error = HTTPError(url, code, "Denied", {}, io.BytesIO(json.dumps(body).encode()))
                responses = [] if route == REPOSITORY else [io.BytesIO(b'{"full_name":"org/repo"}')]
                self.opener.open.side_effect = [*responses, error]

                with (
                    redirect_stdout(io.StringIO()) as stdout,
                    self.assertRaises(publisher.ApiError) as fail,
                ):
                    publisher.preflight("gitverse", TAG)
                self.assertIn(f"HTTP {code}, {error_code}", str(fail.exception))
                self.assertNotIn("raw fixture response", str(fail.exception))
                self.assertNotIn("fixture-token", str(fail.exception))
                self.assertEqual(bool(responses), "repository is accessible" in stdout.getvalue())
                requests = [operation.args[0] for operation in self.opener.open.call_args_list]
                self.assertEqual(len(responses) + 1, len(requests))
                self.assertEqual(url, requests[-1].full_url)
                self.assertTrue(all(request.get_method() == "GET" for request in requests))

    def test_github_and_gitflic_preflight_only_read_repository_and_release_list(self):
        for host, base, paths, response, scheme in (
            (
                "github",
                "https://api.github.com",
                [REPOSITORY, RELEASE_PAGE],
                [],
                "Bearer",
            ),
            (
                "gitflic",
                "https://api.gitflic.ru",
                ["/project/org/repo", "/project/org/repo/release?page=0&size=30"],
                {"page": {"number": 0, "totalPages": 0, "totalElements": 0}},
                "token",
            ),
        ):
            with self.subTest(host=host):
                self.opener.open.reset_mock()
                self.opener.open.side_effect = [
                    io.BytesIO(b"{}"),
                    io.BytesIO(json.dumps(response).encode()),
                ]
                publisher.preflight(host, TAG)
                requests = [operation.args[0] for operation in self.opener.open.call_args_list]
                self.assertEqual(
                    [f"{base}{path}" for path in paths], [r.full_url for r in requests]
                )
                for request in requests:
                    self.assertEqual("GET", request.get_method())
                    self.assertEqual(f"{scheme} fixture-token", request.get_header("Authorization"))

    def test_gitflic_upload_sends_the_documented_multipart_field(self):
        Path(".tmp").mkdir(exist_ok=True)
        root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=".tmp")))
        file = root / workflow.artifact_name(TAG)
        file.write_bytes(b"fixture archive")
        api, repository = publisher.release_api("gitflic")
        self.opener.open.return_value = io.BytesIO(b"{}")
        api.upload(f"{repository}/release/release-1/file", "files", file)
        request = self.opener.open.call_args.args[0]
        self.assertEqual("POST", request.get_method())
        self.assertEqual("token fixture-token", request.get_header("Authorization"))
        boundary = request.get_header("Content-type").split("boundary=", 1)[1]
        self.assertIn(f'name="files"; filename="{file.name}"'.encode(), request.data)
        self.assertTrue(request.data.endswith(f"\r\n--{boundary}--\r\n".encode()))
        self.assertIn(file.read_bytes(), request.data)

    def test_invalid_token_does_not_reach_transport_or_appear_in_error(self):
        with (
            patch.dict(os.environ, {"GITFLIC_API_TOKEN": "fixture\nsecret"}),
            self.assertRaisesRegex(ValueError, "credential contains invalid characters") as failure,
        ):
            publisher.preflight("gitflic", TAG)
        self.opener.open.assert_not_called()
        self.assertNotIn("fixture", str(failure.exception))


if __name__ == "__main__":
    unittest.main()
