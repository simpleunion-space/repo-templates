"""Verify deterministic releases and publication retries with local Git and API fixtures."""

import hashlib
import io
import os
import tarfile
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import Mock, patch

from tools.scripts import release_publish as publisher
from tools.scripts import release_workflow as workflow

TAG = "v1.0.0-rc.1+build.2"
COMMIT = "a" * 40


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

    def test_github_creates_only_a_draft_for_an_existing_tag(self):
        assets = [
            {"name": file.name, "digest": f"sha256:{digest}"} for file, digest in self.files.items()
        ]
        draft = {"id": 1, "tag_name": TAG, "draft": True, "assets": []}
        self.api.json.side_effect = [[], [draft], {**draft, "assets": assets}, None]
        with patch.object(publisher.subprocess, "run") as command:
            publisher.publish("github", TAG, COMMIT, self.files, self.verify)
        operations = [call.args[0] for call in command.call_args_list]
        self.assertEqual(["gh", "release", "create", TAG], operations[0][:4])
        self.assertIn("--verify-tag", operations[0])
        self.assertIn("--draft", operations[0])
        self.assertIn("--prerelease", operations[0])
        self.assertEqual([str(self.archive), str(self.sums)], [op[4] for op in operations[1:]])
        self.assertTrue(all("--clobber" not in op for op in operations))
        self.api.json.assert_called_with("PATCH", "/repos/org/repo/releases/1", {"draft": False})

    def test_gitverse_resumes_a_partial_draft_then_leaves_it_untouched(self):
        draft = {"id": 2, "tag_name": TAG, "draft": True}
        first = {
            "name": self.archive.name,
            "url": "https://api.gitverse.ru/public/api/attachments/1",
        }
        final = {**draft, "assets": [first, {"id": 2, "name": "SHA256SUMS.txt"}]}
        self.api.json.side_effect = [
            [{**draft, "assets": [first]}],
            final,
            None,
            [{**final, "draft": False}],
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
        self.assertEqual("/public/api/attachments/1", self.api.request.call_args_list[0].args[1])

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
        with (
            patch.object(publisher.subprocess, "run") as command,
            self.assertRaisesRegex(ValueError, "Conflicting release asset"),
        ):
            publisher.publish("github", TAG, COMMIT, self.files, self.verify)
        command.assert_not_called()
        self.api.request.assert_not_called()

    def test_remote_tag_failure_prevents_all_api_operations(self):
        self.verify.side_effect = ValueError("remote tag moved")
        with self.assertRaisesRegex(ValueError, "remote tag moved"):
            publisher.publish("gitverse", TAG, COMMIT, self.files, self.verify)
        publisher.Api.assert_not_called()


if __name__ == "__main__":
    unittest.main()
