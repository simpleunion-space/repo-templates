"""Verify deterministic releases and publication retries with local Git and API fixtures."""

import io
import json
import os
import subprocess
import tarfile
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from http.client import IncompleteRead
from pathlib import Path
from unittest.mock import call, patch
from urllib.error import HTTPError

from tools.checks import check_progress, profile_matrix
from tools.checks.ci_checks import reported_stage
from tools.release import release_config
from tools.release import release_pages as pages
from tools.release import release_publish as publisher
from tools.release import release_workflow as workflow
from tools.release.release_workflow import LEGACY_INVENTORY_HEADER, LEGACY_INVENTORY_NAME
from tools.scripts.build_output import journal_state

TAG = "v1.0.0-rc.1+build.2"
REPOSITORY = "/repos/org/repo"
RELEASES = f"{REPOSITORY}/releases"
RELEASE_PAGE = f"{RELEASES}?per_page=30&page=1"
GITVERSE_RELEASE_BY_TAG = f"{RELEASES}/tags/v1.0.0-rc.1%2Bbuild.2"


class ReleaseWorkflowTests(unittest.TestCase):
    def setUp(self):
        Path("builds/tmp/tests").mkdir(parents=True, exist_ok=True)
        self.directory = Path(
            self.enterContext(
                tempfile.TemporaryDirectory(prefix="release-test-", dir="builds/tmp/tests")
            )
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

    def prepare_fixture(self, *, prepare=True):
        (self.root / "tools/docker").mkdir(parents=True, exist_ok=True)
        helper = "src/net-unity-tmpl/overlay/tools/scripts/unity_credentials.py"
        (self.root / helper).parent.mkdir(parents=True)
        matrix = self.root / "tools/checks/profile_matrix.py"
        matrix.parent.mkdir(exist_ok=True, parents=True)
        matrix.write_text("# TEMPLATE_EVIDENCE_DIR\n", encoding="utf-8")
        self.select_tracked_archive(
            extra=(
                ".gitignore",
                "tools/docker/release-checks.yaml",
                helper,
                "tools/checks/profile_matrix.py",
            )
        )
        for suffix in ("", "_EN"):
            body = "# Changelog\n\n## 1.0.0\n\n- Fixture\n"
            (self.root / f"CHANGELOG{suffix}.md").write_text(body, encoding="utf-8")
            (self.root / "docs").mkdir(exist_ok=True)
            (self.root / "docs" / f"changelog{suffix}.md").write_text(
                "---\ntitle: Fixture\n---\n" + body, encoding="utf-8"
            )
        self.git("add", "CHANGELOG.md", "CHANGELOG_EN.md", "docs")
        self.git("commit", "--quiet", "-m", "Changelog for release")
        (self.root / ".gitignore").write_text(".tmp/\nbuilds/\nreports/\n.env\n", encoding="utf-8")
        self.git("commit", "-a", "--quiet", "-m", "Ignore local outputs")
        self.git("tag", "-d", "v1.0.0")
        (self.root / ".env").write_text(
            "UNITY_SERVICE_ACCOUNT_ID=fixture-id\nUNITY_SERVICE_ACCOUNT_SECRET=fixture-secret\n"
            "GITHUB_API_TOKEN=fixture-gh\nGITVERSE_API_TOKEN=fixture-gv\nGITFLIC_API_TOKEN=fixture-gf\n",
            encoding="utf-8",
        )

        if not prepare:
            return
        with patch.object(workflow, "local_release_checks", side_effect=self.local_checks):
            self.assertEqual("v1.0.0", workflow.prepare(self.root, self.tokens()))
        return workflow.output_path(self.root, "v1.0.0")

    def local_checks(self, checkout, env, *, progress):
        self.assertNotIn("GITHUB_API_TOKEN", env)
        self.assertNotIn("GITVERSE_API_TOKEN", env)
        self.assertNotIn("GITFLIC_API_TOKEN", env)
        self.assertEqual(str(self.root / ".env"), env["UNITY_ENV_FILE"])
        self.assertFalse((checkout / ".env").exists())
        site = checkout / "builds/site/release"
        for name in (*pages.PAGES, ".nojekyll"):
            file = site / name
            file.parent.mkdir(parents=True, exist_ok=True)
            if name == ".nojekyll":
                file.touch()
            elif name.endswith(".html"):
                language = pages.PAGES[name]
                file.write_text(
                    f'<html lang="{language}"><main><h2>1.0.0</h2>'
                    '<select id="site-theme"></select></main></html>',
                    encoding="utf-8",
                )
            else:
                file.write_bytes(b"reviewed asset")
        for name in sorted(workflow.RELEASE_CHECKS):
            self.check_fixture(progress, name)

    @staticmethod
    def check_fixture(progress, name):
        paths = set()

        def report(path, title, outcome=("PASS", 0), extra=""):
            target = progress.area / "reports" / path / "report.md"
            target.parent.mkdir(parents=True, exist_ok=True)
            status, code = outcome
            target.write_text(
                f"# {title}\n\nStatus: **{status}**\n\nExit code: {code}\n{extra}",
                encoding="utf-8",
            )
            paths.add(target)

        if name == "matrix":
            report("ci/matrix", "Full profile matrix")
            report("tests/catalog", "tests")
            report(
                "catalog-coverage/test",
                "Catalog Python coverage",
                extra="Lines: 80%\nBranches: 65%\n",
            )
            table = ["Unity configuration: **PASS**", "Catalog tests: **PASS**"]
            for case in profile_matrix.selections():
                statuses = ["PASS"]
                for task in profile_matrix.TASKS:
                    outcome = profile_matrix.expected_outcome(case, task)
                    statuses.append(outcome[0])
                    results = ""
                    if case in profile_matrix.UNITY_PROFILES and task == "tests":
                        results = "Unity NUnit: 1/1 passed; 0 failed.\n"
                    report(
                        f"profile-matrix/first/profiles/{case}/{task}/task", task, outcome, results
                    )
                table.append(f"| `{case}` | " + " | ".join([*statuses, "PASS"]) + " |")
                report(f"ci/cleanup-{case}", f"clean up {case}")
            report("profile-matrix/first", "Profile matrix", extra="\n".join(table))
        else:
            titles, actions = check_progress.required_checks(name)
            for index, title in enumerate(sorted(titles)):
                report(f"ci/{name}-{index}", title)
            for task in actions:
                prefix = f"profile-smoke/{name}/" if name.startswith("smoke ") else ""
                report(f"{prefix}{task}/task", task)
        progress.record(name, paths)

    @staticmethod
    def tokens():
        return {key: "fixture-token" for key in ("GITHUB_API_TOKEN", "GITVERSE_API_TOKEN")}

    def test_prepare_before_tag_and_publish_reviewed_materials_on_all_hosts(self):
        self.assertEqual(("github", "gitverse"), publisher.RELEASE_HOSTS)
        self.assertEqual(publisher.RELEASE_HOSTS, tuple(release_config.HOSTS))
        prepared = self.prepare_fixture()
        original = (prepared / "repo-templates-v1.0.0.tar.gz").read_bytes()
        original_zip = (prepared / "repo-templates-v1.0.0.zip").read_bytes()
        self.assertEqual("", self.git("tag", "--list"))
        self.git("tag", "-a", "v1.0.0", "-m", "Reviewed")
        with (
            patch.object(workflow, "verify_remote_tag") as remote,
            patch.object(
                workflow, "repository_for_remote", return_value="owner/repo"
            ) as repository,
            patch.object(
                workflow,
                "inspect_release",
                return_value=publisher.ReleaseInspection("missing", (), ()),
            ) as preflight,
            patch.object(workflow, "publish") as publish,
            patch.object(workflow, "complete_release") as complete,
            patch.object(workflow, "verify_published", return_value="API") as verify,
            patch.object(workflow, "local_release_checks") as checks,
            patch.object(workflow, "git", wraps=workflow.git) as git,
        ):

            def inspect_upload(host, tag, payloads, **kwargs):
                tar, zip_file = payloads
                self.assertEqual(original, tar.read_bytes())
                self.assertEqual(original_zip, zip_file.read_bytes())
                self.assertFalse((tar.parent / "site").exists())
                return unittest.mock.Mock(recovered_starters=[])

            publish.side_effect = inspect_upload
            workflow.publish_prepared(self.root, "v1.0.0", self.tokens())
            self.assertEqual(
                list(publisher.RELEASE_HOSTS), [item.args[1] for item in repository.call_args_list]
            )
            self.assertEqual(
                list(publisher.RELEASE_HOSTS) * 2, [item.args[0] for item in remote.call_args_list]
            )
            self.assertEqual(
                list(publisher.RELEASE_HOSTS), [item.args[0] for item in preflight.call_args_list]
            )
            self.assertEqual(
                list(publisher.RELEASE_HOSTS), [item.args[0] for item in publish.call_args_list]
            )
            self.assertEqual(
                [host for host in publisher.RELEASE_HOSTS for _ in range(2)],
                [item.args[0] for item in verify.call_args_list],
            )
            self.assertEqual(len(publisher.RELEASE_HOSTS), complete.call_count)
            self.assertTrue(
                all(call.kwargs["finalize"] is False for call in publish.call_args_list)
            )
            self.assertFalse(publish.call_args.args[2][0].parent.exists())
            self.assertFalse(any(item.args[1] in {"push", "commit"} for item in git.call_args_list))
            checks.assert_not_called()

    def test_existing_tag_rechecks_without_copy_or_rebuilding(self):
        prepared = self.prepare_fixture()
        tag = "v1.0.0"
        self.git("tag", "-a", tag, "-m", "Reviewed")
        self.assertEqual(
            {
                workflow.PREPARATION,
                workflow.CHECK_EVIDENCE,
                "summary.md",
                *workflow.archive_names(tag),
            },
            {child.name for child in prepared.iterdir()},
        )
        self.assertFalse((prepared / "site").exists())
        self.assertFalse((prepared / ".reviewed").exists())
        original = workflow.reviewed_materials(self.root, tag)
        (self.root / "VERSION").write_text("1.0.1\n", encoding="utf-8")
        with patch.object(workflow, "local_release_checks") as checks:
            self.assertEqual(tag, workflow.prepare(self.root, {"RELEASE_TAG": tag}))
            self.assertEqual(original, workflow.reviewed_materials(self.root, tag))
            checks.assert_not_called()

    def test_existing_tag_requires_both_archives_and_rejects_edited_files(self):
        tag = "v1.0.0"
        prepared = self.prepare_fixture()
        self.git("tag", "-a", tag, "-m", "Reviewed")
        name = workflow.zip_name(tag)
        zip_file = prepared / name
        original = zip_file.read_bytes()
        zip_file.unlink()
        with (
            patch.object(workflow, "local_release_checks") as checks,
            patch.object(workflow, "publish") as publish,
        ):
            with self.assertRaisesRegex(ValueError, "missing prepared files"):
                workflow.publish_prepared(self.root, tag, self.tokens())
            with self.assertRaisesRegex(ValueError, "missing prepared files"):
                workflow.prepare(self.root, {"RELEASE_TAG": tag})
            publish.assert_not_called()
            checks.assert_not_called()
        zip_file.write_bytes(original)
        (prepared / "extra.txt").write_text("manual", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Unexpected or missing"):
            workflow.prepare(self.root, {"RELEASE_TAG": tag})
        self.assertEqual("manual", (prepared / "extra.txt").read_text(encoding="utf-8"))

    def test_prepare_existing_rebuilds_missing_preparation_and_rejects_modified_bundle(self):
        self.prepare_fixture(prepare=False)
        tag = "v1.0.0"
        self.git("tag", "-a", tag, "-m", "Already tagged")
        with patch.object(
            workflow, "local_release_checks", side_effect=self.local_checks
        ) as checks:
            self.assertEqual(tag, workflow.prepare(self.root, {"RELEASE_TAG": tag}))
            checks.assert_called_once()
        prepared = workflow.output_path(self.root, tag)
        (prepared / "repo-templates-v1.0.0.zip").write_bytes(b"changed ZIP")
        with self.assertRaises((ValueError, tarfile.TarError, zipfile.BadZipFile, OSError)):
            workflow.prepare(self.root, {"RELEASE_TAG": "v1.0.0"})

    def test_publish_refuses_missing_tag_and_changed_prepared_materials(self):
        prepared = self.prepare_fixture()
        with patch.object(workflow, "publish") as publish:
            with self.assertRaisesRegex(ValueError, "Local release tag v1.0.0"):
                workflow.publish_prepared(self.root, "v1.0.0", self.tokens())
            self.git("tag", "-a", "v1.0.0", "-m", "Reviewed")
            (prepared / "repo-templates-v1.0.0.tar.gz").write_bytes(b"changed archive")
            with self.assertRaises((ValueError, tarfile.TarError, zipfile.BadZipFile, OSError)):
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

    def test_prepare_report_failure_keeps_previous_successful_bundle(self):
        prepared = self.prepare_fixture()
        original = workflow.reviewed_materials(self.root, "v1.0.0")
        with (
            patch.object(workflow, "local_release_checks", side_effect=self.local_checks),
            patch.object(workflow, "write_report", side_effect=OSError("report denied")),
            self.assertRaisesRegex(OSError, "report denied"),
        ):
            workflow.prepare(self.root, self.tokens())
        self.assertEqual(original, workflow.reviewed_materials(self.root, "v1.0.0"))
        self.assertEqual(
            original[workflow.PREPARATION], (prepared / workflow.PREPARATION).read_bytes()
        )

    def test_preparation_accepts_both_matrix_locations_and_requires_evidence_support(self):
        self.prepare_fixture(prepare=False)
        current = self.root / "tools/checks/profile_matrix.py"
        legacy = self.root / "tools/scripts/profile_matrix.py"
        workflow.check_preparation_inputs(self.root, TAG)
        legacy.parent.mkdir(exist_ok=True)
        current.rename(legacy)
        legacy.write_text("# TEMPLATE_MATRIX_RUN\n", encoding="utf-8")
        workflow.check_preparation_inputs(self.root, TAG)
        current.write_text("# no progress support\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "matrix evidence.*tools/checks"):
            workflow.check_preparation_inputs(self.root, TAG)

    def test_historical_tree_without_validation_tools_fails_before_matrix(self):
        with patch.object(workflow, "local_release_checks") as checks:
            for tag in ("v1.0.0", "v1.0.6", "v1.1.0"):
                with (
                    self.subTest(tag=tag),
                    self.assertRaisesRegex(ValueError, "release-checks.yaml"),
                ):
                    workflow.check_preparation_inputs(self.root, tag)
            checks.assert_not_called()

    def test_legacy_rebuild_reports_actual_missing_capabilities(self):
        if not os.environ.get("TEMPLATE_CHECK_HISTORY"):
            with self.assertRaisesRegex(ValueError, "release-checks.yaml"):
                workflow.check_preparation_inputs(self.root, "v1.1.0")
            return
        catalog = Path(__file__).resolve().parents[1]
        for version in ("1.0.0", "1.0.5", "1.0.6", "1.1.0", "1.1.1", "1.1.2"):
            tag = f"v{version}"
            with self.subTest(version=version), tempfile.TemporaryDirectory(dir=self.root) as tmp:
                folder = Path(tmp)
                snapshot = workflow.git(catalog, "archive", "--format=tar", tag)
                with tarfile.open(fileobj=io.BytesIO(snapshot), mode="r:") as archive:
                    for member in archive:
                        if not member.isfile() or not member.name.endswith(
                            (
                                "CHANGELOG.md",
                                "CHANGELOG_EN.md",
                                "docs/changelog.md",
                                "docs/changelog_EN.md",
                                "tools/docker/release-checks.yaml",
                                "unity_credentials.py",
                                "tools/scripts/profile_matrix.py",
                                "tools/checks/profile_matrix.py",
                            )
                        ):
                            continue
                        entry = workflow.checked_path(folder, member.name.split("/"))
                        entry.parent.mkdir(parents=True, exist_ok=True)
                        entry.write_bytes(archive.extractfile(member).read())
                reason = (
                    "CHANGELOG.md"
                    if version < "1.0.5"
                    else "unity_credentials.py"
                    if version < "1.1.0"
                    else "release-checks.yaml"
                    if version == "1.1.0"
                    else "matrix evidence"
                )
                with self.assertRaisesRegex(ValueError, reason):
                    workflow.check_preparation_inputs(folder, tag)

    def test_rejects_skipped_unrelated_and_incomplete_check_reports(self):
        progress = check_progress.CheckProgress(
            self.root, validator=check_progress.release_evidence
        )
        self.check_fixture(progress, "native")
        self.check_fixture(progress, "matrix")
        for stage in ("native", "matrix"):
            check_progress.release_evidence(stage, progress.records[stage])
            evidence = progress.records[stage]["reports"]
            for key in list(evidence):
                if any(
                    marker in key
                    for marker in [
                        "catalog-coverage",
                        "net-all/tests",
                        "net-unity/build",
                        "native-0",
                    ]
                ):
                    original = evidence.pop(key)
                    with self.assertRaises(ValueError):
                        check_progress.release_evidence(stage, progress.records[stage])
                    evidence[key] = original
        record = progress.records["native"]
        with self.assertRaises(ValueError):
            check_progress.release_evidence("browser", record)
        key = next(iter(record["reports"]))
        record["reports"][key] = record["reports"][key].replace("**PASS**", "**SKIP**")
        with self.assertRaises(ValueError):
            check_progress.release_evidence("native", record)

    def test_fresh_try_rejects_resume_before_running_checks(self):
        self.prepare_fixture(prepare=False)
        with (
            patch.object(workflow, "local_release_checks") as checks,
            self.assertRaisesRegex(ValueError, "RESUME is no longer supported"),
        ):
            workflow.prepare(self.root, {"RELEASE_RESUME": "0" * 12})
        checks.assert_not_called()
        self.assertFalse((self.root / "builds/release").exists())
        self.assertFalse((self.root / "builds/.work").exists())

    def test_failure_retains_the_last_bundle_and_restarts_all_checks(self):
        prepared = self.prepare_fixture()
        original = workflow.reviewed_materials(self.root, "v1.0.0")
        snapshots = []

        def partial(checkout, env, *, progress):
            snapshots.append(checkout)
            self.check_fixture(progress, "native")
            failed = progress.area / "reports" / "ci" / "failure" / "report.md"
            failed.parent.mkdir(parents=True)
            failed.write_text(
                "# Broken fixture step\n\nStatus: **FAIL**\n\nReason: fixture\n",
                encoding="utf-8",
            )
            raise ValueError("fixture stage interrupted")

        def restart(checkout, env, *, progress):
            snapshots.append(checkout)
            self.assertEqual({}, progress.records)
            self.local_checks(checkout, env, progress=progress)

        with patch.object(workflow, "local_release_checks", side_effect=partial) as checks:
            with self.assertRaisesRegex(ValueError, "fixture stage interrupted"):
                workflow.prepare(self.root, self.tokens())
            self.assertEqual(original, workflow.reviewed_materials(self.root, "v1.0.0"))
            self.assertFalse(snapshots[0].exists())
            report = self.root / "reports/release-prepare.md"
            body = report.read_text(encoding="utf-8")
            self.assertIn("Status: **FAIL**", body)
            self.assertIn("fixture stage interrupted", body)
            self.assertIn("| Broken fixture step | FAIL |", body)
            self.assertNotIn("RESUME=", body)
            checks.side_effect = restart
            self.assertEqual("v1.0.0", workflow.prepare(self.root, self.tokens()))
        self.assertEqual(2, checks.call_count)
        self.assertNotEqual(*snapshots)
        self.assertTrue(all(not path.exists() for path in snapshots))
        updated = workflow.reviewed_materials(self.root, "v1.0.0")
        self.assertNotEqual(original[workflow.PREPARATION], updated[workflow.PREPARATION])
        self.assertEqual((prepared / "summary.md").read_bytes(), report.read_bytes())
        self.assertFalse(any((self.root / "builds/tmp").iterdir()))

    def test_interrupting_installation_keeps_previous_approved_release(self):
        prepared = self.prepare_fixture()
        first = workflow.reviewed_materials(self.root, "v1.0.0")
        with (
            patch.object(workflow, "local_release_checks", side_effect=self.local_checks),
            patch.object(workflow, "write_tree", side_effect=KeyboardInterrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            workflow.prepare(self.root, self.tokens())
        self.assertEqual(first, workflow.reviewed_materials(self.root, "v1.0.0"))
        self.assertFalse(any((self.root / "builds/tmp").iterdir()))
        self.assertFalse((self.root / ".tmp").exists())
        self.assertEqual(prepared, self.root / "builds/release")

    def test_successful_install_is_single_and_does_not_depend_on_the_workspace(self):
        prepared = self.prepare_fixture()
        first = json.loads((prepared / workflow.PREPARATION).read_bytes())
        for path in (
            "VERSION",
            "CHANGELOG.md",
            "CHANGELOG_EN.md",
            "docs/changelog.md",
            "docs/changelog_EN.md",
        ):
            target = self.root / path
            target.write_bytes(target.read_bytes().replace(b"1.0.0", b"1.0.1"))
        self.git("commit", "-a", "--quiet", "-m", "Next fixture version")
        tag = "v1.0.1"

        def run(checkout, env, *, progress):
            self.local_checks(checkout, env, progress=progress)
            for page in (checkout / "builds/site").rglob("*.html"):
                page.write_bytes(page.read_bytes().replace(b"1.0.0", b"1.0.1"))

        with patch.object(workflow, "local_release_checks", side_effect=run):
            self.assertEqual(tag, workflow.prepare(self.root, self.tokens()))
        self.assertEqual(prepared, self.root / "builds/release")
        self.assertEqual(tag, workflow.installed_tag(prepared))
        self.assertFalse(any(prepared.glob("*1.0.0*")))
        self.assertEqual([], list((self.root / "builds/tmp").iterdir()))
        self.assertFalse((self.root / "builds/publication").exists())
        self.assertFalse((self.root / "builds/.work").exists())
        self.assertFalse((self.root / ".tmp").exists())
        self.assertIsNone(workflow.reviewed_reference(self.root, "v1.0.0"))
        with self.assertRaises(ValueError):
            workflow.reviewed_materials(self.root, "v1.0.0")
        reviewed = workflow.reviewed_materials(self.root, tag)
        self.assertNotEqual(first["run"], json.loads(reviewed[workflow.PREPARATION])["run"])
        self.assertEqual(
            "PASS",
            (self.root / "reports/release-prepare.md").read_text(encoding="utf-8").split("**")[1],
        )
        self.git("tag", "-a", tag, "-m", "Reviewed")
        (self.root / "builds/tmp").rmdir()
        with patch.object(workflow, "local_release_checks") as checks:
            self.assertEqual(tag, workflow.prepare(self.root, {"RELEASE_TAG": tag}))
        checks.assert_not_called()
        self.assertEqual(reviewed, workflow.reviewed_materials(self.root, tag))

    def test_deleted_archives_require_new_preparation_and_cannot_be_uploaded(self):
        prepared = self.prepare_fixture()
        tag = "v1.0.0"
        self.git("tag", "-a", tag, "-m", "Reviewed")
        prepared.rename(self.directory / "user-copy")
        with patch.object(workflow, "publish") as publish:
            with self.assertRaisesRegex(ValueError, "release-prepare TAG="):
                workflow.publish_prepared(self.root, tag, self.tokens())
            publish.assert_not_called()
        with patch.object(
            workflow, "local_release_checks", side_effect=self.local_checks
        ) as checks:
            self.assertEqual(tag, workflow.prepare(self.root, {"RELEASE_TAG": tag}))
        checks.assert_called_once()
        self.assertEqual(
            set(workflow.archive_names(tag)),
            {p.name for p in prepared.glob("*.gz")} | {p.name for p in prepared.glob("*.zip")},
        )

    def test_rejects_changed_preparation_summary_or_incomplete_evidence(self):
        tag = "v1.0.0"
        prepared = self.prepare_fixture()
        self.git("tag", "-a", tag, "-m", "Reviewed")
        files = workflow.reviewed_materials(self.root, tag)
        evidence = json.loads(files[workflow.CHECK_EVIDENCE])
        missing = json.loads(files[workflow.CHECK_EVIDENCE])
        del missing["checks"]["native"]
        mismatch = {**evidence, "run": "unknown"}
        skipped = json.loads(files[workflow.CHECK_EVIDENCE])
        reports = skipped["checks"]["native"]["reports"]
        key = next(iter(reports))
        reports[key] = reports[key].replace("**PASS**", "**SKIP**")
        for name, value in (
            (workflow.SUMMARY, b"Status: **FAIL**"),
            (workflow.PREPARATION, b"{}"),
            (workflow.CHECK_EVIDENCE, b"{}"),
            (workflow.CHECK_EVIDENCE, workflow.encode_json(missing)),
            (workflow.CHECK_EVIDENCE, workflow.encode_json(mismatch)),
            (workflow.CHECK_EVIDENCE, workflow.encode_json(skipped)),
        ):
            with self.subTest(file=name), patch.object(workflow, "credentials") as tokens:
                (prepared / name).write_bytes(value)
                with self.assertRaises(ValueError):
                    workflow.publish_prepared(self.root, tag, self.tokens())
                tokens.assert_not_called()
                (prepared / name).write_bytes(files[name])

    def test_prepare_rejects_source_modified_by_checks_and_preserves_old_materials(self):
        prepared = self.prepare_fixture()
        original = (prepared / "repo-templates-v1.0.0.tar.gz").read_bytes()

        def modified(checkout, _environment, **_kwargs):
            (checkout / "CHANGELOG.md").write_text("Modified during test", encoding="utf-8")

        with (
            patch.object(workflow, "local_release_checks", side_effect=modified),
            self.assertRaisesRegex(ValueError, "changed the checked-out source"),
        ):
            workflow.prepare(self.root, self.tokens())
        self.assertEqual(original, (prepared / "repo-templates-v1.0.0.tar.gz").read_bytes())

    def test_reading_recovers_interrupted_material_replacement(self):
        prepared = self.prepare_fixture()
        tag = "v1.0.0"
        original = (prepared / workflow.artifact_name(tag)).read_bytes()
        work = workflow.release_staging(self.root)
        (work / "next").mkdir(parents=True)
        (work / "previous").mkdir()
        candidate = work / "next/artifact"
        candidate.mkdir()
        (candidate / "partial").write_text("interrupted", encoding="utf-8")
        state = journal_state(work, {"artifact": prepared})
        (work / "pending").write_text(json.dumps(state), encoding="utf-8")
        prepared.rename(work / "previous/artifact")
        candidate.rename(prepared)
        self.assertEqual(
            original, workflow.reviewed_materials(self.root, tag)[workflow.artifact_name(tag)]
        )
        self.assertFalse((prepared / "partial").exists())
        self.assertFalse((work / "pending").exists())

    def test_preflight_validates_both_hosts_before_any_write_and_check_is_readonly(self):
        self.prepare_fixture()
        tag = "v1.0.0"
        self.git("tag", "-a", tag, "-m", "Reviewed")
        with (
            patch.object(workflow, "verify_remote_tag"),
            patch.object(workflow, "repository_for_remote", return_value="owner/repo"),
            patch.object(
                workflow,
                "inspect_release",
                side_effect=[
                    publisher.ReleaseInspection("published", (), ()),
                    ValueError("conflicting ZIP"),
                ],
            ) as preflight,
            patch.object(workflow, "publish") as publish,
            patch.object(workflow, "complete_release") as complete,
        ):
            with self.assertRaisesRegex(ValueError, "conflicting ZIP"):
                workflow.publish_prepared(self.root, tag, self.tokens())
            self.assertEqual(2, preflight.call_count)
            publish.assert_not_called()
            complete.assert_not_called()
            preflight.reset_mock(side_effect=True)
            preflight.return_value = publisher.ReleaseInspection("published", (), ())
            workflow.publish_prepared(self.root, tag, {**self.tokens(), "RELEASE_CHECK": "1"})
            self.assertEqual(2, preflight.call_count)
            publish.assert_not_called()
            complete.assert_not_called()

    def test_remote_tag_content_is_checked_without_mutating_local_refs(self):
        prepared = self.prepare_fixture()
        self.git("tag", "-a", "v1.0.0", "-m", "Reviewed")
        remote = self.directory / "remote-check"
        remote.mkdir()
        workflow.git(remote, "init", "--quiet")
        address = "https://github.com/owner/repo.git"

        def fixture_git(checkout, *arguments):
            self.assertIn(address, arguments)
            arguments = [str(self.root) if arg == address else arg for arg in arguments]
            return subprocess.run(
                ["git", "-C", str(checkout), *arguments],
                capture_output=True,
                check=False,
            )

        with patch.object(workflow, "public_git", side_effect=fixture_git) as transport:
            payload = prepared / "repo-templates-v1.0.0.tar.gz"
            workflow.verify_remote_tag("github", "owner/repo", "v1.0.0", remote, payload)
            self.assertEqual(
                [
                    call(remote, "ls-remote", "--exit-code", "--refs", address, "refs/tags/v1.0.0"),
                    call(
                        remote,
                        "fetch",
                        "--quiet",
                        "--no-tags",
                        "--depth=1",
                        address,
                        "refs/tags/v1.0.0",
                    ),
                ],
                transport.call_args_list,
            )
            self.assertEqual("v1.0.0", self.git("tag", "--list"))
            self.git("tag", "-d", "v1.0.0")
            with self.assertRaisesRegex(ValueError, "push it before publication"):
                workflow.verify_remote_tag("github", "owner/repo", "v1.0.0", remote, payload)

    def test_remote_tag_network_errors_are_distinct_from_missing_tag(self):
        for statuses, message in (
            ([128], "Could not read release tag"),
            ([0, 128], "Could not fetch release tag"),
            ([2], "is missing"),
        ):
            with (
                self.subTest(statuses=statuses),
                patch.object(
                    workflow,
                    "public_git",
                    side_effect=[subprocess.CompletedProcess([], status) for status in statuses],
                ),
                self.assertRaisesRegex(ValueError, message),
            ):
                workflow.verify_remote_tag("gitverse", "owner/repo", "v1.0.0", self.root, None)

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
        marker.parent.mkdir(parents=True, exist_ok=True)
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
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_bytes(b"3\n")
        for path in extra:
            if not (self.root / path).exists():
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

    def test_zip_contains_the_same_unicode_paths_modes_and_bytes(self):
        tag = "v1.0.0"
        name = "space Ю.txt"
        self.select_tracked_archive(extra=(name,))
        workflow.git(self.root, "update-index", "--chmod=+x", name)
        self.git("commit", "--quiet", "-m", "Executable fixture")
        self.git("tag", "-f", tag)
        ref = workflow.source(self.root, tag)
        workflow.archive(self.root, tag, ref)
        archive = workflow.release_archive(self.root, tag, ref=ref)
        contents = workflow.create_release_zip(archive)
        self.assertEqual(contents, workflow.create_release_zip(archive))
        workflow.verify_release_zip(archive, contents)
        with zipfile.ZipFile(io.BytesIO(contents)) as package:
            entry = package.getinfo(f"repo-templates-{tag}/{name}")
            self.assertEqual(b"fixture\n", package.read(entry))
            self.assertEqual(0o100775, entry.external_attr >> 16)
            self.assertEqual((1980, 1, 1, 0, 0, 0), entry.date_time)
        output = io.BytesIO()
        with (
            zipfile.ZipFile(io.BytesIO(contents)) as source,
            zipfile.ZipFile(output, "w") as changed,
        ):
            for entry in source.infolist():
                changed.writestr(
                    entry, b"changed" if entry.filename.endswith(name) else source.read(entry)
                )
        with self.assertRaisesRegex(ValueError, "ZIP contents differ"):
            workflow.verify_release_zip(archive, output.getvalue())

    def test_format_four_normalizes_modes_and_rejects_an_extra_directory(self):
        tag = "v1.0.0"
        self.select_tracked_archive(extra=("file.txt",))
        (self.root / workflow.ARCHIVE_FORMAT_FILE).write_text("4\n", encoding="ascii")
        self.git("commit", "-a", "--quiet", "-m", "Standard mode archive")
        self.git("tag", "-f", tag)
        ref = workflow.source(self.root, tag)
        workflow.archive(self.root, tag, ref)
        payload = workflow.release_archive(self.root, tag, ref=ref)
        archive_root = payload.name.removesuffix(".tar.gz")
        changed = payload.parent / "changed" / payload.name
        changed.parent.mkdir()
        with tarfile.open(payload) as package, tarfile.open(changed, "w:gz") as output:
            for member in package.getmembers():
                self.assertEqual(0o755 if member.isdir() else 0o644, member.mode)
                output.addfile(member, package.extractfile(member) if member.isfile() else None)
            extra = tarfile.TarInfo(f"{archive_root}/extra")
            extra.type = tarfile.DIRTYPE
            extra.mode = 0o755
            output.addfile(extra)
        workflow.verify_prepared_archive(self.root, tag, ref, payload)
        with self.assertRaisesRegex(ValueError, "contents differ"):
            workflow.verify_prepared_archive(self.root, tag, ref, changed)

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
        ):
            self.assertEqual("org/repo", release_config.repository_name(url, host))
        for url in (
            "https://token@github.com/org/repo.git",
            "https://github.com.invalid/org/repo.git",
            "https://github.com/../repo.git",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                release_config.repository_name(url, "github")

    def test_ssh_remotes_are_read_through_canonical_https(self):
        for host, url in (
            ("github", "https://github.com/org/repo.git"),
            ("gitverse", "https://gitverse.ru/org/repo.git"),
        ):
            with self.subTest(host=host):
                name = release_config.repository_name(
                    f"git@{release_config.HOSTS[host][0]}:org/repo.git", host
                )
                self.assertEqual(url, release_config.https_remote(host, name))

    def test_public_git_uses_https_only_without_publication_credentials_or_user_rewrites(self):
        root = Path("fixture")
        address = "https://github.com/org/repo.git"
        with (
            patch.dict(
                os.environ,
                {
                    "GITHUB_API_TOKEN": "fixture-secret",
                    "GIT_CONFIG_COUNT": "1",
                    "GIT_CONFIG_KEY_0": "url.ssh://fixture.insteadOf",
                    "GIT_CONFIG_VALUE_0": "https://github.com/",
                    "GIT_TRACE_CURL": "1",
                },
            ),
            patch.object(release_config.subprocess, "run") as run,
        ):
            release_config.public_git(root, "ls-remote", address)
        command = run.call_args.args[0]
        env = run.call_args.kwargs["env"]
        self.assertIn("http.followRedirects=false", command)
        self.assertIn("credential.helper=", command)
        self.assertIn("http.sslVerify=true", command)
        self.assertEqual(["ls-remote", address], command[-2:])
        self.assertEqual("https", env["GIT_ALLOW_PROTOCOL"])
        self.assertEqual(os.devnull, env["GIT_CONFIG_GLOBAL"])
        self.assertEqual("1", env["GIT_CONFIG_NOSYSTEM"])
        self.assertEqual("0", env["GIT_TERMINAL_PROMPT"])
        self.assertNotIn("fixture-secret", " ".join(command))
        for key in (
            "GITHUB_API_TOKEN",
            "GIT_CONFIG_COUNT",
            "GIT_CONFIG_KEY_0",
            "GIT_CONFIG_VALUE_0",
            "GIT_TRACE_CURL",
        ):
            self.assertNotIn(key, env)

    def test_publication_credentials_file_and_environment(self):
        Path("builds/tmp/tests").mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir="builds/tmp/tests") as directory:
            root = Path(directory).resolve()
            file = root / "keys with spaces.env"
            file.write_text(
                'GITHUB_API_TOKEN="fixture-gh"\nGITVERSE_API_TOKEN=fixture-gv\n',
                encoding="utf-8-sig",
            )
            env = {"PUBLISH_ENV_FILE": str(file), "GITVERSE_API_TOKEN": "environment-gv"}
            values = release_config.credentials(root, env)
            self.assertEqual("fixture-gh", values["GITHUB_API_TOKEN"])
            self.assertEqual("environment-gv", values["GITVERSE_API_TOKEN"])
            self.assertEqual({}, release_config.without_publication_credentials({**env, **values}))
            file.write_text("GITHUB_API_TOKEN=fixture-gh\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "GITVERSE_API_TOKEN"):
                release_config.credentials(root, {"PUBLISH_ENV_FILE": str(file)})

    def test_publication_rejects_duplicate_credentials_without_disclosing_values(self):
        Path("builds/tmp/tests").mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir="builds/tmp/tests") as directory:
            root = Path(directory)
            (root / ".env").write_text(
                "GITHUB_API_TOKEN=first-fixture\nGITHUB_API_TOKEN=second-fixture\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(
                ValueError, "Duplicate publication credential GITHUB_API_TOKEN"
            ) as failure:
                release_config.credentials(root, {})
            self.assertNotIn("fixture", str(failure.exception))

    def test_publication_reads_only_its_keys_from_shared_root_dotenv(self):
        Path("builds/tmp/tests").mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir="builds/tmp/tests") as directory:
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
                },
                values,
            )


class PublicationTests(unittest.TestCase):
    def setUp(self):
        Path("builds/tmp/tests").mkdir(parents=True, exist_ok=True)
        root = Path(
            self.enterContext(
                tempfile.TemporaryDirectory(prefix="publish-test-", dir="builds/tmp/tests")
            )
        )
        self.archive = root / workflow.artifact_name(TAG)
        self.archive.write_bytes(b"fixture archive")
        self.zip = root / workflow.zip_name(TAG)
        self.zip.write_bytes(b"fixture zip")
        self.github_draft = {
            "id": 1,
            "tag_name": TAG,
            "html_url": "https://github.com/org/repo/releases/tag/untagged-abc",
            "upload_url": "https://uploads.github.com/repos/org/repo/releases/1/assets{?name,label}",
            "draft": True,
            "prerelease": True,
            "assets": [],
        }
        self.github_assets = [{"id": 3, "name": self.archive.name}]
        self.gitverse_draft = {
            "id": 2,
            "tag_name": TAG,
            "draft": True,
            "prerelease": True,
            "assets": [],
        }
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
                    "GITHUB_API_TOKEN": "fixture",
                    "GITVERSE_REPOSITORY": "org/repo",
                    "GITVERSE_API_TOKEN": "fixture",
                },
            )
        )

    def test_preflight_rejects_mismatched_release_semantics_before_upload(self):
        for host, draft in (("github", self.github_draft), ("gitverse", self.gitverse_draft)):
            for tag in (TAG, "v1.1.4", "v1.1.4+local-build"):
                for is_draft in (True, False):
                    with self.subTest(host=host, tag=tag, draft=is_draft):
                        record = {
                            **draft,
                            "tag_name": tag,
                            "draft": is_draft,
                            "prerelease": not publisher.is_prerelease(tag),
                        }
                        response = [record] if host == "github" else record
                        self.api.json.side_effect = [{"private": False}, response, response]
                        with self.assertRaisesRegex(ValueError, "prerelease state"):
                            publisher.inspect_release(host, tag, (self.archive, self.zip))
                        with self.assertRaisesRegex(ValueError, "prerelease state"):
                            publisher.publish(host, tag, (self.archive, self.zip))
        self.api.request.assert_not_called()
        self.api.upload.assert_not_called()
        self.assertTrue(all(call.args[0] == "GET" for call in self.api.json.call_args_list))

    def test_preflight_rejects_a_private_or_unverified_repository(self):
        for repository in ({"private": True}, {"visibility": "internal"}, {}):
            with self.subTest(repository=repository):
                self.api.json.return_value = repository
                with self.assertRaisesRegex(ValueError, "publicly accessible"):
                    publisher.inspect_release("github", TAG)
                self.api.json.assert_called_once_with("GET", REPOSITORY)
                self.api.json.reset_mock()

    def test_changed_prerelease_flag_stops_upload_and_finalization(self):
        changed = {**self.github_draft, "prerelease": False}
        self.api.json.side_effect = [[self.github_draft], changed]
        with self.assertRaisesRegex(ValueError, "prerelease state"):
            publisher.publish("github", TAG, (self.archive,))
        self.api.request.assert_not_called()

        staged = publisher.StagedRelease("github", self.api, RELEASES, self.github_draft)
        self.api.json.side_effect = [changed]
        with self.assertRaisesRegex(ValueError, "prerelease state"):
            publisher.complete_release(staged, (self.archive,))
        self.assertTrue(all(call.args[0] == "GET" for call in self.api.json.call_args_list))

        self.api.json.side_effect = [[{**changed, "draft": False}]]
        with self.assertRaisesRegex(ValueError, "prerelease state"):
            publisher.verify_published("github", TAG, self.archive)
        self.api.request.assert_not_called()

    def test_published_response_rechecks_prerelease(self):
        final = {**self.github_draft, "assets": self.github_assets}
        self.api.json.side_effect = [final, {**final, "prerelease": False, "draft": False}]
        staged = publisher.StagedRelease("github", self.api, RELEASES, self.github_draft)
        with self.assertRaisesRegex(ValueError, "prerelease state"):
            publisher.complete_release(staged, (self.archive,))
        self.assertTrue(staged.release["draft"])

    def test_github_creates_a_draft_and_reads_back_the_single_archive(self):
        final = {**self.github_draft, "assets": self.github_assets}
        self.api.json.side_effect = [
            [],
            self.github_draft,
            self.github_draft,
            final,
            final,
            {**final, "draft": False},
        ]
        description = "## Русский\n\nОписание\n\n## English\n\nNotes"
        publisher.publish("github", TAG, (self.archive,), description=description)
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
                        "body": description,
                    },
                ),
                *[call("GET", f"{RELEASES}/1")] * 3,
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
                *[call("GET", f"{RELEASES}/assets/3", accept="application/octet-stream")] * 2,
            ],
            self.api.request.call_args_list,
        )

    def test_github_resumes_a_draft_that_already_has_an_archive(self):
        draft = {**self.github_draft, "assets": self.github_assets}
        published = {**draft, "draft": False}
        self.api.json.side_effect = [[draft], draft, draft, published, [published]]
        for _ in range(2):
            publisher.publish("github", TAG, (self.archive,))
        self.assertEqual(
            [call("GET", f"{RELEASES}/assets/3", accept="application/octet-stream")] * 4,
            self.api.request.call_args_list,
        )
        self.assertEqual(
            [
                call("GET", RELEASE_PAGE),
                *[call("GET", f"{RELEASES}/1")] * 2,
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
                    publisher.publish("github", TAG, (self.archive,))
        self.api.request.assert_not_called()

    def test_github_upload_conflict_is_reconciled_before_publication(self):
        final = {**self.github_draft, "assets": self.github_assets}
        self.api.json.side_effect = [
            [self.github_draft],
            self.github_draft,
            final,
            final,
            final,
            {**final, "draft": False},
        ]
        self.api.request.side_effect = [
            publisher.ApiError("POST", RELEASES, 422),
            *[self.archive.read_bytes()] * 3,
        ]
        publisher.publish("github", TAG, (self.archive,))
        self.assertEqual(
            ["POST", "GET", "GET", "GET"],
            [entry.args[0] for entry in self.api.request.call_args_list],
        )
        self.assertEqual(call("PATCH", f"{RELEASES}/1", {"draft": False}), self.api.json.call_args)

    def test_incomplete_upload_and_publish_responses_reconcile_without_reposting(self):
        final = {**self.github_draft, "assets": self.github_assets}
        published = {**final, "draft": False}
        self.api.json.side_effect = [
            [self.github_draft],
            self.github_draft,
            final,
            final,
            final,
            IncompleteRead(b"partial fixture response"),
            published,
        ]
        self.api.request.side_effect = [
            IncompleteRead(b"partial fixture response"),
            *[self.archive.read_bytes()] * 3,
        ]
        publisher.publish("github", TAG, (self.archive,))
        self.assertEqual(
            ["POST", "GET", "GET", "GET"],
            [entry.args[0] for entry in self.api.request.call_args_list],
        )
        self.assertEqual(1, sum(entry.args[0] == "PATCH" for entry in self.api.json.call_args_list))

    def test_github_replaces_only_a_starter_in_a_draft(self):
        starter = {"id": 9, "name": self.archive.name, "state": "starter", "size": 0}
        draft = {**self.github_draft, "assets": [starter]}
        final = {**draft, "assets": self.github_assets}
        self.api.json.side_effect = [
            [draft],
            draft,
            {**draft, "assets": []},
            final,
            final,
            {**final, "draft": False},
        ]
        publisher.publish("github", TAG, (self.archive,))
        self.assertEqual(call("DELETE", f"{RELEASES}/assets/9"), self.api.request.call_args_list[0])
        self.assertEqual(
            ["DELETE", "POST", "GET", "GET"],
            [entry.args[0] for entry in self.api.request.call_args_list],
        )

    def test_published_github_starter_is_removed_without_touching_existing_archives(self):
        starter = {"id": 9, "name": self.zip.name, "state": "starter", "size": 0}
        published = {**self.github_draft, "draft": False, "assets": [*self.github_assets, starter]}
        final = {**published, "assets": [*self.github_assets, {"id": 5, "name": self.zip.name}]}
        self.api.json.side_effect = [
            [published],
            published,
            {**published, "assets": self.github_assets},
            final,
        ]
        self.api.request.side_effect = [
            self.archive.read_bytes(),
            self.archive.read_bytes(),
            b"",
            self.archive.read_bytes(),
            b"",
            self.archive.read_bytes(),
            self.zip.read_bytes(),
        ]
        publisher.publish("github", TAG, (self.archive, self.zip))
        mutations = [entry for entry in self.api.request.call_args_list if entry.args[0] != "GET"]
        self.assertEqual(call("DELETE", f"{RELEASES}/assets/9"), mutations[0])
        self.assertEqual(self.zip.read_bytes(), mutations[1].kwargs["data"])
        self.assertTrue(all(entry.args[0] == "GET" for entry in self.api.json.call_args_list))

    def test_archive_uploaded_concurrently_after_initial_read_is_not_uploaded_again(self):
        final = {**self.github_draft, "assets": self.github_assets}
        self.api.json.side_effect = [
            [self.github_draft],
            final,
            final,
            final,
            {**final, "draft": False},
        ]
        publisher.publish("github", TAG, (self.archive,))
        self.assertTrue(all(entry.args[0] == "GET" for entry in self.api.request.call_args_list))

    def test_gitverse_completes_an_existing_draft_without_a_second_archive(self):
        draft = {**self.gitverse_draft, "assets": self.gitverse_assets + [{"name": "other.txt"}]}
        published = {**draft, "draft": False}
        self.api.json.side_effect = [draft, draft, draft, published, published]
        for _ in range(2):
            publisher.publish("gitverse", TAG, (self.archive,))
        self.api.upload.assert_not_called()
        self.assertEqual(1, sum(call.args[0] == "PATCH" for call in self.api.json.call_args_list))
        self.assertEqual(
            [call("GET", "/public/api/attachments/4", accept=None)] * 4,
            self.api.request.call_args_list,
        )

    def test_gitverse_creates_a_release_for_the_named_version(self):
        missing = publisher.ApiError(
            "GET", GITVERSE_RELEASE_BY_TAG, 404, "RELEASE_OR_TAG_NOT_FOUND"
        )
        final = {**self.gitverse_draft, "assets": self.gitverse_assets}
        description = "## Русский\n\nОписание\n\n## English\n\nNotes"
        create = call(
            "POST",
            RELEASES,
            {
                "tag_name": TAG,
                "name": TAG,
                "draft": True,
                "prerelease": True,
                "body": description,
            },
        )
        self.api.json.side_effect = [
            missing,
            self.gitverse_draft,
            self.gitverse_draft,
            final,
            final,
            {**final, "draft": False},
        ]
        publisher.publish("gitverse", TAG, (self.archive,), description=description)
        self.assertEqual(
            [
                call("GET", GITVERSE_RELEASE_BY_TAG),
                create,
                *[call("GET", f"{RELEASES}/2")] * 3,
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
        publisher.publish("gitverse", TAG, (self.archive,))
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
            publisher.publish("gitverse", TAG, (self.archive,))

    def test_gitverse_repo_not_found_stops_lookup_and_reports_create_errors(self):
        not_found = publisher.ApiError("GET", GITVERSE_RELEASE_BY_TAG, 404, "REPO_NOT_FOUND")
        self.api.json.side_effect = not_found
        with self.assertRaisesRegex(ValueError, "GET .*HTTP 404, REPO_NOT_FOUND"):
            publisher.publish("gitverse", TAG, (self.archive,))
        self.api.json.assert_called_once_with("GET", GITVERSE_RELEASE_BY_TAG)

        self.api.json.side_effect = [
            publisher.ApiError("GET", GITVERSE_RELEASE_BY_TAG, 404, "RELEASE_OR_TAG_NOT_FOUND"),
            publisher.ApiError("POST", RELEASES, 404, "REPO_NOT_FOUND"),
        ]
        with self.assertRaisesRegex(ValueError, "POST .*HTTP 404, REPO_NOT_FOUND"):
            publisher.publish("gitverse", TAG, (self.archive,))
        self.api.upload.assert_not_called()

    def test_removed_hosts_are_rejected_before_contacting_a_release_host(self):
        for host in ("gitlab", "gitflic"):
            for operation, args in (
                (publisher.preflight, (host, TAG)),
                (publisher.publish, (host, TAG, (self.archive,))),
                (publisher.verify_published, (host, TAG, self.archive)),
            ):
                with (
                    self.subTest(host=host, operation=operation),
                    self.assertRaisesRegex(ValueError, "Unsupported release host"),
                ):
                    operation(*args)
        publisher.Api.assert_not_called()

    def test_authorized_only_release_is_rejected_before_upload(self):
        release = {**self.gitverse_draft, "draft": False, "is_authorized_only": True}
        self.api.json.return_value = release
        with self.assertRaisesRegex(ValueError, "requires authorization"):
            publisher.publish("gitverse", TAG, (self.archive,))
        self.api.upload.assert_not_called()
        self.api.request.assert_not_called()

    def test_conflicting_archives_fail_before_upload(self):
        self.api.json.return_value = [{**self.github_draft, "assets": self.github_assets}]
        self.api.request.return_value = b"another archive"
        with self.assertRaisesRegex(ValueError, "Conflicting release asset"):
            publisher.publish("github", TAG, (self.archive,))
        self.api.request.assert_called_once_with(
            "GET", f"{RELEASES}/assets/3", accept="application/octet-stream"
        )
        self.api.json.assert_called_once_with("GET", RELEASE_PAGE)

    def test_immutable_published_release_refuses_missing_archive(self):
        self.api.json.return_value = [{**self.github_draft, "draft": False, "immutable": True}]
        with self.assertRaisesRegex(ValueError, "immutable release"):
            publisher.publish("github", TAG, (self.archive, self.zip))
        self.api.request.assert_not_called()
        self.api.upload.assert_not_called()

    def test_github_adds_only_missing_zip_to_existing_release(self):
        published = {**self.github_draft, "draft": False, "assets": self.github_assets}
        final = {**published, "assets": [*self.github_assets, {"id": 5, "name": self.zip.name}]}
        self.api.json.side_effect = [[published], published, final, [final]]
        self.api.request.side_effect = [
            self.archive.read_bytes(),
            self.archive.read_bytes(),
            b"uploaded",
            self.archive.read_bytes(),
            self.zip.read_bytes(),
            self.archive.read_bytes(),
            self.zip.read_bytes(),
        ]
        for _ in range(2):
            publisher.publish("github", TAG, (self.archive, self.zip))
        uploads = [entry for entry in self.api.request.call_args_list if entry.args[0] == "POST"]
        self.assertEqual(1, len(uploads))
        self.assertEqual(self.zip.read_bytes(), uploads[0].kwargs["data"])
        self.assertTrue(all(entry.args[0] == "GET" for entry in self.api.json.call_args_list))

    def test_gitverse_adds_only_missing_zip_to_existing_release(self):
        published = {**self.gitverse_draft, "draft": False, "assets": self.gitverse_assets}
        final = {**published, "assets": [*self.gitverse_assets, {"id": 5, "name": self.zip.name}]}
        self.api.json.side_effect = [published, published, final, final]
        self.api.request.side_effect = [
            self.archive.read_bytes(),
            self.archive.read_bytes(),
            self.archive.read_bytes(),
            self.zip.read_bytes(),
            self.archive.read_bytes(),
            self.zip.read_bytes(),
        ]
        for _ in range(2):
            publisher.publish("gitverse", TAG, (self.archive, self.zip))
        self.api.upload.assert_called_once_with(
            f"{RELEASES}/2/assets?name={self.zip.name}", "attachment", self.zip, name=self.zip.name
        )
        self.assertTrue(all(entry.args[0] == "GET" for entry in self.api.json.call_args_list))

    def test_github_verifies_both_archives_before_publishing_new_draft(self):
        final = {
            **self.github_draft,
            "assets": [*self.github_assets, {"id": 5, "name": self.zip.name}],
        }
        partial = {**self.github_draft, "assets": self.github_assets}
        self.api.json.side_effect = [
            [],
            self.github_draft,
            self.github_draft,
            partial,
            final,
            final,
            {**final, "draft": False},
        ]
        self.api.request.side_effect = [
            b"uploaded",
            self.archive.read_bytes(),
            b"uploaded",
            self.archive.read_bytes(),
            self.zip.read_bytes(),
            self.archive.read_bytes(),
            self.zip.read_bytes(),
        ]
        publisher.publish("github", TAG, (self.archive, self.zip))
        self.assertEqual(
            ["POST", "GET", "POST", "GET", "GET", "GET", "GET"],
            [entry.args[0] for entry in self.api.request.call_args_list],
        )
        self.assertEqual(call("PATCH", f"{RELEASES}/1", {"draft": False}), self.api.json.call_args)

    def test_conflicting_existing_zip_stops_before_upload(self):
        published = {
            **self.github_draft,
            "draft": False,
            "assets": [{"id": 5, "name": self.zip.name}],
        }
        self.api.json.return_value = [published]
        self.api.request.return_value = b"different bytes"
        with self.assertRaisesRegex(ValueError, "Conflicting release asset"):
            publisher.publish("github", TAG, (self.archive, self.zip))
        self.api.request.assert_called_once_with(
            "GET", f"{RELEASES}/assets/5", accept="application/octet-stream"
        )

    def test_sibling_archive_conflict_after_initial_read_blocks_upload(self):
        published = {**self.github_draft, "draft": False, "assets": self.github_assets}
        self.api.json.side_effect = [[published], published]
        self.api.request.side_effect = [self.archive.read_bytes(), b"changed archive"]
        with self.assertRaisesRegex(ValueError, "Conflicting release asset"):
            publisher.publish("github", TAG, (self.archive, self.zip))
        self.assertTrue(all(entry.args[0] == "GET" for entry in self.api.request.call_args_list))

    def test_inspection_reports_release_and_starter_state_without_writes(self):
        starter = {"id": 9, "name": self.zip.name, "state": "starter", "size": 0}
        draft = {**self.github_draft, "assets": [*self.github_assets, starter]}
        repo = {"private": False}
        self.api.json.side_effect = [repo, [draft], repo, [{**draft, "draft": False}], repo, []]
        for state in ("draft", "published", "missing"):
            with self.subTest(state=state):
                result = publisher.inspect_release("github", TAG, (self.archive, self.zip))
                self.assertEqual(state, result.state)
                if state != "missing":
                    self.assertEqual((self.zip.name,), result.missing)
                    self.assertEqual((self.zip.name,), result.starters)
                else:
                    self.assertEqual((self.archive.name, self.zip.name), result.missing)
        self.assertTrue(all(entry.args[0] == "GET" for entry in self.api.request.call_args_list))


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
        Path("builds/tmp/tests").mkdir(parents=True, exist_ok=True)
        root = Path(self.enterContext(tempfile.TemporaryDirectory(dir="builds/tmp/tests")))
        file = root / workflow.artifact_name(TAG)
        file.write_bytes(payload)
        gitverse_path = f"{RELEASES}/download/{TAG}/{file.name}"
        release = {
            "tag_name": TAG,
            "id": 2,
            "draft": False,
            "prerelease": True,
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
                publisher.verify_published(host, TAG, file)
                requests = [operation.args[0] for operation in self.opener.open.call_args_list]
                self.assertEqual(["GET", "GET"], [request.get_method() for request in requests])
                download = requests[-1]
                self.assertEqual(url, download.full_url)
                self.assertEqual(accept, download.get_header("Accept"))
                self.assertEqual("Bearer fixture-token", download.get_header("Authorization"))

                self.opener.open.side_effect = [
                    io.BytesIO(json.dumps(metadata).encode()),
                    io.BytesIO(b"different asset"),
                ]
                with self.assertRaisesRegex(ValueError, "Conflicting release asset"):
                    publisher.verify_published(host, TAG, file)

    def test_gitverse_preflight_reads_repository_and_release_by_tag(self):
        release = {"tag_name": TAG, "id": 2, "draft": False, "prerelease": True}
        self.opener.open.side_effect = [
            io.BytesIO(b'{"full_name":"org/repo","private":false}'),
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
        self.opener.open.side_effect = [io.BytesIO(b'{"private":false}'), error]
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
                responses = [] if route == REPOSITORY else [io.BytesIO(b'{"private":false}')]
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

    def test_github_preflight_only_reads_repository_and_release_list(self):
        self.opener.open.side_effect = [io.BytesIO(b'{"private":false}'), io.BytesIO(b"[]")]
        publisher.preflight("github", TAG)
        requests = [operation.args[0] for operation in self.opener.open.call_args_list]
        self.assertEqual(
            [f"https://api.github.com{path}" for path in (REPOSITORY, RELEASE_PAGE)],
            [request.full_url for request in requests],
        )
        for request in requests:
            self.assertEqual("GET", request.get_method())
            self.assertEqual("Bearer fixture-token", request.get_header("Authorization"))

    def test_gitverse_upload_sends_the_documented_multipart_field(self):
        Path("builds/tmp/tests").mkdir(parents=True, exist_ok=True)
        root = Path(self.enterContext(tempfile.TemporaryDirectory(dir="builds/tmp/tests")))
        file = root / workflow.artifact_name(TAG)
        file.write_bytes(b"fixture archive")
        api, repository = publisher.release_api("gitverse")
        self.opener.open.return_value = io.BytesIO(b"{}")
        publisher.upload_asset(api, False, f"{repository}/releases/2/assets", file.name, file)
        request = self.opener.open.call_args.args[0]
        self.assertEqual("POST", request.get_method())
        self.assertEqual("Bearer fixture-token", request.get_header("Authorization"))
        boundary = request.get_header("Content-type").split("boundary=", 1)[1]
        self.assertIn(f'name="attachment"; filename="{file.name}"'.encode(), request.data)
        self.assertTrue(request.data.endswith(f"\r\n--{boundary}--\r\n".encode()))
        self.assertIn(file.read_bytes(), request.data)

    def test_invalid_token_does_not_reach_transport_or_appear_in_error(self):
        with (
            patch.dict(os.environ, {"GITVERSE_API_TOKEN": "fixture\nsecret"}),
            self.assertRaisesRegex(ValueError, "credential contains invalid characters") as failure,
        ):
            publisher.preflight("gitverse", TAG)
        self.opener.open.assert_not_called()
        self.assertNotIn("fixture", str(failure.exception))


if __name__ == "__main__":
    unittest.main()
