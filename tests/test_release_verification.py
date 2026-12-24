"""Exercise read-only release verification, Pages and notes without publication."""

import io
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

from tools.release import release_pages as pages
from tools.release import release_publish as publication
from tools.release import release_verify as verification
from tools.release import release_workflow as workflow

ROOT = Path(__file__).resolve().parents[1]
TAG = "v1.1.3"
VERSION = TAG[1:]
BASE = "https://org.github.io/repo/"


def site_files(version=VERSION):
    result = {}
    for path, lang in pages.PAGES.items():
        if lang:
            heading = version if path.startswith("changelog") else path
            result[path] = (
                f'<html lang="{lang}"><select id="site-theme">'
                '<option value="system"></option><option value="light"></option>'
                '<option value="dark"></option></select>'
                f"<main><h1>{heading}</h1><h2>{version}</h2><p>Fixture text</p>"
                "</main></html>"
            ).encode()
        else:
            result[path] = b"Fixture resource\n"
    return result


class PublishedSiteTests(unittest.TestCase):
    def test_exact_site_or_tagged_headings_with_no_local_build(self):
        files = site_files()
        self.assertEqual(
            VERSION, pages.validate_live_site(files, VERSION, BASE, expected_site=files).version
        )
        source = {}
        for path, lang in pages.PAGES.items():
            if lang:
                heading = VERSION if path.startswith("changelog") else path
                source[pages.documentation_source(path)] = f"# {heading}\n\n## {VERSION}\n".encode()
            else:
                source[pages.documentation_source(path)] = files[path]
        self.assertEqual(
            VERSION,
            pages.validate_live_site(files, VERSION, BASE, read_source=source.__getitem__).version,
        )

        changed = dict(files)
        changed["architecture/index.html"] = changed["architecture/index.html"].replace(
            b"Fixture text", b"Different content"
        )
        with self.assertRaisesRegex(ValueError, "text differs"):
            pages.validate_live_site(changed, VERSION, BASE, expected_site=files)
        changed["architecture/index.html"] = changed["architecture/index.html"].replace(
            b"architecture/index.html", b"Unexpected heading"
        )
        with self.assertRaisesRegex(ValueError, "headings differ"):
            pages.validate_live_site(changed, VERSION, BASE, read_source=source.__getitem__)

    def test_error_page_stale_version_and_bad_absolute_link_are_rejected(self):
        files = site_files()
        files["tools/index.html"] = b"<html><main>Page not found</main></html>"
        with self.assertRaisesRegex(ValueError, "Unexpected public documentation page"):
            pages.validate_live_site(files, VERSION, BASE)
        with self.assertRaisesRegex(ValueError, "Pages version"):
            pages.validate_live_site(site_files("1.1.2"), VERSION, BASE)
        self.assertTrue(pages.validate_live_site(site_files("1.1.4-alpha.1"), VERSION, BASE).newer)
        self.assertFalse(pages.validate_live_site(site_files(), VERSION, BASE).newer)
        files = site_files()
        files["index.html"] += b'<a href="https://org.github.io/repo/tools/#missing">link</a>'
        with self.assertRaisesRegex(ValueError, "Missing static site anchor"):
            pages.validate_live_site(files, VERSION, BASE)

    def test_both_hosts_cannot_replace_the_same_prose_without_a_local_site(self):
        files = site_files()
        source = {}
        for path, lang in pages.PAGES.items():
            if lang:
                heading = VERSION if path.startswith("changelog") else path
                source[pages.documentation_source(path)] = (
                    f"---\ntitle: Source fixture\n---\n# {heading}\n## {VERSION}\n\n"
                    "Fixture text\n```\nOmitted example\n```\n"
                ).encode()
            else:
                source[pages.documentation_source(path)] = files[path]
        pages.validate_live_site(files, VERSION, BASE, read_source=source.__getitem__)
        files["architecture/index.html"] = files["architecture/index.html"].replace(
            b"Fixture text", b"Unexpected body"
        )
        with self.assertRaisesRegex(ValueError, "text differs from tag"):
            pages.validate_live_site(files, VERSION, BASE, read_source=source.__getitem__)

    def test_pending_pages_are_read_twice(self):
        with (
            patch.object(
                pages, "fetch_page", side_effect=lambda _, path: site_files()[path]
            ) as fetch,
            patch.object(
                pages,
                "validate_live_site",
                side_effect=[ValueError("pending"), pages.LiveSite(VERSION, {}, False)],
            ),
            patch.object(pages, "sleep") as wait,
        ):
            _, site = pages.read_public_site(BASE, VERSION)
        self.assertEqual(VERSION, site.version)
        self.assertEqual(2 * len(pages.PAGES), fetch.call_count)
        wait.assert_called_once()


