import errno
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import unittest
from contextlib import redirect_stderr
from functools import partial
from html.parser import HTMLParser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch
from urllib.parse import unquote, urljoin, urlsplit

from tools import build_catalog as catalog_builder
from tools.build_catalog import (
    ARCHIVE_NAME,
    ARCHIVE_ROOT,
    ARTIFACT_TYPE,
    MANIFEST_NAME,
    MANIFEST_SCHEMA_VERSION,
    PROFILES,
    build_catalog_assets,
)
from tools.scripts import build as catalog_build
from tools.scripts import build_output
from tools.scripts.build_output import staged_build, staged_outputs

ROOT = Path(__file__).resolve().parents[1]


class PageLinks(HTMLParser):
    def __init__(self, path):
        super().__init__()
        self.anchors = set()
        self.links = []
        self.feed(path.read_text(encoding="utf-8"))

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if anchor := values.get("id"):
            self.anchors.add(anchor)
        self.links.extend(value for key, value in attrs if key in {"href", "src"} and value)


class CatalogBuildTests(unittest.TestCase):
    @staticmethod
    def interrupted_publication(root, *, has_previous=True):
        work = root / ".catalog.build"
        outputs = {key: root / key for key in ("catalog", "site")}
        (work / "previous").mkdir(parents=True)
        for key, destination in outputs.items():
            if has_previous:
                destination.mkdir()
                (destination / "contents").write_bytes(b"old")
            staged = work / "next" / key
            staged.mkdir(parents=True)
            (staged / "contents").write_bytes(b"new")
        entries = build_output.journal_state(work, outputs)
        (work / "pending").write_text(json.dumps(entries), encoding="utf-8")
        for key, destination in outputs.items():
            if has_previous:
                destination.rename(work / "previous" / key)
            (work / "next" / key).rename(destination)
        return work, outputs

    def test_build_recovery_preserves_both_sets_on_foreign_changes(self):
        for place in ("catalog", ".catalog.build/previous/catalog"):
            for change in ("directory", "file", "edit", "extra"):
                with (
                    self.subTest(place=place, change=change),
                    tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary,
                ):
                    root = Path(temporary).resolve()
                    work, outputs = self.interrupted_publication(root)
                    folder = root / place
                    file = folder / "contents"
                    if change == "directory":
                        folder.rename(root / "moved")
                        folder.mkdir()
                        file.write_bytes((root / "moved/contents").read_bytes())
                    elif change == "file":
                        file.rename(root / "moved")
                        file.write_bytes((root / "moved").read_bytes())
                    elif change == "edit":
                        file.write_bytes(b"independent changes")
                    else:
                        (folder / "other").mkdir()
                    expected = build_output.output_tree(root)
                    with self.assertRaisesRegex(ValueError, "changed independently"):
                        build_output.recover_outputs(work, outputs)
                    self.assertEqual(expected, build_output.output_tree(root))
                    self.assertTrue((work / "pending").is_file())

    def test_build_recovery_resumes_after_both_rollback_moves(self):
        for point in (1, 2):
            with (
                self.subTest(interruption=point),
                tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary,
            ):
                root = Path(temporary).resolve()
                work, outputs = self.interrupted_publication(root)
                move = build_output.move_output
                calls = 0

                def stop_after_move(source, target, move=move, point=point):
                    nonlocal calls
                    move(source, target)
                    calls += 1
                    if calls == point:
                        raise KeyboardInterrupt

                with (
                    patch.object(build_output, "move_output", side_effect=stop_after_move),
                    self.assertRaises(KeyboardInterrupt),
                ):
                    build_output.recover_outputs(work, outputs)
                self.assertTrue((work / "pending").is_file())
                build_output.recover_outputs(work, outputs)
                build_output.recover_outputs(work, outputs)
                for destination in outputs.values():
                    self.assertEqual(b"old", (destination / "contents").read_bytes())
                build_output.discard_staging(work, outputs)
                self.assertFalse(work.exists())

    def test_build_cleanup_rejects_foreign_entries_in_each_phase(self):
        for phase in ("pending", "installed", "recovered"):
            for entry in ("previous/extra", "next/extra", "unrelated.txt"):
                with (
                    self.subTest(phase=phase, entry=entry),
                    tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary,
                ):
                    root = Path(temporary).resolve()
                    work, outputs = self.interrupted_publication(root)
                    if phase == "recovered":
                        build_output.recover_outputs(work, outputs)
                    elif phase == "installed":
                        (work / "pending").rename(work / "installed")
                    if entry.endswith("extra"):
                        (work / entry).mkdir()
                    else:
                        (work / entry).write_bytes(b"local content")
                    before = build_output.output_tree(root)
                    with self.assertRaisesRegex(ValueError, "Unexpected build"):
                        build_output.recover_outputs(work, outputs)
                        build_output.discard_staging(work, outputs)
                    self.assertEqual(before, build_output.output_tree(root))

    def test_build_preserves_a_change_between_recovery_and_cleanup(self):
        for phase in ("installed", "recovered"):
            with (
                self.subTest(phase=phase),
                tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary,
            ):
                root = Path(temporary).resolve()
                work, outputs = self.interrupted_publication(root)
                if phase == "installed":
                    (work / "pending").rename(work / "installed")
                    folder = work / "previous"
                else:
                    build_output.recover_outputs(work, outputs)
                    folder = work / "next"
                (folder / "catalog/contents").write_bytes(b"local content")
                before = build_output.output_tree(root)
                with self.assertRaisesRegex(ValueError, "changed independently"):
                    build_output.discard_staging(work, outputs)
                self.assertEqual(before, build_output.output_tree(root))

    def test_build_rejects_a_foreign_installation_without_previous_output(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary:
            root = Path(temporary).resolve()
            work, outputs = self.interrupted_publication(root, has_previous=False)
            outputs["catalog"].rename(root / "aside")
            outputs["catalog"].mkdir()
            (outputs["catalog"] / "contents").write_bytes(b"new")
            before = build_output.output_tree(root)
            with self.assertRaisesRegex(ValueError, "changed independently"):
                build_output.recover_outputs(work, outputs)
            self.assertEqual(before, build_output.output_tree(root))

    def test_build_retries_transient_directory_rename(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary:
            root = Path(temporary).resolve()
            source, destination = root / "source", root / "destination"
            source.mkdir()
            (source / "data").write_bytes(b"fixture")
            failure = PermissionError(errno.EBUSY, "fixture sharing violation")
            if os.name == "nt":
                failure.winerror = 5
            calls = 0
            rename = Path.rename

            def transient(path, target):
                nonlocal calls
                calls += 1
                if calls == 1:
                    raise failure
                return rename(path, target)

            with patch.object(Path, "rename", transient), patch.object(build_output.time, "sleep"):
                build_output.move_output(source, destination)
            self.assertEqual(2, calls)
            self.assertEqual(b"fixture", (destination / "data").read_bytes())

    def test_source_markdown_relative_links_exist(self):
        documents = [*ROOT.glob("*.md"), *(ROOT / "docs").rglob("*.md")]
        for document in documents:
            fence = None
            for number, line in enumerate(document.read_text(encoding="utf-8").splitlines(), 1):
                marker = re.match(r"^\s*(`{3,}|~{3,})", line)
                if marker:
                    if fence is None:
                        fence = marker[1][0]
                    elif marker[1][0] == fence:
                        fence = None
                    continue
                if fence:
                    continue
                for match in re.finditer(r"\[[^\]]+\]\((?:<([^>]+)>|([^\s)]+))", line):
                    link = urlsplit(match[1] or match[2])
                    if link.scheme or link.netloc or not link.path or link.path.startswith("/"):
                        continue
                    with self.subTest(
                        document=document.relative_to(ROOT), line=number, link=link.path
                    ):
                        self.assertTrue((document.parent / unquote(link.path)).exists())

    def setUp(self):
        (ROOT / "builds/tmp/tests").mkdir(parents=True, exist_ok=True)

    def track(self, root, *paths):
        subprocess.run(["git", "init", "--quiet", root], check=True)
        subprocess.run(
            ["git", "-C", root, "-c", "core.autocrlf=false", "add", "-f", "--", *paths],
            check=True,
        )

    def test_local_catalog_assets_are_deterministic_and_describe_all_profiles(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary:
            temporary_root = Path(temporary)
            source = temporary_root / "catalog"
            source.mkdir()
            (source / "README.md").write_bytes(b"Catalog\n")
            version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
            (source / "VERSION").write_text(version + "\n", encoding="utf-8")
            for profile in PROFILES:
                path = source / f"src/{profile}-tmpl/.template"
                path.mkdir(parents=True)
                manifest = "template.json" if profile == "base" else "profile.json"
                (path / manifest).write_bytes(b"{}\n")
            self.track(source, ".")
            first = build_catalog_assets(source, temporary_root / "first")
            with tarfile.open(first.archive, mode="r:gz") as package:
                package.extractall(temporary_root, filter="data")
            self.track(temporary_root / ARCHIVE_ROOT, ".")
            second = build_catalog_assets(temporary_root / ARCHIVE_ROOT, temporary_root / "second")

            self.assertEqual(first.archive.read_bytes(), second.archive.read_bytes())
            self.assertEqual(first.manifest.read_bytes(), second.manifest.read_bytes())
            manifest = json.loads(first.manifest.read_text(encoding="utf-8"))
            self.assertEqual(
                {
                    "artifact_type": ARTIFACT_TYPE,
                    "profiles": [{"name": profile, "version": version} for profile in PROFILES],
                    "schema_version": MANIFEST_SCHEMA_VERSION,
                    "version": version,
                },
                manifest,
            )
            self.assertEqual(
                {ARCHIVE_NAME, MANIFEST_NAME},
                {path.name for path in first.archive.parent.iterdir()},
            )

            with tarfile.open(first.archive, mode="r:gz") as package:
                names = package.getnames()
                self.assertIn(f"{ARCHIVE_ROOT}/README.md", names)
                self.assertIn(
                    f"{ARCHIVE_ROOT}/src/base-tmpl/.template/template.json",
                    names,
                )
                self.assertNotIn(f"{ARCHIVE_ROOT}/build/catalog/{ARCHIVE_NAME}", names)
                self.assertTrue(
                    all(member.mtime == 0 for member in package.getmembers()),
                )

    def test_builder_selects_tracked_files_and_reads_working_tree_changes(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary:
            temporary_root = Path(temporary)
            catalog = temporary_root / "catalog"
            template = catalog / "src" / "alpha-tmpl"
            template.mkdir(parents=True)
            template.joinpath("marker.txt").write_text("one\n", encoding="utf-8")
            catalog.joinpath("README.md").write_text("Catalog\n", encoding="utf-8")
            catalog.joinpath("VERSION").write_text("1.0.0\n", encoding="utf-8")
            catalog.joinpath(".env").write_text("test-only confidential marker", encoding="utf-8")
            catalog.joinpath(".env.example").write_text("KEY=\n", encoding="utf-8")
            added = catalog / "новый файл.txt"
            added.write_text("new\n", encoding="utf-8")
            generated = catalog / "release-assets"
            generated.mkdir()
            generated.joinpath("ignored.txt").write_text(
                "local state\n",
                encoding="utf-8",
            )
            self.track(
                catalog, "README.md", "VERSION", "src", ".env", ".env.example", "release-assets"
            )
            (catalog / "README.md").unlink()

            before = build_catalog_assets(
                catalog,
                temporary_root / "before",
                profiles=("alpha",),
            )
            template.joinpath("marker.txt").write_text("two\n", encoding="utf-8", newline="\n")
            self.track(catalog, added.name)
            after = build_catalog_assets(
                catalog,
                temporary_root / "after",
                profiles=("alpha",),
            )

            self.assertEqual(before.manifest.read_bytes(), after.manifest.read_bytes())
            self.assertNotEqual(before.archive.read_bytes(), after.archive.read_bytes())
            with tarfile.open(before.archive, mode="r:gz") as package:
                self.assertNotIn(
                    f"{ARCHIVE_ROOT}/release-assets/ignored.txt",
                    package.getnames(),
                )
                self.assertNotIn(f"{ARCHIVE_ROOT}/.env", package.getnames())
                self.assertNotIn(f"{ARCHIVE_ROOT}/{added.name}", package.getnames())
                self.assertNotIn(f"{ARCHIVE_ROOT}/README.md", package.getnames())
                self.assertIn(f"{ARCHIVE_ROOT}/.env.example", package.getnames())
            with tarfile.open(after.archive, mode="r:gz") as package:
                self.assertIn(f"{ARCHIVE_ROOT}/{added.name}", package.getnames())
                self.assertEqual(
                    b"two\n",
                    package.extractfile(f"{ARCHIVE_ROOT}/src/alpha-tmpl/marker.txt").read(),
                )

    def test_tracked_inputs_reject_unsafe_paths_and_links(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary:
            root = Path(temporary)
            (root / "VERSION").write_text("1.0.0\n", encoding="utf-8")
            for name in ("nested/CON.txt", "../outside"):
                with self.assertRaisesRegex(ValueError, "Unsafe or unresolved portable path"):
                    catalog_builder.selection_paths(["VERSION", name])
            for name in (
                ".env",
                "nested/activation.UlF",
                "nested/.env-local",
                "nested/.envrc",
                "nested/.aws/credentials",
                "nested/.ssh/id_ed25519",
                "nested/private.jks",
            ):
                with self.assertRaisesRegex(ValueError, "Local file is tracked"):
                    catalog_builder.selection_paths(["VERSION", name], strict=True)
            alias = root / "Alias"
            try:
                alias.symlink_to(root / "VERSION")
            except OSError:
                self.skipTest("This filesystem cannot create a test symlink.")
            self.track(root, "VERSION", "Alias")
            with self.assertRaisesRegex(ValueError, "Unsafe snapshot input"):
                build_catalog_assets(root, root / "assets", profiles=())

    def test_snapshot_preserves_source_documents_named_like_outputs(self):
        documents = [
            "docs/builds/how-to.md",
            "src/net-apiapp-tmpl/overlay/docs/reports/guide.md",
            "src/net-apiapp-tmpl/overlay/docs/bin/readme.md",
            "src/net-apiapp-tmpl/overlay/src/{{PRJ_NAME}}.Api/Resources/bin/example.md",
            "src/base-tmpl/docs/.env.example",
        ]
        outputs = [
            "builds/catalog/archive.zip",
            "src/net-apiapp-tmpl/overlay/src/{{PRJ_NAME}}.Api/bin/Release/file.dll",
            "src/net-unity-tmpl/overlay/src/{{PRJ_NAME}}/Library/output.bin",
        ]
        self.assertEqual(sorted(documents), catalog_builder.selection_paths(documents + outputs))
        self.assertEqual(sorted(documents), catalog_builder.selection_paths(documents, strict=True))

    def test_selection_rejects_case_collisions_and_accepts_env_example(self):
        self.assertEqual(
            [".env.example"], catalog_builder.selection_paths([".env.example", ".env"])
        )
        with self.assertRaisesRegex(ValueError, "Duplicate snapshot path"):
            catalog_builder.selection_paths(["Guide.md", "guide.md"])
        with self.assertRaisesRegex(ValueError, "Case-insensitive snapshot path collision"):
            catalog_builder.selection_paths(["docs/Guide/a.md", "docs/guide/b.md"])

    def test_snapshot_rejects_hardlinked_inputs(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary:
            root = Path(temporary)
            (root / "VERSION").write_text("1.0.0\n", encoding="utf-8")
            try:
                os.link(root / "VERSION", root / "alias.txt")
            except OSError:
                self.skipTest("This filesystem cannot create a test hardlink")
            with self.assertRaisesRegex(ValueError, "Unsafe snapshot input"):
                catalog_builder.read_input(root, "alias.txt")
            with self.assertRaisesRegex(ValueError, "Unsafe snapshot input"):
                catalog_builder.catalog_paths(root, indexed_paths=["VERSION", "alias.txt"])

    def test_make_build_selects_files_from_a_linked_worktree_on_the_host(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary:
            root = Path(temporary).resolve()
            origin = root / "origin"
            origin.mkdir()
            (origin / "VERSION").write_bytes(b"1.0.0\n")
            self.track(origin, "VERSION")
            subprocess.run(
                [
                    "git",
                    "-C",
                    origin,
                    "-c",
                    "user.name=Fixture",
                    "-c",
                    "user.email=fixture@example.invalid",
                    "-c",
                    "commit.gpgsign=false",
                    "commit",
                    "--quiet",
                    "-m",
                    "Fixture",
                ],
                check=True,
            )
            worktree = root / "Рабочая копия"
            subprocess.run(
                ["git", "-C", origin, "worktree", "add", "--quiet", "--detach", worktree],
                check=True,
            )
            selection = []
            secret_settings = dict.fromkeys(
                (
                    "UNITY_SERVICE_ACCOUNT_ID",
                    "UNITY_SERVICE_ACCOUNT_SECRET",
                    "UNITY_ENV_FILE",
                    "COMPOSE_ENV_FILES",
                    "GITHUB_API_TOKEN",
                    "GITVERSE_API_TOKEN",
                    "GITFLIC_API_TOKEN",
                    "PUBLISH_ENV_FILE",
                ),
                "fixture",
            )

            def run(args, *, cwd, env, check):
                self.assertEqual([sys.executable, "tools/scripts/run_compose.py", "build"], args)
                self.assertEqual(worktree, cwd)
                self.assertFalse(check)
                self.assertTrue(secret_settings.keys().isdisjoint(env))
                path = cwd / env["TEMPLATE_CATALOG_INPUTS"]
                self.assertEqual(b"VERSION\0", path.read_bytes())
                selection.append(path)
                return subprocess.CompletedProcess(args, 0)

            with (
                patch.object(catalog_build, "subprocess") as process,
                patch.object(catalog_builder, "validate_catalog", return_value=None),
                patch.dict(os.environ, secret_settings),
            ):
                process.run.side_effect = run
                self.assertEqual(0, catalog_build.build_from_make(worktree))
            self.assertEqual(1, len(selection))
            self.assertFalse(selection[0].exists())

    def test_host_input_failure_replaces_previous_build_status(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as tmp:
            root = Path(tmp)
            reports = root / "reports"
            reports.mkdir()
            (reports / "build.md").write_text("Status: **PASS**", encoding="utf-8")
            (reports / "tests.md").write_bytes(b"keep")
            with (
                patch.object(
                    catalog_builder, "catalog_paths", side_effect=ValueError("Git unavailable")
                ),
                self.assertRaisesRegex(ValueError, "Git unavailable"),
            ):
                catalog_build.build_from_make(root)
            latest = (reports / "build.md").read_text(encoding="utf-8")
            self.assertIn("Status: **FAIL**", latest)
            self.assertIn("Git unavailable", latest)
            self.assertEqual(b"keep", (reports / "tests.md").read_bytes())

    def test_snapshot_manifest_uses_the_archived_version(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary:
            root = Path(temporary)
            (root / "VERSION").write_bytes(b"1.0.0\n")
            self.track(root, "VERSION")
            read_input = catalog_builder.read_input

            def read_then_edit(catalog, name):
                result = read_input(catalog, name)
                if name == "VERSION":
                    (root / "VERSION").write_bytes(b"2.0.0\n")
                return result

            with patch.object(catalog_builder, "read_input", side_effect=read_then_edit) as read:
                assets = build_catalog_assets(root, root / "assets", profiles=())
            self.assertEqual(1, sum(call.args[1] == "VERSION" for call in read.call_args_list))
            with tarfile.open(assets.archive, mode="r:gz") as package:
                version = package.extractfile(f"{ARCHIVE_ROOT}/VERSION").read().decode().strip()
            manifest = json.loads(assets.manifest.read_text(encoding="utf-8"))
            self.assertEqual("1.0.0", version)
            self.assertEqual(version, manifest["version"])

    def test_invalid_snapshot_version_preserves_previous_assets(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary:
            root = Path(temporary)
            source = root / "VERSION"
            source.write_bytes(b"1.0.0\n")
            self.track(root, "VERSION")
            assets = build_catalog_assets(root, root / "assets", profiles=())
            expected = (assets.archive.read_bytes(), assets.manifest.read_bytes())
            source.write_bytes(b"not-a-version\n")
            with self.assertRaisesRegex(ValueError, "Invalid catalog SemVer"):
                build_catalog_assets(root, root / "assets", profiles=())
            self.assertEqual(expected, (assets.archive.read_bytes(), assets.manifest.read_bytes()))

    def test_build_cleanup_failure_retains_the_original_result(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary:
            root = Path(temporary).resolve()
            destination = root / "artifact"
            destination.mkdir()
            (destination / "contents").write_bytes(b"previous")
            work = root / ".artifact.build"
            report = io.StringIO()
            with (
                patch("tools.scripts.build_output.shutil.rmtree", side_effect=PermissionError),
                redirect_stderr(report),
                staged_outputs(work, {"artifact": destination}) as stage,
            ):
                (stage / "artifact").mkdir()
                (stage / "artifact/contents").write_bytes(b"new")
            self.assertEqual(b"new", (destination / "contents").read_bytes())
            self.assertIn("Could not remove build staging", report.getvalue())
            self.assertNotIn("Build recovery required", report.getvalue())
            with (
                patch("tools.scripts.build_output.shutil.rmtree", side_effect=PermissionError),
                redirect_stderr(report),
                self.assertRaisesRegex(ValueError, "original failure"),
                staged_outputs(root / ".other.build", {"artifact": root / "other"}),
            ):
                raise ValueError("original failure")
            self.assertEqual(b"new", (destination / "contents").read_bytes())

    def test_build_rollback_restores_both_previous_artifacts(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary:
            output = Path(temporary).resolve()
            destinations = catalog_build.build_destinations(output, "Release")
            for component, destination in destinations.items():
                destination.mkdir()
                (destination / "contents").write_text(f"old {component}", encoding="utf-8")
            rename = Path.rename
            work = output / "tmp/catalog"

            work.parent.mkdir(exist_ok=True)

            def interrupt_after_move(path, target):
                result = rename(path, target)
                if path == destinations["site"] and target == work / "previous" / "site":
                    raise KeyboardInterrupt("fixture: after moving previous site")
                return result

            with (
                patch.object(Path, "rename", new=interrupt_after_move),
                self.assertRaisesRegex(KeyboardInterrupt, "moving previous site"),
                staged_outputs(work, destinations) as stage,
            ):
                for component in destinations:
                    candidate = stage / component
                    candidate.mkdir()
                    (candidate / "contents").touch()
            for component, destination in destinations.items():
                self.assertEqual(
                    f"old {component}", (destination / "contents").read_text(encoding="utf-8")
                )
            self.assertFalse(work.exists())

    def test_build_recovers_after_process_exit_at_each_rename(self):
        script = """
import os, sys
from pathlib import Path
from tools.scripts.build_output import staged_outputs
root = Path(sys.argv[1])
remaining = int(sys.argv[2])
rename = Path.rename
def interrupt_after_move(path, target):
    global remaining
    result = rename(path, target)
    remaining -= 1
    if not remaining:
        os._exit(73)
    return result
Path.rename = interrupt_after_move
with staged_outputs(root / '.catalog.build', {'catalog': root / 'catalog', 'site': root / 'site'}) as stage:
    for name in ('catalog', 'site'):
        candidate = stage / name
        candidate.mkdir()
        (candidate / 'new').touch()
"""
        for point in range(1, 5):
            with (
                self.subTest(point=point),
                tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary,
            ):
                output = Path(temporary).resolve()
                destinations = {component: output / component for component in ("catalog", "site")}
                for destination in destinations.values():
                    destination.mkdir()
                    (destination / "old").touch()
                result = subprocess.run(
                    [sys.executable, "-c", script, str(output), str(point)],
                    cwd=ROOT,
                    capture_output=True,
                    check=False,
                )
                self.assertEqual(73, result.returncode, result.stderr)
                work = output / ".catalog.build"
                with staged_outputs(work, destinations) as stage:
                    for component, destination in destinations.items():
                        self.assertTrue((destination / "old").is_file())
                        candidate = stage / component
                        candidate.mkdir()
                        (candidate / "rebuilt").touch()
                self.assertFalse(work.exists())
                for destination in destinations.values():
                    self.assertEqual(["rebuilt"], [p.name for p in destination.iterdir()])

    def test_profile_build_serializes_same_output_and_preserves_previous(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary:
            output = Path(temporary).resolve() / "release"
            output.mkdir()
            (output / "old").touch()
            with (
                self.assertRaisesRegex(ValueError, "Cannot acquire build lock"),
                staged_build(output) as candidate,
            ):
                (candidate / "new").touch()
                with staged_build(output):
                    self.fail("a concurrent build acquired the lock")
            self.assertEqual(["old"], [p.name for p in output.iterdir()])

    def test_build_rejects_a_symlinked_component_parent(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary:
            root = Path(temporary)
            (root / "safe").mkdir()
            try:
                (root / "site").symlink_to(root / "safe", target_is_directory=True)
            except OSError:
                self.skipTest("This filesystem cannot create a test symlink.")
            with self.assertRaisesRegex(ValueError, "Invalid build destination"):
                catalog_build.build_destinations(root, "Debug")

    def test_bilingual_changelog_sources_match_site_pages(self):
        for suffix in ("", "_EN"):
            with self.subTest(suffix=suffix):
                original = (ROOT / f"CHANGELOG{suffix}.md").read_text(encoding="utf-8")
                page = (ROOT / "docs" / f"changelog{suffix}.md").read_text(encoding="utf-8")
                self.assertEqual(original.strip(), page.split("---\n", 2)[2].strip())

    def test_documentation_source_links_resolve(self):
        for document in (ROOT / "docs").rglob("*.md"):
            source = document.read_text(encoding="utf-8")
            links = re.findall(r"\]\(([^\s)]+)\)", source)
            links.extend(re.findall(r'href="([^"]+)"', source))
            for href in links:
                url = urlsplit(href)
                if url.scheme or url.netloc or not url.path:
                    continue
                with self.subTest(document=document.name, href=href):
                    self.assertTrue((document.parent / unquote(url.path)).exists())

    def test_jekyll_builds_the_bilingual_pages_site(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary:
            for baseurl in ("", "/repo-templates"):
                with self.subTest(baseurl=baseurl):
                    site = Path(temporary) / (baseurl.strip("/") or "root")
                    result = self.run_jekyll(site, baseurl)
                    self.assertEqual(0, result.returncode, result.stdout + result.stderr)
                    for name in ("releases", "hosting", "github"):
                        for suffix in ("", "_EN"):
                            route = f"{name}{suffix}"
                            self.assertFalse((site / route).exists(), route)
                            self.assertFalse((site / f"{route}.md").exists(), route)
                    for russian, english in (
                        ("", "index_EN/"),
                        ("overview/", "overview-en/"),
                        ("architecture/", "architecture_EN/"),
                        ("changelog/", "changelog_EN/"),
                        ("development/", "development_EN/"),
                        ("experimental-generator/", "experimental-generator_EN/"),
                        ("root-coverage/", "root-coverage_EN/"),
                        ("template-adoption/", "template-adoption_EN/"),
                        ("template-update/", "template-update_EN/"),
                        ("tools/", "tools_EN/"),
                    ):
                        for page, language, alternate, alternate_lang in (
                            (russian, "ru", english, "en"),
                            (english, "en", russian, "ru"),
                        ):
                            html = (site / page / "index.html").read_text(encoding="utf-8")
                            self.assertIn(f'<html lang="{language}">', html)
                            self.assertIn(f'<span lang="{language}" aria-current="true">', html)
                            self.assertIn('<select id="site-theme">', html)
                            for option in ("system", "light", "dark"):
                                self.assertIn(f'<option value="{option}">', html)
                            links = re.findall(rf'<a href="([^"]+)" lang="{alternate_lang}" ', html)
                            origin = f"https://pages.example.test{baseurl}/{page}"
                            self.assertEqual(
                                [f"{baseurl}/{alternate}"],
                                [urlsplit(urljoin(origin, href)).path for href in links],
                                page,
                            )

                    pages = {page: PageLinks(page) for page in site.rglob("*.html")}
                    self.check_readme_links(site, pages)
                    for page, page_links in pages.items():
                        page_path = page.relative_to(site).as_posix()
                        origin = f"https://pages.example.test{baseurl}/{page_path}"
                        for link in page_links.links:
                            url = urlsplit(urljoin(origin, link))
                            if url.netloc != "pages.example.test":
                                continue
                            self.assertTrue(url.path.startswith(f"{baseurl}/"), (page_path, link))
                            local_path = unquote(url.path.removeprefix(f"{baseurl}/"))
                            self.assertNotEqual(".md", Path(local_path).suffix, (page_path, link))
                            target = site / local_path
                            if url.path.endswith("/"):
                                target /= "index.html"
                            self.assertTrue(target.is_file(), (page_path, link, target))
                            if url.fragment and target in pages:
                                self.assertIn(
                                    unquote(url.fragment), pages[target].anchors, (page_path, link)
                                )

                    stylesheet = (site / "assets/docs.css").read_text(encoding="utf-8")
                    light = stylesheet.split("}", 1)[0]
                    dark_manual = stylesheet.split(':root[data-theme="dark"] {', 1)[1].split(
                        "}", 1
                    )[0]
                    dark_system = stylesheet.split(":root:not([data-theme]) {", 1)[1].split("}", 1)[
                        0
                    ]
                    declarations = r"(--[a-z-]+):\s*(#[\da-f]+)\s*;"
                    light_palette = dict(re.findall(declarations, light))
                    dark_palette = dict(re.findall(declarations, dark_manual))
                    self.assertTrue({"--page", "--surface", "--ink"} <= light_palette.keys())
                    self.assertEqual(light_palette.keys(), dark_palette.keys())
                    self.assertEqual(dark_palette, dict(re.findall(declarations, dark_system)))

    def check_readme_links(self, site, pages):
        hosts = {"simpleunion-space.github.io", "simpleunion-space.gitverse.site"}
        for name in ("README.md", "README_EN.md"):
            readme = (ROOT / name).read_text(encoding="utf-8")
            found = set()
            for href in re.findall(r"\]\(([^\s)]+)\)", readme):
                link = urlsplit(href)
                if link.netloc in hosts:
                    found.add(link.netloc)
                    relative = link.path.removeprefix("/repo-templates/")
                    self.assertNotEqual(link.path, relative, href)
                    target = site / relative / "index.html"
                    self.assertIn(target, pages, (name, href))
                    if link.fragment:
                        self.assertIn(unquote(link.fragment), pages[target].anchors, (name, href))
                elif not link.scheme and not link.netloc:
                    self.assertTrue((ROOT / unquote(link.path)).is_file(), (name, href))
            self.assertEqual(hosts, found, name)

    @unittest.skipUnless(os.environ.get("TEMPLATE_BROWSER_TESTS") == "1", "opt-in Chromium check")
    def test_jekyll_theme_in_browser(self) -> None:
        from playwright.sync_api import sync_playwright

        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary:
            site = Path(temporary) / "repo-templates"
            build = self.run_jekyll(site, "/repo-templates")
            self.assertEqual(0, build.returncode, build.stdout + build.stderr)
            handler = partial(SimpleHTTPRequestHandler, directory=temporary)
            with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
                thread = Thread(target=server.serve_forever, daemon=True)
                thread.start()
                address = f"http://127.0.0.1:{server.server_port}/repo-templates/"
                background_color = "el => getComputedStyle(el).backgroundColor"
                try:
                    with sync_playwright() as playwright:
                        browser = playwright.chromium.launch()
                        page = browser.new_page(
                            color_scheme="dark", viewport={"width": 390, "height": 844}
                        )
                        page.goto(address + "template-update/")
                        selector = page.locator("#site-theme")
                        self.assertEqual("system", selector.input_value())
                        self.assertEqual(
                            "rgb(24, 34, 49)",
                            page.locator("main").evaluate(background_color),
                        )
                        selector.select_option("light")
                        page.get_by_role("link", name="English", exact=True).click()
                        self.assertTrue(page.url.endswith("/template-update_EN/"))
                        page.reload()
                        self.assertEqual("light", selector.input_value())
                        self.assertEqual(
                            "rgb(255, 255, 255)",
                            page.locator("main").evaluate(background_color),
                        )
                        self.assertTrue(
                            page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                        )
                        no_script = browser.new_page(color_scheme="dark", java_script_enabled=False)
                        no_script.goto(address)
                        self.assertFalse(no_script.locator("#site-theme").is_visible())
                        self.assertEqual(
                            "rgb(24, 34, 49)",
                            no_script.locator("main").evaluate(background_color),
                        )
                finally:
                    server.shutdown()
                    thread.join()

    @unittest.skipIf(os.name == "nt", "the executable Python Jekyll fixture uses a POSIX shebang")
    def test_build_script_isolates_outputs_and_rejects_invalid_path(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary:
            project = Path(temporary)
            bin_dir = project / "bin"
            bin_dir.mkdir()
            tools = project / "tools"
            tools.mkdir()
            stub = """\
import sys
from pathlib import Path

target = Path(sys.argv[sys.argv.index(OPTION) + 1])
target.mkdir(parents=True, exist_ok=True)
(target / "result").write_text(ARTIFACT)
"""
            (tools / "build_catalog.py").write_text(
                'OPTION = "--output-dir"\nARTIFACT = "catalog"\n' + stub, encoding="utf-8"
            )
            jekyll = bin_dir / "jekyll"
            jekyll.write_text(
                '#!/usr/bin/env python3\nOPTION = "--destination"\nARTIFACT = "site"\n' + stub,
                encoding="utf-8",
            )
            jekyll.chmod(0o755)
            env = dict(os.environ, PATH=str(bin_dir) + os.pathsep + os.environ["PATH"])
            command = [sys.executable, str(ROOT / "tools/scripts/build.py")]
            for config in ("Debug", "Release"):
                env["TEMPLATE_BUILD_CONFIGURATION"] = config
                result = subprocess.run(
                    command, cwd=project, env=env, capture_output=True, check=False
                )
                self.assertEqual(0, result.returncode, result.stderr)
                for artifact in ("catalog", "site"):
                    marker = project / "builds" / artifact / "result"
                    self.assertEqual(artifact, marker.read_text().strip())
                    marker.write_text(config)
            env["TEMPLATE_BUILD_CONFIGURATION"] = "Debug"
            self.assertEqual(
                0, subprocess.run(command, cwd=project, env=env, check=False).returncode
            )
            for artifact in ("catalog", "site"):
                self.assertEqual(artifact, (project / "builds" / artifact / "result").read_text())
            env["TEMPLATE_BUILD_CONFIGURATION"] = "../other"
            self.assertNotEqual(
                0, subprocess.run(command, cwd=project, env=env, check=False).returncode
            )
            self.assertFalse((project / "other").exists())

    @staticmethod
    def run_jekyll(site: Path, baseurl: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                "jekyll",
                "build",
                "--disable-disk-cache",
                "--source",
                "docs",
                "--destination",
                str(site),
                "--baseurl",
                baseurl,
            ],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
        )


if __name__ == "__main__":
    unittest.main()
