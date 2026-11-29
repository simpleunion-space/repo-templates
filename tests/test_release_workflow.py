"""Verify deterministic releases and publication retries with local Git and API fixtures."""

import hashlib
import io
import json
import os
import tarfile
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, call, patch
from urllib.error import HTTPError

from tools.scripts import release_publish as publisher
from tools.scripts import release_workflow as workflow

TAG = "v1.0.0-rc.1+build.2"
COMMIT = "a" * 40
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
        workflow.fetch_release_tag(self.root, "v1.0.0")

    def git(self, *args):
        return workflow.git(self.root, *args).decode().strip()

    def test_source_uses_version_in_tagged_commit(self):
        commit = self.git("rev-parse", "HEAD")
        event = self.git("rev-parse", "refs/tags/v1.0.0")
        (self.root / "VERSION").write_text("2.0.0\n", encoding="ascii")
        self.assertEqual(commit, workflow.source(self.root, "v1.0.0", event))
        self.git("tag", "-a", "v2.0.0", "-m", "Wrong version")
        workflow.fetch_release_tag(self.root, "v2.0.0")
        with self.assertRaisesRegex(ValueError, "must equal v1.0.0"):
            workflow.source(self.root, "v2.0.0")
        for tag in ("1.0.0", "v01.0.0", "v1.0.0-01", "v1.0.0+"):
            with self.subTest(tag=tag), self.assertRaises(ValueError):
                workflow.source(self.root, tag)

    def test_lightweight_tag_on_origin_is_rejected(self):
        self.git("tag", "-f", "v1.0.0")
        workflow.fetch_release_tag(self.root, "v1.0.0")
        with self.assertRaisesRegex(ValueError, "must be annotated"):
            workflow.source(self.root, "v1.0.0")

    def test_origin_annotated_tag_is_used_when_the_checkout_has_a_lightweight_tag(self):
        checkout = self.directory / "checkout"
        workflow.git(self.directory, "clone", "--quiet", "--no-tags", "origin", "checkout")
        workflow.git(checkout, "remote", "set-url", "origin", "../origin")
        workflow.git(checkout, "tag", "v1.0.0")
        tagged_commit = self.git("rev-parse", "HEAD")

        workflow.fetch_release_tag(checkout, "v1.0.0")
        self.assertEqual(tagged_commit, workflow.source(checkout, "v1.0.0", tagged_commit))
        self.assertEqual(
            b"commit", workflow.git(checkout, "cat-file", "-t", "refs/tags/v1.0.0").strip()
        )
        workflow.verify_remote_tag(checkout, "v1.0.0", tagged_commit)

    def test_checkout_and_event_must_match_tag(self):
        self.git("commit", "--allow-empty", "--quiet", "-m", "Different checkout")
        other_commit = self.git("rev-parse", "HEAD")
        with self.assertRaisesRegex(ValueError, "checkout does not match"):
            workflow.source(self.root, "v1.0.0")
        self.git("checkout", "--quiet", "--detach", "v1.0.0")
        with self.assertRaisesRegex(ValueError, "event does not match"):
            workflow.source(self.root, "v1.0.0", other_commit)

    def test_gitverse_stages_use_the_verified_source_checkout(self):
        commit = self.git("rev-parse", "HEAD")
        self.git("commit", "--allow-empty", "--quiet", "-m", "Different tooling commit")
        other_commit = self.git("rev-parse", "HEAD")
        checkout = self.directory / "source"
        workflow.git(self.directory, "clone", "--quiet", str(self.root), checkout)
        workflow.git(checkout, "checkout", "--quiet", "--detach", commit)
        with (
            patch.dict(os.environ, {"RELEASE_TAG": "v1.0.0", "RELEASE_COMMIT": commit}),
            patch.object(workflow, "check_gitverse_access") as check_access,
            patch.object(workflow, "check_catalog") as build,
            patch.object(workflow.sys, "argv", ["release_workflow"]),
        ):
            workflow.sys.argv[1:] = ["gitverse-preflight", "--source-root", str(checkout)]
            workflow.main()
            check_access.assert_called_once_with("v1.0.0")
            build.assert_not_called()
            workflow.sys.argv[1] = "checks"
            workflow.main()
            build.assert_called_once_with(checkout)
            workflow.sys.argv[1] = "archive"
            workflow.main()
            self.assertTrue((checkout / workflow.ASSET_DIRECTORY / workflow.CHECKSUMS).is_file())
            check_access.reset_mock()
            workflow.sys.argv[1] = "gitverse-preflight"
            with (
                patch.dict(os.environ, {"RELEASE_COMMIT": other_commit}),
                self.assertRaisesRegex(SystemExit, "event does not match the tagged commit"),
            ):
                workflow.main()
            check_access.assert_not_called()

    def test_remote_tag_is_resolved_and_moved_tag_is_rejected(self):
        commit = workflow.source(self.root, "v1.0.0")
        workflow.verify_remote_tag(self.root, "v1.0.0", commit)
        self.git("commit", "--allow-empty", "--quiet", "-m", "Other commit")
        self.git("tag", "-f", "-a", "v1.0.0", "-m", "Moved")
        with self.assertRaisesRegex(ValueError, "remote tag no longer"):
            workflow.verify_remote_tag(self.root, "v1.0.0", commit)

    def test_replacing_tag_annotation_at_the_same_commit_is_rejected(self):
        commit = workflow.source(self.root, "v1.0.0")
        self.git("tag", "-f", "-a", "v1.0.0", "-m", "Different annotation")
        with self.assertRaisesRegex(ValueError, "remote tag object no longer matches"):
            workflow.verify_remote_tag(self.root, "v1.0.0", commit)

    def test_archive_for_prerelease_and_metadata_is_reproducible(self):
        (self.root / "VERSION").write_bytes(f"{TAG[1:]}\n".encode("ascii"))
        self.git("add", "VERSION")
        self.git("commit", "--quiet", "-m", "Prerelease")
        self.git("tag", "-a", TAG, "-m", TAG)
        workflow.fetch_release_tag(self.root, TAG)
        commit = workflow.source(self.root, TAG)
        workflow.archive(self.root, TAG, commit)
        files = workflow.release_files(self.root, TAG)
        archive = next(iter(files))
        self.assertEqual("repo-templates-v1.0.0-rc.1_build.2.tar.gz", archive.name)
        with tarfile.open(archive) as stream:
            member = f"{archive.name.removesuffix('.tar.gz')}/VERSION"
            self.assertEqual(f"{TAG[1:]}\n".encode(), stream.extractfile(member).read())
        (self.root / "VERSION").write_text("3.0.0\n", encoding="ascii")
        self.git("config", "tar.umask", "0077")
        workflow.archive(self.root, TAG, commit)
        self.assertEqual(files, workflow.release_files(self.root, TAG))
        archive.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "does not match SHA256SUMS"):
            workflow.release_files(self.root, TAG)


