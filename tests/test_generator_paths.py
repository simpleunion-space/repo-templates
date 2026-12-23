"""Exercise filesystem validation for generation and named component publication."""

import errno
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath
from unittest import mock

from tools.generators import generate_repository, named, release
from tools.scripts import template_paths, verify_template

ROOT = Path(__file__).resolve().parents[1] / ".tmp"


class PublicationTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt" or sys.platform == "linux", "sharing-error retry")
    def test_publication_retries_transient_sharing_error(self):
        error = PermissionError(errno.EACCES, "temporary sharing error")
        if os.name == "nt":
            error.winerror = 5
        operation = mock.Mock(side_effect=[error, None])
        with (
            tempfile.TemporaryDirectory(dir=ROOT) as temp,
            mock.patch.object(release.time, "sleep"),
        ):
            directory = Path(temp)
            release.retry_rename(operation, directory / "source", directory / "destination")
        self.assertEqual(2, operation.call_count)

    def test_competing_publishers_leave_exactly_one_complete_tree(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temp:
            root = Path(temp)
            destination = root / "destination"
            destination.mkdir()
            stages = [root / "first", root / "second"]
            for stage in stages:
                stage.mkdir()
                (stage / "README.md").write_text(stage.name, encoding="utf-8")
                (stage / stage.name).touch()
            with ThreadPoolExecutor(max_workers=2) as pool:
                operations = [pool.submit(release.publish, stage, destination) for stage in stages]
                self.assertEqual(1, sum(op.exception() is None for op in operations))
            winner = (destination / "README.md").read_text(encoding="utf-8")
            self.assertEqual({"README.md", winner}, {path.name for path in destination.iterdir()})

    def test_publish_failure_leaves_precreated_destination_empty_for_retry(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temp:
            root = Path(temp)
            staged = root / "staged"
            destination = root / "destination"
            staged.mkdir()
            destination.mkdir()
            (staged / "complete").touch()
            operation = "rename" if release.os.name == "nt" else "replace"
            with (
                mock.patch.object(release.os, operation, side_effect=OSError("interrupted")),
                self.assertRaisesRegex(OSError, "interrupted"),
            ):
                release.publish(staged, destination)
            self.assertEqual([], list(destination.iterdir()))
            release.publish(staged, destination)
            self.assertTrue((destination / "complete").is_file())


class TaggedRenderingTests(unittest.TestCase):
    @staticmethod
    def archive(version):
        payload = io.BytesIO()
        with tarfile.open(fileobj=payload, mode="w") as archive:
            for name, contents in (
                ("catalog/VERSION", f"{version}\n".encode()),
                ("catalog/tools/generators/generate_repository.py", b"fixture"),
            ):
                entry = tarfile.TarInfo(name)
                entry.size = len(contents)
                archive.addfile(entry, io.BytesIO(contents))
        return payload.getvalue()

    def test_legacy_replay_uses_utf8_and_retries_only_in_fresh_staging(self):
        attempts = []

        def replay(args, **options):
            staged = Path(args[-1])
            self.assertEqual("utf-8", options["env"]["PYTHONIOENCODING"])
            self.assertEqual("utf-8", options["encoding"])
            self.assertFalse(staged.exists())
            staged.mkdir()
            attempts.append(staged.parent)
            if len(attempts) == 1:
                (staged / "interrupted").touch()
                diagnostic = f"[WinError 5] Доступ временно закрыт: '{staged}' -> '{staged}'"
                return subprocess.CompletedProcess(args, 2, "", diagnostic)
            (staged / "templates.json").write_text(
                '{"templates":[{"version":"1.0.6"}]}', encoding="utf-8"
            )
            return subprocess.CompletedProcess(args, 0, "", "")

        with tempfile.TemporaryDirectory(dir=ROOT) as temp:
            scratch = Path(temp)
            output = scratch / "target"
            with mock.patch.object(release.subprocess, "run", side_effect=replay):
                result = release.render("1.0.6", self.archive("1.0.6"), scratch, output, [])
            self.assertEqual(2, len(set(attempts)))
            self.assertEqual("release", result["source"])
            self.assertFalse((output / "interrupted").exists())

    def test_inconsistent_tagged_version_is_rejected_before_render(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temp:
            scratch = Path(temp)
            with self.assertRaisesRegex(ValueError, "VERSION in tag v1.0.3 does not match"):
                release.render("1.0.3", self.archive("1.0.2"), scratch, scratch / "target", [])
            self.assertFalse((scratch / "target").exists())


class StrictFilesystemTests(unittest.TestCase):
    def test_expands_makefiles_and_rejects_remaining_tokens_before_publication(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temp:
            root = Path(temp)
            catalog = root / "catalog"
            base = catalog / "src/base-tmpl"
            shutil.copytree(ROOT.parent / "src/base-tmpl", base)
            (catalog / "VERSION").write_text("1.0.0\n", encoding="utf-8")
            for name in ("make/extra.mk", "src/Makefile"):
                (base / name).write_text("PROJECT := {{PRJ_NAME}}\n", encoding="utf-8")
            target = root / "project"
            with mock.patch.object(generate_repository, "CATALOG", catalog):
                generate_repository.main(["--name", "Demo", "--destination", str(target)])
                for name in ("make/extra.mk", "src/Makefile"):
                    self.assertEqual(
                        "PROJECT := Demo\n", (target / name).read_text(encoding="utf-8")
                    )
                (base / "src/settings.conf").write_text("{{PRJ_NAME}}\n", encoding="utf-8")
                rejected = root / "rejected"
                with (
                    mock.patch.object(sys, "stderr", new_callable=io.StringIO) as diagnostics,
                    self.assertRaises(SystemExit),
                ):
                    generate_repository.main(["--name", "Demo", "--destination", str(rejected)])
                self.assertIn("src/settings.conf", diagnostics.getvalue())
                self.assertFalse(rejected.exists())

    def test_token_scan_skips_outputs_at_root_and_reads_nested_sources(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temp:
            root = Path(temp)
            sources = [
                "docs/guide/reports/example.md",
                "docs/guide/bin/example.md",
                "src/source/artifacts/example.py",
            ]
            for path in [*sources, "builds/project/file.txt", "reports/project/report.md"]:
                file = root / path
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text("{{PRJ_NAME}}\n", encoding="utf-8")
            self.assertCountEqual(sources, verify_template.unresolved_paths(root, catalog=False))

    def test_overlay_excludes_local_state_and_renders_the_env_example(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temp:
            overlay = Path(temp) / "overlay"
            output = Path(temp) / "generated"
            output.mkdir()
            for name in (
                ".env",
                "nested/.ENV.local",
                "nested/.env.example",
                "nested/.env.hidden/data.txt",
                "nested/.env-local",
                "nested/.envrc",
                "nested/.envProduction",
                "nested/.aws/credentials",
                "nested/.ssh/id_ed25519",
                "nested/.ssh/id_ed25519.pub",
                "nested/.npmrc",
                "nested/sdk.jks",
                "nested/sdk.keystore",
                "docs/bin/guide.md",
                "docs/obj/index.md",
                "docs/builds/how-to.md",
                "src/Component/bin/local.txt",
                "nested/activation.UlF",
                "nested/private.Key",
                "nested/.tmp/data.txt",
                "nested/source.py",
            ):
                path = overlay / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("{{PRJ_NAME}}\n", encoding="utf-8")
            generate_repository.copy_overlay(overlay, output, profile="net-library")
            generate_repository.expand_tree(output, {"PRJ_NAME": "Demo"})
            files = sorted(
                path.relative_to(output).as_posix() for path in output.rglob("*") if path.is_file()
            )
            self.assertEqual(
                [
                    "docs/bin/guide.md",
                    "docs/builds/how-to.md",
                    "docs/obj/index.md",
                    "nested/.env.example",
                    "nested/.ssh/id_ed25519.pub",
                    "nested/source.py",
                ],
                files,
            )
            self.assertEqual("Demo\n", (output / "nested/.env.example").read_text(encoding="utf-8"))

    def test_secrets_and_generated_outputs_are_scoped_by_path(self):
        for path in (
            ".env-local",
            "docs/.envrc",
            "docs/.envProduction",
            "nested/.netrc",
            "nested/.aws/credentials",
            "nested/.ssh/id_rsa",
            "nested/signing.keystore",
        ):
            with self.subTest(path=path):
                self.assertTrue(template_paths.local_path(PurePosixPath(path)))
        for path in ("docs/.env.example", "docs/.aws/config", "docs/.ssh/id_rsa.pub"):
            self.assertFalse(template_paths.local_path(PurePosixPath(path)))
        for path in (
            "src/Example/bin/local.txt",
            "tests/Example/obj/local.txt",
            "reports/output.md",
        ):
            self.assertTrue(template_paths.profile_output_path(PurePosixPath(path), "net"))
        for path in ("docs/bin/guide.md", "src/Example/Data/bin/guide.md", "docs/reports/guide.md"):
            self.assertFalse(template_paths.profile_output_path(PurePosixPath(path), "net"))

    def test_replay_does_not_forward_known_credentials(self):
        names = {
            "UNITY_SERVICE_ACCOUNT_ID",
            "UNITY_SERVICE_ACCOUNT_SECRET",
            "GITHUB_TOKEN",
            "REPO_RELEASE_TOKEN",
            "GITHUB_API_TOKEN",
            "GITVERSE_API_TOKEN",
            "MAKEFLAGS",
            "MAKEOVERRIDES",
            "GIT_CONFIG_COUNT",
        }
        with mock.patch.dict(os.environ, dict.fromkeys(names, "fixture")):
            self.assertFalse(names & release.child_environment().keys())

    def test_generation_rejects_an_incomplete_contract_before_writing_receipt(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temp:
            catalog = Path(temp) / "catalog"
            source = ROOT.parent / "src/base-tmpl"
            base = catalog / "src/base-tmpl"
            shutil.copytree(source, base)
            (catalog / "VERSION").write_text("1.1.2\n", encoding="utf-8")
            manifest = base / ".template/template.json"
            payload = json.loads(manifest.read_text(encoding="utf-8"))
            payload["pathRequirements"] = [
                row for row in payload["pathRequirements"] if row["path"] != "docs"
            ]
            manifest.write_text(json.dumps(payload), encoding="utf-8")
            destination = Path(temp) / "staged"
            with self.assertRaisesRegex(ValueError, "Missing required base path requirement: docs"):
                generate_repository.build_tree(
                    catalog, ["base"], "Demo", destination, generate_repository.DEFAULT_VERSIONS
                )
            self.assertFalse((destination / "templates.json").exists())

    def test_template_contract_refuses_required_links_inside_the_project(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temp:
            root = Path(temp)
            real = root / "real.txt"
            real.touch()
            try:
                (root / "link.txt").symlink_to(real)
            except OSError:
                self.skipTest("This filesystem cannot create a test symlink.")
            with self.assertRaisesRegex(ValueError, "Link or reparse point"):
                verify_template.validate_requirements(
                    root, [{"path": "link.txt", "kind": "file", "status": "required"}]
                )

    def test_long_path_file_is_included_and_readable(self):
        with tempfile.TemporaryDirectory(dir=ROOT, ignore_cleanup_errors=True) as temp:
            root = named.filesystem_path(temp)
            folder = root
            while len(str(folder)) < 285:
                folder /= "segment_1234567890"
            folder.mkdir(parents=True)
            expected = folder / "input.txt"
            expected.write_bytes(b"complete")
            entries = named.strict_entries(root)
            self.assertIn(expected, entries)
            self.assertEqual(expected.read_bytes(), b"complete")

    def test_directory_read_error_is_not_suppressed(self):
        root = named.filesystem_path(ROOT)
        with mock.patch.object(named.os, "scandir", side_effect=PermissionError("denied")):  # noqa: SIM117
            with self.assertRaisesRegex(PermissionError, "denied"):
                named.strict_entries(root)

    def test_entry_stat_error_is_not_suppressed(self):
        root = named.filesystem_path(ROOT)

        class BrokenEntry:
            path = str(root / "unreadable")

            def stat(self, **kwargs):
                raise PermissionError("stat denied")

        class Entries:
            def __enter__(self):
                return iter([BrokenEntry()])

            def __exit__(self, *args):
                return False

        with mock.patch.object(named.os, "scandir", return_value=Entries()):  # noqa: SIM117
            with self.assertRaisesRegex(PermissionError, "stat denied"):
                named.strict_entries(root)


if __name__ == "__main__":
    unittest.main(verbosity=2)