class PortableArchiveTests(unittest.TestCase):
    def setUp(self):
        scratch = ROOT / "builds/tmp/tests"
        scratch.mkdir(parents=True, exist_ok=True)
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=scratch)))
        self.payload = self.root / workflow.artifact_name(TAG)
        self.prefix = self.payload.name.removesuffix(".tar.gz")

    def build_tar(self, *, archive_format=4, executable=0o755, plain=0o644, mode="w:gz"):
        output = io.BytesIO()
        with tarfile.open(fileobj=output, mode=mode) as package:
            for name, rights, data in (
                ("VERSION", plain, VERSION.encode()),
                (workflow.ARCHIVE_FORMAT_FILE, plain, str(archive_format).encode()),
                ("tools/run", executable, b"example"),
            ):
                member = tarfile.TarInfo(f"{self.prefix}/{name}")
                member.mode = rights
                member.size = len(data)
                package.addfile(member, io.BytesIO(data))
        return output.getvalue()

    def test_tar_keeps_the_executable_bit_of_the_selected_source(self):
        source = self.build_tar(mode="w:", executable=0o775, plain=0o664)
        with (
            patch.object(workflow, "git", return_value=source),
            patch.object(workflow, "archive_format", return_value=4),
            patch.object(
                workflow,
                "public_paths",
                return_value={"VERSION", workflow.ARCHIVE_FORMAT_FILE, "tools/run"},
            ),
        ):
            self.payload.write_bytes(self.build_tar())
            workflow.verify_prepared_archive(self.root, TAG, "HEAD", self.payload)
            for mode in (0o644, 0o777, 0o4755):
                with (
                    self.subTest(mode=mode),
                    self.assertRaisesRegex(ValueError, "contents differ|permissions"),
                ):
                    self.payload.write_bytes(self.build_tar(executable=mode))
                    workflow.verify_prepared_archive(self.root, TAG, "HEAD", self.payload)

    def test_zip_permissions_enforced_for_format_four_without_rewriting_history(self):
        for fmt in (1, 2, 3, 4):
            with self.subTest(archive_format=fmt):
                self.payload.write_bytes(self.build_tar(archive_format=fmt))
                original = workflow.create_release_zip(self.payload)
                workflow.verify_release_zip(self.payload, original)
                output = io.BytesIO()
                with (
                    zipfile.ZipFile(io.BytesIO(original)) as source,
                    zipfile.ZipFile(output, "w") as modified,
                ):
                    for entry in source.infolist():
                        if entry.filename.endswith("/tools/run"):
                            entry.external_attr = 0o100644 << 16
                        modified.writestr(entry, source.read(entry))
                if fmt == 4:
                    with self.assertRaisesRegex(ValueError, "ZIP contents differ"):
                        workflow.verify_release_zip(self.payload, output.getvalue())
                else:
                    workflow.verify_release_zip(self.payload, output.getvalue())


class ReleaseDescriptionTests(unittest.TestCase):
    def test_notes_are_selected_from_the_named_sections(self):
        russian = (
            "# История\n\n## 1.1.4\n\n- Будущее\n\n## 1.1.3\n\n- Выпуск\n\n## 1.1.2\n\n- Старое\n"
        )
        english = "# Changelog\n\n## 1.1.3\n\n- Release\n"
        with patch.object(
            publication,
            "git",
            side_effect=[b"CHANGELOG.md\nCHANGELOG_EN.md\n", russian.encode(), english.encode()],
        ):
            body = publication.release_description(ROOT, "refs/tags/v1.1.3", TAG)
        self.assertEqual("## Русский\n\n- Выпуск\n\n## English\n\n- Release", body)

    def test_historical_description_and_incomplete_changelog(self):
        with patch.object(publication, "git", return_value=b""):
            self.assertEqual(
                "## Русский\n\nВыпуск v1.0.0.\n\n## English\n\nRelease v1.0.0.",
                publication.release_description(ROOT, "refs/tags/v1.0.0", "v1.0.0"),
            )
        with (
            patch.object(publication, "git", return_value=b"CHANGELOG.md\n"),
            self.assertRaisesRegex(ValueError, "Both changelogs"),
        ):
            publication.release_description(ROOT, f"refs/tags/{TAG}", TAG)


