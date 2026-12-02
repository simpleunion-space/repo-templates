"""Verify deterministic releases and publication retries with local Git and API fixtures."""

import io
import json
import os
import subprocess
import tarfile
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from http.client import IncompleteRead
from pathlib import Path
from unittest.mock import call, patch
from urllib.error import HTTPError

from tools.build_catalog import INVENTORY_HEADER, INVENTORY_NAME
from tools.scripts import release_publish as publisher
from tools.scripts import release_workflow as workflow
from tools.scripts.ci_checks import reported_stage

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
        with self.assertRaises(subprocess.CalledProcessError):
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

    def test_gitverse_stages_use_the_tagged_source_checkout(self):
        checkout = self.directory / "source"
        workflow.git(self.directory, "clone", "--quiet", "--no-hardlinks", "origin", checkout.name)
        workflow.git(checkout, "checkout", "--quiet", "--detach", "refs/tags/v1.0.0")
        with (
            patch.dict(os.environ, {"RELEASE_TAG": "v1.0.0"}),
            patch.object(workflow, "check_gitverse_access") as check_access,
            patch.object(workflow, "compare_published_archives") as compare,
            patch.object(workflow, "check_catalog") as build,
            patch.object(workflow.sys, "argv", ["release_workflow"]),
        ):
            workflow.sys.argv[1:] = ["gitverse-preflight", "--source-root", str(checkout)]
            workflow.main()
            check_access.assert_called_once_with("v1.0.0")
            workflow.sys.argv[1] = "gitverse-compare"
            workflow.main()
            compare.assert_called_once_with("v1.0.0", "repo-templates-v1.0.0.tar.gz")
            build.assert_not_called()
            self.assertFalse((checkout / workflow.ASSET_DIRECTORY).exists())
            workflow.sys.argv[1] = "checks"
            workflow.main()
            build.assert_called_once_with(checkout)
            workflow.sys.argv[1] = "archive"
            workflow.main()
            self.assertTrue(workflow.release_archive(checkout, "v1.0.0").is_file())

    def test_publish_requires_a_named_tag_on_origin(self):
        checkout = self.directory / "publish-source"
        workflow.git(self.directory, "clone", "--quiet", "--no-hardlinks", "origin", checkout.name)
        workflow.require_remote_tag(checkout, "refs/tags/v1.0.0")
        self.git("tag", "-d", "v1.0.0")
        with (
            patch.dict(os.environ, {"RELEASE_TAG": "v1.0.0"}),
            patch.object(workflow, "publish") as publish,
            patch.object(
                workflow.sys,
                "argv",
                ["release_workflow", "publish", "--host", "github", "--source-root", str(checkout)],
            ),
            self.assertRaisesRegex(SystemExit, "Release tag v1.0.0 is absent from origin"),
        ):
            workflow.main()
        publish.assert_not_called()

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
        inventory = self.root / INVENTORY_NAME
        paths = (INVENTORY_NAME, "VERSION", workflow.ARCHIVE_FORMAT_FILE, *inventory_extra)
        inventory.write_bytes(("\n".join((INVENTORY_HEADER, *paths)) + "\n").encode("utf-8"))
        for path in extra:
            (self.root / path).write_bytes(b"fixture\n")
        self.git("add", workflow.ARCHIVE_FORMAT_FILE, INVENTORY_NAME, *extra)
        self.git("commit", "--quiet", "-m", "Portable archive")
        self.git("tag", "-f", "v1.0.0")
        return workflow.source(self.root, "v1.0.0")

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

    def test_publish_rejects_invalid_archive_before_using_the_api(self):
        tag = "v1.0.0"
        ref = workflow.source(self.root, tag)
        workflow.archive(self.root, tag, ref)
        archive = workflow.release_archive(self.root, tag)
        valid = archive.read_bytes()
        with (
            patch.dict(os.environ, {"RELEASE_TAG": tag}),
            patch.object(workflow, "publish") as publish,
            patch.object(
                workflow.sys,
                "argv",
                [
                    "release_workflow",
                    "publish",
                    "--host",
                    "github",
                    "--source-root",
                    str(self.root),
                ],
            ),
        ):
            for content in (b"incorrect artifact", valid[:-4]):
                with self.subTest(content=content[:4]), self.assertRaises(SystemExit):
                    archive.write_bytes(content)
                    workflow.main()
            publish.assert_not_called()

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
        self.api = self.enterContext(patch.object(publisher, "Api")).return_value
        self.api.request.return_value = self.archive.read_bytes()
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "GITHUB_REPOSITORY": "org/repo",
                    "GH_TOKEN": "fixture",
                    "GITVERSE_REPOSITORY": "org/repo",
                    "GITVERSE_API_TOKEN": "fixture",
                },
            )
        )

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
        for host in ("gitlab", "gitflic"):
            with (
                patch.object(workflow.sys, "argv", ["release_workflow", "publish", "--host", host]),
                patch.object(workflow, "source") as source,
                redirect_stderr(io.StringIO()) as stderr,
                self.assertRaises(SystemExit) as failure,
            ):
                workflow.main()
            self.assertEqual(2, failure.exception.code)
            self.assertIn(f"invalid choice: '{host}'", stderr.getvalue())
            source.assert_not_called()
            with self.assertRaisesRegex(ValueError, "Unsupported release host"):
                publisher.publish(host, TAG, self.archive)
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


class ReleaseHttpTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "GITHUB_REPOSITORY": "org/repo",
                    "GH_TOKEN": "fixture-token",
                    "GITVERSE_REPOSITORY": "org/repo",
                    "GITVERSE_API_TOKEN": "fixture-token",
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

    def test_peer_comparison_checks_bytes_when_available(self):
        filename = workflow.artifact_name(TAG)
        address = (
            f"https://github.com/org/repo/releases/download/{TAG.replace('+', '%2B')}/{filename}"
        )
        payload = b"fixture peer archive"
        self.opener.open.side_effect = [
            HTTPError(address, 404, "Unavailable", {}, io.BytesIO()),
            io.BytesIO(payload),
            io.BytesIO(b"different asset"),
        ]
        self.assertFalse(publisher.compare_github_archive("org/repo", TAG, filename, payload))
        self.assertTrue(publisher.compare_github_archive("org/repo", TAG, filename, payload))
        with self.assertRaisesRegex(ValueError, "archives differ"):
            publisher.compare_github_archive("org/repo", TAG, filename, payload)
        for operation in self.opener.open.call_args_list:
            request = operation.args[0]
            self.assertEqual(address, request.full_url)
            self.assertIsNone(request.get_header("Authorization"))

    def test_compare_published_archives_when_either_host_publishes_first(self):
        filename = workflow.artifact_name(TAG)
        payload = b"fixture peer archive"
        metadata = {
            "tag_name": TAG,
            "id": 2,
            "draft": False,
            "assets": [{"id": 4, "name": filename}],
        }
        address = (
            f"https://github.com/org/repo/releases/download/{TAG.replace('+', '%2B')}/{filename}"
        )
        for waiting in (None, "gitverse", "github"):
            with self.subTest(waiting_for=waiting):
                self.opener.open.reset_mock()
                draft = io.BytesIO(json.dumps({**metadata, "draft": True}).encode())
                missing = HTTPError(address, 404, "Unavailable", {}, io.BytesIO())
                self.opener.open.side_effect = [
                    *([draft] if waiting == "gitverse" else []),
                    io.BytesIO(json.dumps(metadata).encode()),
                    io.BytesIO(payload),
                    *([missing] if waiting == "github" else []),
                    io.BytesIO(payload),
                ]
                with patch.object(publisher, "sleep") as delay:
                    publisher.compare_published_archives(TAG, filename)
                retries = 0 if waiting is None else 1
                self.assertEqual(retries, delay.call_count)
                self.assertEqual(3 + retries, self.opener.open.call_count)
                self.assertTrue(
                    all(
                        call.args[0].get_method() == "GET"
                        for call in self.opener.open.call_args_list
                    )
                )

    def test_compare_published_archives_reports_missing_peer_after_bounded_wait(self):
        filename = workflow.artifact_name(TAG)
        metadata = {
            "tag_name": TAG,
            "id": 2,
            "draft": False,
            "assets": [{"id": 4, "name": filename}],
        }
        self.opener.open.side_effect = [
            io.BytesIO(json.dumps(metadata).encode()),
            io.BytesIO(b"fixture archive"),
            HTTPError("https://github.com", 404, "Unavailable", {}, io.BytesIO()),
            HTTPError("https://github.com", 404, "Unavailable", {}, io.BytesIO()),
        ]
        with (
            patch.object(publisher, "PEER_COMPARE_ATTEMPTS", 2),
            patch.object(publisher, "sleep") as delay,
            self.assertRaisesRegex(ValueError, "Run the GitVerse compare mode"),
        ):
            publisher.compare_published_archives(TAG, filename)
        delay.assert_called_once_with(publisher.PEER_COMPARE_DELAY)
        self.assertEqual(4, self.opener.open.call_count)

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
        ):
            with self.subTest(host=host):
                self.opener.open.reset_mock()
                self.opener.open.side_effect = [
                    io.BytesIO(json.dumps(metadata).encode()),
                    io.BytesIO(payload),
                ]
                publisher.publish(host, TAG, file)
                requests = [operation.args[0] for operation in self.opener.open.call_args_list]
                self.assertEqual(["GET", "GET"], [request.get_method() for request in requests])
                download = requests[-1]
                self.assertEqual(url, download.full_url)
                self.assertEqual(accept, download.get_header("Accept"))

    def test_gitverse_preflight_reads_repository_and_release_by_tag(self):
        release = {"tag_name": TAG, "id": 2}
        self.opener.open.side_effect = [
            io.BytesIO(b'{"full_name":"org/repo"}'),
            io.BytesIO(json.dumps(release).encode()),
        ]
        with redirect_stdout(io.StringIO()) as stdout:
            publisher.check_gitverse_access(TAG)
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
            publisher.check_gitverse_access(TAG)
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
                    publisher.check_gitverse_access(TAG)
                self.assertIn(f"HTTP {code}, {error_code}", str(fail.exception))
                self.assertNotIn("raw fixture response", str(fail.exception))
                self.assertNotIn("fixture-token", str(fail.exception))
                self.assertEqual(bool(responses), "repository is accessible" in stdout.getvalue())
                requests = [operation.args[0] for operation in self.opener.open.call_args_list]
                self.assertEqual(len(responses) + 1, len(requests))
                self.assertEqual(url, requests[-1].full_url)
                self.assertTrue(all(request.get_method() == "GET" for request in requests))


if __name__ == "__main__":
    unittest.main()