class PublicationTests(unittest.TestCase):
    def setUp(self):
        Path(".tmp").mkdir(exist_ok=True)
        root = Path(
            self.enterContext(tempfile.TemporaryDirectory(prefix="publish-test-", dir=".tmp"))
        )
        self.archive = root / workflow.artifact_name(TAG)
        self.archive.write_bytes(b"fixture archive")
        self.sums = root / workflow.CHECKSUMS
        self.sums.write_bytes(b"fixture sums")
        self.files = {
            file: hashlib.sha256(file.read_bytes()).hexdigest()
            for file in (self.archive, self.sums)
        }
        self.github_draft = {
            "id": 1,
            "tag_name": TAG,
            "html_url": "https://github.com/org/repo/releases/tag/untagged-abc",
            "upload_url": "https://uploads.github.com/repos/org/repo/releases/1/assets{?name,label}",
            "draft": True,
            "assets": [],
        }
        self.github_assets = [
            {"name": file.name, "digest": f"sha256:{digest}"} for file, digest in self.files.items()
        ]
        self.gitverse_draft = {"id": 2, "tag_name": TAG, "draft": True, "assets": []}
        self.gitverse_assets = [
            self.github_assets[0],
            {**self.github_assets[1], "name": "SHA256SUMS.txt"},
        ]
        self.verify = Mock()
        self.api = self.enterContext(patch.object(publisher, "Api")).return_value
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

    def test_github_uses_new_draft_id_even_with_untagged_html_url(self):
        final = {**self.github_draft, "assets": self.github_assets}
        self.api.json.side_effect = [[], self.github_draft, final, {**final, "draft": False}]
        publisher.publish("github", TAG, COMMIT, self.files, self.verify)

        self.assertEqual(
            [
                call("GET", RELEASE_PAGE),
                call(
                    "POST",
                    RELEASES,
                    {
                        "tag_name": TAG,
                        "target_commitish": COMMIT,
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
                    f"{RELEASES}/1/assets?name={file.name}",
                    base="https://uploads.github.com",
                    data=file.read_bytes(),
                    content_type="application/octet-stream",
                )
                for file in self.files
            ],
            self.api.request.call_args_list,
        )

    def test_github_resumes_partial_draft_and_keeps_published_release(self):
        draft = {**self.github_draft, "assets": self.github_assets[:1]}
        final = {**draft, "assets": self.github_assets}
        published = {**final, "draft": False}
        self.api.json.side_effect = [[draft], final, published, [published]]
        for _ in range(2):
            publisher.publish("github", TAG, COMMIT, self.files, self.verify)
        self.api.request.assert_called_once_with(
            "POST",
            f"{RELEASES}/1/assets?name=SHA256SUMS",
            base="https://uploads.github.com",
            data=self.sums.read_bytes(),
            content_type="application/octet-stream",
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
                    publisher.publish("github", TAG, COMMIT, self.files, self.verify)
        self.api.request.assert_not_called()

    def test_gitverse_resumes_a_partial_draft_then_leaves_it_untouched(self):
        draft = self.gitverse_draft
        first = {
            "name": self.archive.name,
            "url": "https://api.gitverse.ru/public/api/attachments/1",
        }
        final = {**draft, "assets": [first, {"id": 2, "name": "SHA256SUMS.txt"}]}
        published = {**final, "draft": False}
        self.api.json.side_effect = [
            {**draft, "assets": [first]},
            final,
            published,
            published,
        ]
        self.api.request.side_effect = [
            self.archive.read_bytes(),
            self.archive.read_bytes(),
            self.sums.read_bytes(),
            self.archive.read_bytes(),
            self.sums.read_bytes(),
        ]
        for _ in range(2):
            publisher.publish("gitverse", TAG, COMMIT, self.files, self.verify)
        self.api.upload.assert_called_once_with(
            "/repos/org/repo/releases/2/assets?name=SHA256SUMS.txt",
            "attachment",
            self.sums,
            name="SHA256SUMS.txt",
        )
        self.assertEqual(1, sum(call.args[0] == "PATCH" for call in self.api.json.call_args_list))
        self.assertEqual(
            call("GET", "/public/api/attachments/1", accept=None),
            self.api.request.call_args_list[0],
        )

    def test_gitverse_creates_only_for_a_verified_tag_without_a_release(self):
        missing = publisher.ApiError(
            "GET", GITVERSE_RELEASE_BY_TAG, 404, "RELEASE_OR_TAG_NOT_FOUND"
        )
        final = {**self.gitverse_draft, "assets": self.gitverse_assets}
        create = call(
            "POST",
            RELEASES,
            {
                "tag_name": TAG,
                "target_commitish": COMMIT,
                "name": TAG,
                "draft": True,
                "prerelease": True,
                "body": f"Catalog release {TAG} ({COMMIT}).",
            },
        )
        self.api.json.side_effect = [missing, self.gitverse_draft, final, {**final, "draft": False}]
        publisher.publish("gitverse", TAG, COMMIT, self.files, self.verify)
        self.assertEqual(
            [
                call("GET", GITVERSE_RELEASE_BY_TAG),
                create,
                call("GET", f"{RELEASES}/2"),
                call("PATCH", f"{RELEASES}/2", {"draft": False}),
            ],
            self.api.json.call_args_list,
        )
        self.assertEqual(2, self.api.upload.call_count)

        self.api.reset_mock()
        self.verify.reset_mock()
        self.api.json.side_effect = [missing]
        self.verify.side_effect = [None, ValueError("remote tag moved")]
        with self.assertRaisesRegex(ValueError, "remote tag moved"):
            publisher.publish("gitverse", TAG, COMMIT, self.files, self.verify)
        self.api.json.assert_called_once_with("GET", GITVERSE_RELEASE_BY_TAG)
        self.api.upload.assert_not_called()

    def test_gitverse_create_conflict_is_recovered_by_exact_tag(self):
        missing = publisher.ApiError(
            "GET", GITVERSE_RELEASE_BY_TAG, 404, "RELEASE_OR_TAG_NOT_FOUND"
        )
        conflict = publisher.ApiError("POST", RELEASES, 409, "CONFLICT")
        published = {**self.gitverse_draft, "draft": False, "assets": self.gitverse_assets}
        self.api.json.side_effect = [missing, conflict, published]
        publisher.publish("gitverse", TAG, COMMIT, self.files, self.verify)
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
            publisher.publish("gitverse", TAG, COMMIT, self.files, self.verify)

    def test_gitverse_repo_not_found_stops_lookup_and_reports_create_errors(self):
        not_found = publisher.ApiError("GET", GITVERSE_RELEASE_BY_TAG, 404, "REPO_NOT_FOUND")
        self.api.json.side_effect = not_found
        with self.assertRaisesRegex(ValueError, "GET .*HTTP 404, REPO_NOT_FOUND"):
            publisher.publish("gitverse", TAG, COMMIT, self.files, self.verify)
        self.api.json.assert_called_once_with("GET", GITVERSE_RELEASE_BY_TAG)

        self.api.json.side_effect = [
            publisher.ApiError("GET", GITVERSE_RELEASE_BY_TAG, 404, "RELEASE_OR_TAG_NOT_FOUND"),
            publisher.ApiError("POST", RELEASES, 404, "REPO_NOT_FOUND"),
        ]
        with self.assertRaisesRegex(ValueError, "POST .*HTTP 404, REPO_NOT_FOUND"):
            publisher.publish("gitverse", TAG, COMMIT, self.files, self.verify)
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
                publisher.publish(host, TAG, COMMIT, self.files, self.verify)
        self.verify.assert_not_called()
        publisher.Api.assert_not_called()

    def test_conflicting_assets_fail_before_upload(self):
        self.api.json.return_value = [
            {
                "id": 1,
                "tag_name": TAG,
                "draft": True,
                "assets": [{"name": self.archive.name, "digest": f"sha256:{'0' * 64}"}],
            }
        ]
        with self.assertRaisesRegex(ValueError, "Conflicting release asset"):
            publisher.publish("github", TAG, COMMIT, self.files, self.verify)
        self.api.request.assert_not_called()
        self.api.json.assert_called_once_with("GET", RELEASE_PAGE)

    def test_remote_tag_failure_prevents_all_api_operations(self):
        self.verify.side_effect = ValueError("remote tag moved")
        with self.assertRaisesRegex(ValueError, "remote tag moved"):
            publisher.publish("gitverse", TAG, COMMIT, self.files, self.verify)
        publisher.Api.assert_not_called()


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

    def test_asset_download_uses_the_host_media_type_and_hashes_the_response(self):
        payload = b"\x1f\x8b\x00\xff"
        file = Path(workflow.artifact_name(TAG))
        files = {file: hashlib.sha256(payload).hexdigest()}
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
                publisher.publish(host, TAG, COMMIT, files, Mock())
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