class PublishedReleaseTests(unittest.TestCase):
    def setUp(self):
        (ROOT / "builds/tmp/tests").mkdir(parents=True, exist_ok=True)
        self.root = Path(
            self.enterContext(tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests"))
        )
        self.tar_name, self.zip_name = workflow.archive_names(TAG)
        tar_path = self.root / self.tar_name
        with tarfile.open(tar_path, "w:gz") as archive:
            member = tarfile.TarInfo(self.tar_name.removesuffix(".tar.gz") + "/VERSION")
            contents = VERSION.encode()
            member.size = len(contents)
            archive.addfile(member, io.BytesIO(contents))
        self.tar = tar_path.read_bytes()
        self.zip = workflow.create_release_zip(tar_path)
        self.apis = {host: Mock() for host in ("github", "gitverse")}
        for host, api in self.apis.items():
            release = {
                "id": 1,
                "tag_name": TAG,
                "draft": False,
                "prerelease": False,
                "assets": [{"id": 2, "name": self.tar_name}, {"id": 3, "name": self.zip_name}],
            }
            api.json.side_effect = [{"private": False}, [release] if host == "github" else release]
            api.request.side_effect = [self.tar, self.zip]
        self.enterContext(patch.object(workflow, "source", return_value=f"refs/tags/{TAG}"))
        snapshot = io.BytesIO()
        with tarfile.open(fileobj=snapshot, mode="w") as package:
            member = tarfile.TarInfo("docs/index.md")
            contents = b"Tagged input"
            member.size = len(contents)
            package.addfile(member, io.BytesIO(contents))
        self.git = self.enterContext(
            patch.object(workflow, "git", return_value=snapshot.getvalue())
        )
        self.compose = self.enterContext(
            patch.object(verification, "run_command", side_effect=self.render_fixture)
        )
        self.tagged_archive = self.enterContext(patch.object(workflow, "verify_prepared_archive"))
        self.remote_tag = self.enterContext(patch.object(workflow, "verify_remote_tag"))
        self.enterContext(
            patch.object(verification, "repository_for_remote", return_value="org/repo")
        )
        self.enterContext(
            patch.object(
                publication,
                "release_api",
                side_effect=lambda host: (self.apis[host], "/repos/org/repo"),
            )
        )
        self.site = self.enterContext(
            patch.object(
                pages,
                "read_public_site",
                return_value=(
                    site_files(),
                    pages.LiveSite(VERSION, {"index.html": "fixture"}, False),
                ),
            )
        )
        self.site.side_effect = self.current_site
        self.environment = {
            "GITHUB_API_TOKEN": "fixture-github",
            "GITVERSE_API_TOKEN": "fixture-gitverse",
        }

    def report(self):
        report = self.root / "reports/release-verify.md"
        return report.read_text(encoding="utf-8")

    def current_site(self, url, version, *, load_reference):
        load_reference()
        return self.site.return_value

    def test_no_local_bundle_verifies_both_hosts_and_sites_using_only_get(self):
        self.assertFalse((self.root / "builds/release").exists())
        self.assertEqual(0, verification.verify_release(self.root, TAG, self.environment))
        self.assertEqual(2, self.tagged_archive.call_count)
        self.assertEqual(2, self.remote_tag.call_count)
        self.assertEqual(2, self.site.call_count)
        for api in self.apis.values():
            self.assertTrue(all(call.args[0] == "GET" for call in api.json.call_args_list))
            self.assertTrue(all(call.args[0] == "GET" for call in api.request.call_args_list))
        report = self.report()
        self.assertIn("Status: **PASS**", report)
        self.assertIn("Byte-for-byte identical", report)
        self.assertIn("complete visible text compared with site built from tag", report)
        self.assertNotIn("fixture-github", report)

    def render_fixture(self, args, *, cwd, env, check):
        if "run" not in args:
            return
        self.assertEqual(self.root, cwd)
        self.assertTrue(check)
        self.assertEqual(args[-1], "pages")
        self.assertEqual("1", env["COMPOSE_DISABLE_ENV_FILE"])
        self.assertTrue(self.environment.keys().isdisjoint(env))
        docs = Path(env["TEMPLATE_PAGES_SOURCE"])
        output = Path(env["TEMPLATE_PAGES_DESTINATION"])
        self.assertEqual(b"Tagged input", (docs / "index.md").read_bytes())
        self.assertEqual(docs.parent, output.parent)
        self.assertIn(self.root / "builds/tmp", docs.parents)
        self.assertEqual([], list(output.iterdir()))
        workflow.write_tree(output, site_files())

    def test_tagged_docs_render_once_and_do_not_replace_the_local_site(self):
        (self.root / "docs").mkdir()
        (self.root / "docs/index.md").write_bytes(b"Uncommitted source")
        workflow.write_tree(self.root / "builds/site", {"index.html": b"Local build"})
        self.assertEqual(0, verification.verify_release(self.root, TAG, self.environment))
        self.git.assert_any_call(
            self.root, "archive", "--format=tar", f"refs/tags/{TAG}", "--", "docs"
        )
        self.assertEqual(1, sum(call.args[1] == "archive" for call in self.git.call_args_list))
        self.assertEqual(2, self.compose.call_count)
        build, cleanup = self.compose.call_args_list
        self.assertIn("run", build.args[0])
        self.assertIn("down", cleanup.args[0])
        self.assertEqual(build.args[0][:6], cleanup.args[0][:6])
        self.assertFalse(Path(build.kwargs["env"]["TEMPLATE_PAGES_SOURCE"]).exists())
        self.assertEqual(2, self.site.call_count)
        first, second = self.site.call_args_list
        self.assertIs(first.kwargs["load_reference"], second.kwargs["load_reference"])
        rendered, read_source = first.kwargs["load_reference"]()
        self.assertEqual(site_files()["index.html"], rendered["index.html"])
        self.assertEqual(b"Tagged input", read_source("docs/index.md"))
        self.assertEqual(b"Uncommitted source", (self.root / "docs/index.md").read_bytes())
        self.assertEqual(b"Local build", (self.root / "builds/site/index.html").read_bytes())

    def test_reference_build_failure_stops_comparison_but_preserves_archive_results(self):
        self.compose.side_effect = [OSError("Jekyll unavailable"), None]
        self.assertEqual(1, verification.verify_release(self.root, TAG, self.environment))
        self.assertIn("down", self.compose.call_args.args[0])
        source = self.compose.call_args.kwargs["env"]["TEMPLATE_PAGES_SOURCE"]
        self.assertFalse(Path(source).exists())
        self.assertEqual(2, self.compose.call_count)
        self.assertIn("| Build Pages from tag | FAIL |", self.report())
        for host in self.apis:
            self.assertIn(f"| {host} release | PASS |", self.report())

    def test_invalid_archive_cannot_escape_the_tagged_docs_directory(self):
        malicious = io.BytesIO()
        with tarfile.open(fileobj=malicious, mode="w") as archive:
            link = tarfile.TarInfo("docs/linked")
            link.type = tarfile.SYMTYPE
            link.linkname = "../.env"
            archive.addfile(link)
        self.git.return_value = malicious.getvalue()
        self.assertEqual(1, verification.verify_release(self.root, TAG, self.environment))
        self.compose.assert_not_called()
        self.assertIn("| Build Pages from tag | FAIL |", self.report())

    def test_checked_archives_supply_the_local_reference_without_restoring_a_copy(self):
        reviewed = {self.tar_name: self.tar, self.zip_name: self.zip}
        with patch.object(workflow, "reviewed_reference", return_value=reviewed) as reference:
            self.assertEqual(0, verification.verify_release(self.root, TAG, self.environment))
            reference.assert_called_once_with(self.root, TAG)
        self.assertFalse((self.root / "builds/release").exists())
        self.assertIn(f"| github {self.tar_name} vs local | PASS |", self.report())
        self.assertIn(f"| gitverse {self.zip_name} vs local | PASS |", self.report())

    def test_identical_distortion_on_both_hosts_is_detected_by_tagged_build(self):
        changed = site_files()
        changed["index.html"] = changed["index.html"].replace(b"Fixture text", b"Altered text")
        self.site.side_effect = lambda url, version, **settings: (
            changed,
            pages.validate_live_site(changed, version, url, **settings),
        )
        self.assertEqual(1, verification.verify_release(self.root, TAG, self.environment))
        report = self.report()
        for host in self.apis:
            self.assertIn(f"| {host} Pages | FAIL |", report)
        self.assertIn("text differs from review", report)

    def test_page_failure_keeps_successful_release_checks_and_fails_overall(self):
        self.site.side_effect = [ValueError("Unexpected page"), self.site.return_value]
        self.assertEqual(1, verification.verify_release(self.root, TAG, self.environment))
        report = self.report()
        self.assertIn("| github release | PASS |", report)
        self.assertIn("| gitverse release | PASS |", report)
        self.assertIn("| github Pages | FAIL |", report)
        self.assertIn("| gitverse Pages | PASS |", report)

    def test_missing_one_credential_does_not_prevent_other_host_or_pages(self):
        self.environment.pop("GITHUB_API_TOKEN")
        self.assertEqual(1, verification.verify_release(self.root, TAG, self.environment))
        self.assertEqual(2, self.site.call_count)
        report = self.report()
        self.assertIn("| github release API checks | FAIL |", report)
        self.assertIn("| gitverse release | PASS |", report)

    def test_differing_remote_archives_and_nonpublic_release_fail(self):
        self.apis["github"].json.side_effect = [{"private": True}]
        self.apis["gitverse"].request.side_effect = [self.tar, b"corrupt ZIP"]
        self.assertEqual(1, verification.verify_release(self.root, TAG, self.environment))
        report = self.report()
        self.assertIn("| github release | FAIL |", report)
        self.assertIn("| gitverse ZIP tree | FAIL |", report)
        self.assertIn(f"| Cross-platform {self.zip_name} | FAIL |", report)

    def test_identical_contents_but_different_tar_bytes_fail_cross_platform_check(self):
        changed = bytearray(self.tar)
        changed[4] ^= 1  # Меняем время Gzip, сохраняя исходные файлы.
        self.apis["gitverse"].request.side_effect = [bytes(changed), self.zip]
        self.assertEqual(1, verification.verify_release(self.root, TAG, self.environment))
        report = self.report()
        self.assertIn("| gitverse ZIP tree | PASS |", report)
        self.assertIn(f"| Cross-platform {self.tar_name} | FAIL |", report)
        self.assertIn(f"| Cross-platform {self.zip_name} | PASS |", report)

    def test_different_local_archive_is_reported_without_hiding_remote_checks(self):
        local = workflow.output_path(self.root, TAG)
        local.mkdir(parents=True)
        (local / self.tar_name).write_bytes(b"incorrect local bytes")
        self.assertEqual(1, verification.verify_release(self.root, TAG, self.environment))
        report = self.report()
        self.assertIn("| Local review | FAIL |", report)
        self.assertIn(f"| Cross-platform {self.tar_name} | PASS |", report)

    def test_one_host_can_differ_from_local_despite_a_successful_tag_check(self):
        changed = bytearray(self.tar)
        changed[4] ^= 1
        self.apis["github"].request.side_effect = [bytes(changed), self.zip]
        archives = {self.tar_name: self.tar, self.zip_name: self.zip}
        with patch.object(workflow, "reviewed_reference", return_value=archives):
            self.assertEqual(1, verification.verify_release(self.root, TAG, self.environment))
        self.assertIn(f"| github {self.tar_name} vs local | FAIL |", self.report())
        self.assertIn(f"| gitverse {self.tar_name} vs local | PASS |", self.report())

    def test_newer_pages_have_independent_skip_status(self):
        self.site.side_effect = None
        self.site.return_value = (
            site_files("1.1.4"),
            pages.LiveSite("1.1.4", {"index.html": "fixture"}, True),
        )
        self.assertEqual(0, verification.verify_release(self.root, TAG, self.environment))
        report = self.report()
        self.assertIn("| github Pages | SKIP |", report)
        self.assertIn("| gitverse Pages | SKIP |", report)
        self.compose.assert_not_called()
        self.assertFalse(any(call.args[1] == "archive" for call in self.git.call_args_list))


if __name__ == "__main__":
    unittest.main()
