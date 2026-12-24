"""Exercise local release replay, project updates and interruption recovery."""

import base64
import errno
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

from tools.generators import release
from tools.generators import update_repository as update
from tools.generators.manifest import DEFAULT_VERSIONS, metadata, replay_arguments

ROOT = Path(__file__).resolve().parents[1]


def git(root, *args):
    return update.git(root, *args).decode().strip()


def track(root, message):
    git(root, "add", "-A")
    git(
        root,
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=fixture@example.invalid",
        "commit",
        "-qm",
        message,
    )


class TransactionRetryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.target = self.root / "file.txt"
        self.target.write_bytes(b"before")

    @staticmethod
    def sharing_error():
        error = PermissionError(errno.EACCES, "temporary sharing failure")
        if os.name == "nt":
            error.winerror = 5
        return error

    @unittest.skipUnless(os.name == "nt" or sys.platform == "linux", "sharing-error retry")
    def test_atomic_write_retries_a_transient_replacement(self):
        original = os.replace
        attempts = 0

        def delayed_replace(source, destination):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise self.sharing_error()
            return original(source, destination)

        with (
            patch.object(update.os, "replace", side_effect=delayed_replace),
            patch.object(update.time, "sleep"),
        ):
            update.atomic_write(self.target, b"after")
        self.assertEqual(2, attempts)
        self.assertEqual(b"after", self.target.read_bytes())

    def test_atomic_write_validates_an_ambiguous_success(self):
        original = os.replace

        def ambiguous_replace(source, destination):
            original(source, destination)
            raise OSError("replacement response was lost")

        with patch.object(update.os, "replace", side_effect=ambiguous_replace):
            update.atomic_write(self.target, b"after")
        self.assertEqual(b"after", self.target.read_bytes())

    def test_atomic_write_preserves_a_change_during_preparation(self):
        def modify(_):
            self.target.write_bytes(b"independent edit")

        with self.assertRaisesRegex(ValueError, "File changed before rename"):
            update.atomic_write(self.target, b"after", on_create=modify)
        self.assertEqual(b"independent edit", self.target.read_bytes())

    @unittest.skipUnless(os.name == "nt" or sys.platform == "linux", "sharing-error retry")
    def test_locked_observation_retries_without_swallowing_real_changes(self):
        read = update.read_observation
        denied = self.sharing_error()
        observed = read(update.filesystem_path(self.target))
        with (
            patch.object(update, "read_observation", side_effect=[denied, observed]) as read_file,
            patch.object(update.time, "sleep") as pause,
        ):
            self.assertEqual(observed, update.observe_file(self.target))
            self.assertEqual(2, read_file.call_count)
            pause.assert_called_once()
        with (
            patch.object(update, "read_observation", side_effect=denied) as read_file,
            patch.object(update.time, "sleep"),
            self.assertRaises(PermissionError),
        ):
            update.observe_file(self.target)
        self.assertEqual(len(update.RETRY_DELAYS), read_file.call_count)

    @staticmethod
    def changed(state):
        return {
            **(state or {"executable": False}),
            "data": base64.b64encode(b"after").decode(),
        }

    def interrupt_install(self, journal, action, *, install):
        replace = update.replace_file

        def interrupt(*args, **kwargs):
            if install:
                replace(*args, **kwargs)
            raise OSError("fixture stopped")

        with (
            patch.object(update, "replace_file", side_effect=interrupt),
            self.assertRaisesRegex(OSError, "fixture stopped"),
        ):
            update.apply_actions(self.root, journal, [action])

    def test_recover_preserves_an_unrelated_identical_file_before_or_after_install(self):
        for install in (False, True):
            for kind in ("create", "replace", "rename"):
                with self.subTest(installed=install, kind=kind):
                    target = self.root / f"{kind}-{install}.txt"
                    source = target.with_name(target.name.upper()) if kind == "rename" else target
                    if kind != "create":
                        source.write_bytes(b"before")
                    before = update.file_state(self.root, source.name)
                    action = {
                        "path": target.name,
                        "before": before,
                        "after": self.changed(before),
                    }
                    if kind == "rename":
                        action["from"] = source.name
                    journal = self.root / f"{target.stem}.json"
                    self.interrupt_install(journal, action, install=install)
                    foreign = self.root / f"{target.name}.foreign"
                    foreign.write_bytes(b"after")
                    original = update.observe_file(foreign)
                    foreign.replace(target)
                    with self.assertRaisesRegex(ValueError, "identity|recovery"):
                        update.recover(self.root, journal)
                    self.assertEqual(original, update.observe_file(target))
                    self.assertTrue(journal.is_file())

    def test_recover_preserves_a_foreign_replacement_of_a_deleted_file(self):
        before = update.file_state(self.root, self.target.name)
        action = {"path": self.target.name, "before": before, "after": None}
        journal = self.root / "deletion.json"
        original = update.journal_write

        def interrupt(path, record):
            if record["state"] == "complete":
                raise OSError("fixture stopped")
            return original(path, record)

        with (
            patch.object(update, "journal_write", side_effect=interrupt),
            self.assertRaisesRegex(OSError, "fixture stopped"),
        ):
            update.apply_actions(self.root, journal, [action])
        self.assertFalse(self.target.exists())
        self.target.write_bytes(b"before")
        with self.assertRaisesRegex(ValueError, "prevents recovery"):
            update.recover(self.root, journal)
        self.assertTrue(journal.is_file())
        self.assertEqual(b"before", self.target.read_bytes())
        self.target.rename(self.root / "retained-edit.txt")
        update.recover(self.root, journal)
        update.recover(self.root, journal)
        self.assertEqual(b"before", self.target.read_bytes())
        self.assertEqual(b"before", (self.root / "retained-edit.txt").read_bytes())

    def test_legacy_recovery_refuses_unconfirmed_installation(self):
        before = update.file_state(self.root, self.target.name)
        action = {"path": self.target.name, "before": None, "after": before}
        journal = self.root / "legacy.json"
        update.atomic_write(journal, update.encoded({"state": "pending", "actions": [action]}))
        with self.assertRaisesRegex(ValueError, "identity"):
            update.recover(self.root, journal)
        self.assertTrue(journal.exists())
        self.assertEqual(before, update.file_state(self.root, self.target.name))
        self.target.rename(self.root / "saved.txt")
        update.recover(self.root, journal)
        self.assertFalse(journal.exists())

    def test_recover_rechecks_identity_when_resumed_mid_rollback(self):
        before = update.file_state(self.root, self.target.name)
        item = {"path": self.target.name, "before": before, "after": self.changed(before)}
        journal = self.root / "installed.json"
        self.interrupt_install(journal, item, install=True)
        real_replace = os.replace

        def interrupt(source, target):
            if update.template_paths.logical_path(target) == self.target:
                raise OSError("fixture stopped during recovery")
            real_replace(source, target)

        with (
            patch.object(update.os, "replace", side_effect=interrupt),
            self.assertRaisesRegex(OSError, "during recovery"),
        ):
            update.recover(self.root, journal)
        update.recover(self.root, journal)
        self.assertEqual(before, update.file_state(self.root, self.target.name))
        self.assertFalse(journal.exists())

    def test_long_path_transaction_recovers_after_installation(self):
        relative = Path("deep")
        while len(str(self.root / relative)) < 300:
            relative /= "directory_123456"
        target = update.filesystem_path(self.root / relative / "file.txt")
        target.parent.mkdir(parents=True)
        target.write_bytes(b"before")
        journal = self.root / "journal.json"
        name = (relative / "file.txt").as_posix()
        before = update.file_state(self.root, name)
        after = {**before, "data": base64.b64encode(b"after").decode()}
        original = update.journal_write

        def interrupt(path, record):
            if record["state"] == "complete":
                raise OSError("fixture interruption after installation")
            return original(path, record)

        with (
            patch.object(update, "journal_write", side_effect=interrupt),
            self.assertRaisesRegex(OSError, "fixture interruption"),
        ):
            update.apply_actions(
                self.root, journal, [{"path": name, "before": before, "after": after}]
            )
        self.assertEqual(b"after", target.read_bytes())
        update.recover(self.root, journal)
        self.assertFalse(journal.exists())
        self.assertEqual(b"before", target.read_bytes())

    def test_merge_reports_git_failure_separately_from_content_conflict(self):
        state = self.changed(None)
        for code, error in ((1, b""), (127, b""), (128, b"fatal: cannot open"), (-9, b"")):
            with self.subTest(code=code):
                result = subprocess.CompletedProcess(["git", "merge-file"], code, b"", error)
                with patch.object(update.template_paths, "run_git", return_value=result):
                    if code in {1, 127}:
                        self.assertIsNone(update.merge_text(state, state, state, self.root))
                    else:
                        with self.assertRaisesRegex(ValueError, f"Git merge-file.*exit {code}"):
                            update.merge_text(state, state, state, self.root)

    def test_deep_replay_and_merge_under_nested_release_directory(self):
        catalog = self.root / "builds/tmp" / "r-0123456789ab"
        project = catalog / "Потребитель с пробелами"
        while update.template_paths.windows_length(project) < 251:
            project /= "deep_1234567890"
        update.filesystem_path(project / ".tmp").mkdir(parents=True)
        states = [
            {"data": base64.b64encode(text).decode(), "executable": False}
            for text in (b"one\ntwo\nthree\n", b"first\ntwo\nthree\n", b"one\ntwo\nlast\n")
        ]
        with update.replay_workspace(project, catalog=catalog) as render_dir:
            directory = Path(render_dir)
            if os.name == "nt":
                self.assertEqual(
                    catalog / "builds/tmp", update.template_paths.logical_path(directory.parent)
                )
                self.assertLess(update.template_paths.windows_length(directory), 248)
            result = update.merge_text(*states, directory)
            self.assertEqual(b"first\ntwo\nlast\n", update.data(result))
        self.assertFalse(directory.exists())

    def test_detects_case_only_directory_change_when_leaves_are_different(self):
        old = {"docs/Guide/a.md"}
        new = {"docs/guide/b.md"}
        for present in (False, True):
            with self.subTest(existing_directory=present):
                if present:
                    guide = self.root / "docs" / "Guide"
                    guide.mkdir(parents=True)
                    (guide / "notes.txt").write_bytes(b"private notes")
                conflicts = list(update.directory_case_conflicts(self.root, old, new, old | new))
                self.assertEqual(["docs/Guide"], [item["path"] for item in conflicts])
                self.assertIn("Manual migration required", conflicts[0]["reason"])
                self.assertFalse(
                    list(update.directory_case_conflicts(self.root, old, new, {"a.md"}))
                )
                if present:
                    self.assertEqual(b"private notes", (guide / "notes.txt").read_bytes())

    def test_local_empty_directory_cannot_silently_change_spelling(self):
        (self.root / "ReportsSource").mkdir()
        incoming = {"reportsSource/chapter.md"}
        conflicts = list(update.directory_case_conflicts(self.root, set(), incoming, incoming))
        self.assertEqual(["reportsSource"], [item["path"] for item in conflicts])
        self.assertEqual([], list((self.root / "ReportsSource").iterdir()))

    def test_same_root_uses_a_portable_name_for_plans(self):
        supplied = update.filesystem_path(self.root)
        with patch.object(update, "git", return_value=os.fsencode(str(self.root) + "\n")):
            self.assertEqual(self.root.resolve(), update.project_root(supplied))
            self.assertEqual(self.root.resolve(), update.project_root(self.root))
            self.assertEqual(
                update.template_paths.logical_path(supplied), update.canonical_root(self.root)
            )

    @unittest.skipUnless(os.name == "nt" or sys.platform == "linux", "sharing-error retry")
    def test_interrupted_apply_retains_a_recoverable_journal(self):
        journal = self.root / "journal.json"
        before = update.file_state(self.root, self.target.name)
        after = {**before, "data": base64.b64encode(b"after").decode()}
        original = os.replace

        def blocked_replace(source, destination):
            if update.template_paths.logical_path(destination) == self.target:
                raise self.sharing_error()
            return original(source, destination)

        with (
            patch.object(update.os, "replace", side_effect=blocked_replace),
            patch.object(update.time, "sleep"),
            self.assertRaises(OSError),
        ):
            update.apply_actions(
                self.root, journal, [{"path": self.target.name, "before": before, "after": after}]
            )
        self.assertTrue(journal.is_file())
        self.assertEqual(b"before", self.target.read_bytes())
        update.recover(self.root, journal)
        self.assertFalse(journal.exists())
        self.assertEqual(b"before", self.target.read_bytes())

    @unittest.skipUnless(os.name == "nt", "Windows sharing semantics")
    def test_real_temporary_reader_releases_journal(self):
        opened = threading.Event()

        def reader():
            with self.target.open("rb"):
                opened.set()
                time.sleep(0.35)

        thread = threading.Thread(target=reader)
        thread.start()
        try:
            self.assertTrue(opened.wait(timeout=5))
            update.atomic_write(self.target, b"after")
        finally:
            thread.join(timeout=5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(b"after", self.target.read_bytes())


@unittest.skipUnless(os.environ.get("TEMPLATE_CHECK_HISTORY") == "1", "trusted local release tags")
class HistoricalReplayTests(unittest.TestCase):
    """Run the current updater against trusted local catalog history, even before tagging."""

    @staticmethod
    def historical_archive(number):
        return release.read_archive(ROOT, number)

    @staticmethod
    def candidate_archive():
        """Include new generator inputs in a local preview without staging or tagging files."""
        payload = io.BytesIO()
        with tarfile.open(fileobj=payload, mode="w") as archive:
            archive.add(ROOT / "VERSION", "catalog/VERSION", recursive=False)
            for folder in ("src", "make", "tools"):
                base = ROOT / folder
                for path in update.template_paths.strict_entries(
                    base, excluded=update.template_paths.local_path
                ):
                    if path.is_file():
                        name = path.relative_to(update.filesystem_path(base)).as_posix()
                        archive.add(path, f"catalog/{folder}/{name}", recursive=False)
        return payload.getvalue()

    def test_historical_releases_in_the_native_checkout(self):
        cases = [
            ("1.0.0", ["base"]),
            ("1.0.1", ["net-cliapp", "net-library"]),
            ("1.0.2", ["python-library=Shared", "python-apiapp=Api", "python-webapp=Web"]),
            ("1.0.3", ["base"]),
            ("1.0.4", ["net-unity"]),
            ("1.0.5", ["ansible"]),
            ("1.0.6", ["net-library=CommonLib", "net-cliapp=Client", "net-apiapp=Api"]),
            (
                "1.1.0",
                [
                    "python-library",
                    "python-cliapp",
                    "python-apiapp",
                    "python-webapp",
                    "python-workerapp",
                ],
            ),
            ("1.1.1", ["salt"]),
            ("1.1.2", ["base"]),
            ("1.1.2", ["net-library=CommonLib", "net-cliapp=Client", "net-unity=Play"]),
            ("1.1.2", ["roadmap"]),
            ("1.1.2", ["mkdocs-site"]),
        ]
        target = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        candidate = self.candidate_archive()
        scratch = ROOT / "builds/tmp/tests"
        scratch.mkdir(parents=True, exist_ok=True)
        for index, (source, selection) in enumerate(cases):
            with (
                self.subTest(version=source, components=selection),
                tempfile.TemporaryDirectory(dir=update.filesystem_path(scratch)) as temp,
            ):
                root = update.template_paths.logical_path(temp)
                project = root / "Проект с пробелами"
                while update.template_paths.windows_length(project) < 201:
                    project /= "deep_12345678"
                update.filesystem_path(project.parent).mkdir(parents=True, exist_ok=True)
                args = ["--name", "HistoryFixture"]
                for offset, choice in enumerate(selection):
                    flag = (
                        "--component"
                        if "=" in choice
                        else "--with-profile"
                        if offset
                        else "--profile"
                    )
                    args.extend((flag, choice))
                archive = self.historical_archive(source)
                with update.replay_workspace(root) as stage:
                    if source == "1.0.3":
                        with self.assertRaisesRegex(ValueError, "VERSION in tag v1.0.3"):
                            release.render(source, archive, Path(stage), project, args)
                        self.assertFalse(update.filesystem_path(project).exists())
                        print(f"History {source}: rejected mismatched VERSION as expected")
                        continue
                    release.render(source, archive, Path(stage), project, args)
                self.assertEqual(source, update.read_receipt(project)[1])
                if index == 9:
                    receipt, _ = update.read_receipt(project)
                    receipt["managedPaths"] = sorted(
                        update.template_files(project) - {update.RECEIPT}
                    )
                    (project / update.RECEIPT).write_bytes(update.encoded(receipt))
                with (
                    update.replay_workspace(root) as stage,
                    patch.object(update, "read_archive", side_effect=[archive, candidate]),
                ):
                    plan = update.prepare_plan(project, target, Path(stage))
                self.assertFalse(plan["conflicts"], plan["conflicts"])
                self.assertEqual((source, target), (plan["source"], plan["target"]))
                self.assertTrue(plan["actions"])
                journal = root / "interrupted.json"
                save = update.journal_write

                def interrupt(path, record, save=save):
                    if record["state"] == "complete":
                        raise OSError("historical replay interruption")
                    save(path, record)

                with (
                    patch.object(update, "journal_write", side_effect=interrupt),
                    self.assertRaisesRegex(OSError, "historical replay interruption"),
                ):
                    update.apply_actions(project, journal, plan["actions"])
                self.assertEqual(target, update.read_receipt(project)[1])
                update.recover(project, journal)
                self.assertEqual(source, update.read_receipt(project)[1])
                for item in plan["actions"]:
                    self.assertTrue(
                        update.matches(project, item.get("from", item["path"]), item["before"])
                    )
                update.apply_actions(project, journal, plan["actions"])
                self.assertEqual(target, update.read_receipt(project)[1])
                self.assertFalse(journal.exists())
                update.template_receipt.normalized_receipt(update.read_receipt(project)[0])
                verify = update.filesystem_path(project / "tools/scripts/verify_template.py")
                result = subprocess.run(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        "-X",
                        "utf8",
                        "-c",
                        release.GENERATOR_BOOTSTRAP,
                        str(verify),
                    ],
                    cwd=project,
                    capture_output=True,
                    timeout=60,
                    check=False,
                    env=release.child_environment(),
                )
                self.assertEqual(0, result.returncode, result.stderr.decode(errors="replace"))
                print(
                    f"History {source} -> {target} {'+'.join(selection)}: "
                    f"{len(plan['actions'])} actions, rollback/apply/verify passed",
                    flush=True,
                )


class VersionedUpdateTests(unittest.TestCase):
    @staticmethod
    def install_first_interrupted_action(project, journal, plan):
        action = dict(next(item for item in plan["actions"] if item["path"] == "README.md"))
        update.replace_file(project, action["path"], action["after"])
        # A 1.1.3 journal identifies an installed file by its former staging identity.
        action["temporaryIdentity"] = update.observe_file(project / action["path"])[1]
        update.journal_write(journal, {"state": "pending", "actions": [action], "started": 1})

    @classmethod
    def setUpClass(cls):
        scratch = ROOT / "builds/tmp/tests"
        scratch.mkdir(parents=True, exist_ok=True)
        temporary = tempfile.TemporaryDirectory(dir=scratch)
        cls.addClassCleanup(temporary.cleanup)
        cls.root = Path(temporary.name)
        cls.catalog = cls.root / "catalog"
        shutil.copytree(ROOT / "src/base-tmpl", cls.catalog / "src/base-tmpl")
        shutil.copytree(
            ROOT / "tools/generators",
            cls.catalog / "tools/generators",
            ignore=shutil.ignore_patterns("__pycache__"),
        )
        shared = cls.catalog / "tools/scripts"
        shared.mkdir()
        shutil.copyfile(ROOT / "tools/scripts/template_receipt.py", shared / "template_receipt.py")
        shutil.copyfile(ROOT / "tools/scripts/template_paths.py", shared / "template_paths.py")
        shutil.copyfile(ROOT / "tools/scripts/verify_template.py", shared / "verify_template.py")
        shutil.copytree(ROOT / "make", cls.catalog / "make")
        shutil.copyfile(ROOT / ".gitattributes", cls.catalog / ".gitattributes")
        cls.document = cls.catalog / "src/base-tmpl/README.md"
        cls.document.write_text("First\n\nSecond\n\nThird\n\nFourth\n\nFifth\n")
        guide = cls.document.parent / "docs/Guide.md"
        guide.write_text("Original guide\n\nUsage\n\nProject notes\n", encoding="utf-8")
        (cls.catalog / "VERSION").write_text("1.0.0\n")
        # Model receipts produced before the 1.1.0 transition.
        tooling = cls.catalog / "tools/generators/manifest.py"
        current_tooling = tooling.read_text(encoding="utf-8")
        tooling.write_text(
            current_tooling.replace(
                '"generation": template_receipt.compact_generation(generation, profiles),',
                '"generation": generation,',
            ),
            encoding="utf-8",
        )
        git(cls.catalog, "init", "-q")
        track(cls.catalog, "old fixture")
        git(cls.catalog, "tag", "v1.0.0")
        tooling.write_text(current_tooling, encoding="utf-8")
        cls.document.write_text("New first\n\nSecond\n\nThird\n\nFourth\n\nFifth\n")
        (cls.document.parent / "CODESTYLE.md").write_text("New fixture code style\n")
        manifest = cls.document.parent / ".template/template.json"
        payload = json.loads(manifest.read_text(encoding="utf-8"))
        payload["pathRequirements"].append(
            {"path": "docs/notes.md", "kind": "file", "status": "optional"}
        )
        manifest.write_text(json.dumps(payload), encoding="utf-8")
        (cls.catalog / "VERSION").write_text("1.1.0\n")
        track(cls.catalog, "new fixture")
        git(cls.catalog, "tag", "v1.1.0")
        payload["pathRequirements"].append(
            {"path": "docs/release-note.md", "kind": "file", "status": "required"}
        )
        manifest.write_text(json.dumps(payload), encoding="utf-8")
        (cls.document.parent / "docs/release-note.md").write_text("Fixture release notes\n")
        (cls.catalog / "VERSION").write_text("1.2.0\n")
        track(cls.catalog, "fixture with a new required path")
        git(cls.catalog, "tag", "v1.2.0")
        intermediate = guide.with_name("guide-staging.md")
        revised = guide.with_name("guide.md")
        for source, target in ((guide, intermediate), (intermediate, revised)):
            git(
                cls.catalog,
                "mv",
                source.relative_to(cls.catalog).as_posix(),
                target.relative_to(cls.catalog).as_posix(),
            )
        revised.write_text("Revised guide\n\nUsage\n\nProject notes\n", encoding="utf-8")
        (cls.catalog / "VERSION").write_text("1.3.0\n")
        track(cls.catalog, "fixture with a case-only rename")
        git(cls.catalog, "tag", "v1.3.0")

    def project(self, name, *, adopted=False, conflict=False, extra_paths=()):
        folder = self.root / name
        command = [
            sys.executable,
            str(self.catalog / "tools/generators/generate_repository.py"),
            "--profile",
            "base",
            "--name",
            "Demo",
            "--destination",
            str(folder),
            "--catalog-version",
            "1.0.0",
        ]
        result = subprocess.run(
            command,
            capture_output=True,
            check=False,
        )
        self.assertEqual(0, result.returncode, result.stderr.decode(errors="replace"))
        (folder / "user.txt").write_text("project state")
        for path in extra_paths:
            fixture = update.filesystem_path(folder / path)
            fixture.parent.mkdir(exist_ok=True, parents=True)
            fixture.write_bytes(b"untouched\n")
        document = folder / "README.md"
        old, new = ("First", "Edited first") if conflict else ("Fifth", "Edited fifth")
        document.write_text(document.read_text().replace(old, new))
        if adopted:
            receipt = folder / "templates.json"
            value = json.loads(receipt.read_text())
            value["managedPaths"] = ["README.md"]
            receipt.write_bytes(update.encoded(value))
        git(folder, "init", "-q")
        track(folder, "project fixture")
        return folder

    def cli(self, *args):
        with patch.object(update, "prepare_plan", side_effect=self.real_plan):
            return update.main([str(arg) for arg in args])

    def real_plan(self, *args):
        # Import the original implementation through the bound reference.
        return self.prepare(*args, catalog=self.catalog)

    prepare = staticmethod(update.prepare_plan)

    def saved_plan(self, project):
        self.assertEqual(0, self.cli("plan", project, "--to", "1.1.0"))
        return next((project / ".tmp/template-update").glob("*/plan.json"))

    def test_apply_merges_committed_project_edits(self):
        project = self.project("generated")
        history = git(project, "log", "--format=%s")
        plan = self.saved_plan(project)
        self.assertEqual(0, self.cli("apply", project, "--plan", plan))
        readme = (project / "README.md").read_text()
        self.assertIn("New first", readme)
        self.assertIn("Edited fifth", readme)
        if os.name == "nt":
            self.assertIn(b"New first\r\n", (project / "README.md").read_bytes())
        self.assertEqual("project state", (project / "user.txt").read_text())
        self.assertEqual("1.1.0", update.read_receipt(project)[1])
        receipt = json.loads((project / "templates.json").read_text(encoding="utf-8"))
        self.assertIn(
            {"path": "docs/notes.md", "kind": "file", "status": "optional"},
            receipt["contract"]["pathRequirements"],
        )
        self.assertEqual(history, git(project, "log", "--format=%s"))
        self.assertEqual("", git(project, "diff", "--cached", "--name-only"))
        self.assertEqual(2, len(list((project / "reports/template-update").glob("*/report.md"))))

    def test_adopted_scope_and_recover(self):
        project = self.project("adopted", adopted=True)
        scratch = self.root / "recover-plan"
        scratch.mkdir()
        plan = self.real_plan(project, "1.1.0", scratch)
        before = (project / "README.md").read_bytes()
        unmanaged = (project / "CODESTYLE.md").read_bytes()
        self.assertEqual(
            ["README.md", "templates.json"], [item["path"] for item in plan["actions"]]
        )
        with update.transaction(project) as journal:
            self.install_first_interrupted_action(project, journal, plan)
        self.assertEqual(0, self.cli("recover", project))
        self.assertEqual(before, (project / "README.md").read_bytes())
        self.assertEqual("1.0.0", update.read_receipt(project)[1])
        self.assertEqual(unmanaged, (project / "CODESTYLE.md").read_bytes())

    def test_compact_receipt_migrates_an_adopted_base(self):
        project = self.project("compact", adopted=True)
        path = project / "templates.json"
        before = json.loads(path.read_bytes())
        self.assertIn("apiappName", before["generation"])
        self.assertIn("workerappName", before["generation"])
        self.assertIn("versions", before["generation"])
        plan = self.saved_plan(project)
        report = next((project / "reports/template-update").glob("*/report.md"))
        for field in ("apiappName", "workerappName", "versions"):
            self.assertIn(f"`generation.{field}`", report.read_text(encoding="utf-8"))
        self.assertEqual(0, self.cli("apply", project, "--plan", plan))
        after = json.loads(path.read_bytes())
        self.assertEqual(
            {"mode": "profiles", "name": "Demo", "profiles": ["base"]}, after["generation"]
        )
        self.assertEqual(before["managedPaths"], after["managedPaths"])
        result = subprocess.run(
            [sys.executable, "tools/scripts/verify_template.py"],
            cwd=project,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, result.returncode, result.stderr)

    def test_apply_remains_successful_when_report_write_fails(self):
        project = self.project("report-failure")
        plan = self.saved_plan(project)
        with patch.object(update, "report", side_effect=PermissionError("read-only reports")):
            error = io.StringIO()
            with redirect_stderr(error):
                self.assertEqual(0, self.cli("apply", project, "--plan", plan))
        self.assertIn("Update completed", error.getvalue())
        self.assertEqual("1.1.0", update.read_receipt(project)[1])

    def test_planned_ignore_changes_are_checked_before_writes(self):
        project = self.project("future-ignore-rules")
        scratch = self.root / "future-ignore"
        scratch.mkdir()
        before = update.file_state(project, ".gitignore")
        for rule, conflict in (("!unrelated", False), ("!/reports/", True)):
            after = {
                **before,
                "data": base64.b64encode(update.data(before) + f"\n{rule}\n".encode()).decode(),
            }
            plan = {
                "actions": [{"path": ".gitignore", "before": before, "after": after}],
                "conflicts": [],
            }
            preview = scratch / str(conflict)
            preview.mkdir()
            update.verify_future_ignores(
                project, plan, preview, (".tmp/template-update/fixture/", "reports/a/report.md")
            )
            self.assertEqual(conflict, bool(plan["conflicts"]))
            self.assertEqual(before, update.file_state(project, ".gitignore"))

    def test_unknown_receipt_field_has_a_diagnostic(self):
        project = self.project("unknown-field")
        path = project / "templates.json"
        value = json.loads(path.read_bytes())
        value["generation"]["unrecognized"] = "project value"
        path.write_bytes(update.encoded(value))
        with self.assertRaisesRegex(ValueError, "generation.unrecognized"):
            update.read_receipt(project)

    def test_replay_preserves_only_effective_name_and_version_overrides(self):
        versions = {
            **DEFAULT_VERSIONS,
            "DotnetSdkVersion": "10.0.301",
            "PythonVersion": "3.13.1",
            "UnityVersion": "6000.3.29f1",
        }
        cases = (
            (
                ["net-apiapp", "net-workerapp", "net-unity"],
                {"base", "net", "net-apiapp", "net-workerapp", "net-unity"},
                {
                    "--apiapp-name": "Custom.Api",
                    "--workerapp-name": "Custom.Worker",
                    "--dotnet-sdk-version": "10.0.301",
                    "--target-framework": "net10.0",
                    "--unity-version": "6000.3.29f1",
                },
            ),
            (
                ["python-library"],
                {"base", "python", "python-library"},
                {"--python-version": "3.13.1"},
            ),
        )
        for selected, applied, expected in cases:
            with self.subTest(profiles=selected):
                receipt = metadata(
                    "1.1.0",
                    {
                        "mode": "profiles",
                        "name": "Demo",
                        "profiles": selected,
                        "apiappName": "Custom.Api",
                        "workerappName": "Custom.Worker",
                        "versions": versions,
                    },
                    applied,
                    requirements=[
                        {"path": name, "kind": kind, "status": "required"}
                        for name, kind in update.template_receipt.minimum_contract(
                            {"name": "Demo"}, False
                        ).items()
                    ],
                )
                pairs = iter(replay_arguments(receipt))
                arguments = {
                    flag: value
                    for flag, value in zip(pairs, pairs, strict=True)
                    if flag not in {"--name", "--profile", "--with-profile"}
                }
                self.assertEqual(expected, arguments)

    def test_recover_preserves_unstarted_edits_and_unowned_temporary_paths(self):
        project = self.root / "unstarted-recovery"
        project.mkdir()
        first = project / "first.txt"
        second = project / "second.txt"
        third = project / "third.txt"
        for path in (first, second, third):
            path.write_bytes(b"before")
        journal = self.root / "unstarted-recovery.json"
        actions = []
        for path in (first, second, third):
            before = update.file_state(project, path.name)
            actions.append(
                {
                    "path": path.name,
                    "before": before,
                    "after": {**before, "data": base64.b64encode(b"after").decode()},
                }
            )
        replace = update.replace_file

        def fail(root, path, *args, **kwargs):
            if path == second.name:
                temp = kwargs["temporary"]
                temp.write_bytes(b"foreign file at reserved path")
                third.write_bytes(b"independent edit")
                raise OSError("fixture interruption")
            return replace(root, path, *args, **kwargs)

        with patch.object(update, "replace_file", side_effect=fail), self.assertRaises(OSError):
            update.apply_actions(project, journal, actions)
        record = json.loads(journal.read_bytes())
        reserved = project / record["actions"][1]["temporary"]
        self.assertEqual(2, record["started"])
        update.recover(project, journal)
        self.assertEqual(b"before", first.read_bytes())
        self.assertEqual(b"before", second.read_bytes())
        self.assertEqual(b"independent edit", third.read_bytes())
        self.assertEqual(b"foreign file at reserved path", reserved.read_bytes())
        self.assertFalse(journal.exists())

    def test_recover_removes_only_journaled_temporary_files(self):
        project = self.project("interrupted-write")
        before = update.file_state(project, "README.md")
        unrelated = ".template-write-" + "1" * 32
        (project / unrelated).write_bytes(b"unrelated file")
        child = """
import base64
import os
import sys
from pathlib import Path
from tools.generators import update_repository as update

root = Path(sys.argv[1])
replace = os.replace
def interrupt(source, destination):
    if update.template_paths.logical_path(destination) == root / "README.md":
        os._exit(17)
    replace(source, destination)
os.replace = interrupt
before = update.file_state(root, "README.md")
after = {**before, "data": base64.b64encode(b"new contents").decode()}
with update.transaction(root) as journal:
    update.apply_actions(root, journal, [{"path": "README.md", "before": before, "after": after}])
"""
        result = subprocess.run([sys.executable, "-c", child, str(project)], check=False)
        self.assertEqual(17, result.returncode)
        journal = project / ".git" / update.STATE / "journal.json"
        marker = json.loads(journal.read_bytes())["actions"][0]["temporary"]
        self.assertTrue((project / marker).is_file())
        self.assertEqual(0, self.cli("recover", project))
        self.assertFalse((project / marker).exists())
        self.assertTrue((project / unrelated).exists())
        self.assertEqual(before, update.file_state(project, "README.md"))

    def test_plan_requires_ignored_scratch_and_report_before_writing(self):
        for directory in (".tmp", "reports"):
            with self.subTest(directory=directory):
                project = self.project(f"plan-unignored-{directory}")
                with (project / ".gitignore").open("a", encoding="utf-8") as stream:
                    stream.write(f"\n!/{directory}/\n")
                track(project, "disable one updater ignore")
                error = io.StringIO()
                with redirect_stderr(error), self.assertRaises(SystemExit) as exit_status:
                    self.cli("plan", project, "--to", "1.1.0")
                self.assertEqual(1, exit_status.exception.code)
                self.assertIn(
                    f"Updater output must be ignored by Git: {directory}/", error.getvalue()
                )
                self.assertFalse((project / ".tmp").exists())
                self.assertFalse((project / "reports").exists())
                self.assertFalse((project / ".git" / update.STATE).exists())
                self.assertEqual("", git(project, "status", "--porcelain"))

    def test_apply_checks_ignore_without_writing_or_locking(self):
        for directory in (".tmp", "reports"):
            with self.subTest(directory=directory):
                project = self.project(f"apply-unignored-{directory}")
                plan = self.saved_plan(project)
                with (project / ".gitignore").open("a", encoding="utf-8") as stream:
                    stream.write(f"\n!/{directory}/\n")
                before = sorted(path.relative_to(project) for path in project.rglob("*"))
                error = io.StringIO()
                with redirect_stderr(error), self.assertRaises(SystemExit) as exit_status:
                    self.cli("apply", project, "--plan", plan)
                self.assertEqual(1, exit_status.exception.code)
                self.assertIn(
                    f"Updater output must be ignored by Git: {directory}/", error.getvalue()
                )
                self.assertEqual(
                    before, sorted(path.relative_to(project) for path in project.rglob("*"))
                )
                self.assertFalse((project / ".git" / update.STATE).exists())
                self.assertEqual("1.0.0", update.read_receipt(project)[1])

    def test_recover_restores_when_it_cannot_write_report(self):
        for problem in ("unignored", "occupied"):
            with self.subTest(problem=problem):
                project = self.project(f"recover-{problem}")
                scratch = self.root / f"prepare-{problem}"
                scratch.mkdir()
                plan = self.real_plan(project, "1.1.0", scratch)
                before = (project / "README.md").read_bytes()
                with update.transaction(project) as journal:
                    self.install_first_interrupted_action(project, journal, plan)
                if problem == "occupied":
                    (project / "reports").write_text("user contents", encoding="utf-8")
                else:
                    with (project / ".gitignore").open("a", encoding="utf-8") as stream:
                        stream.write("\n!/reports/\n")
                error = io.StringIO()
                with redirect_stderr(error):
                    self.assertEqual(0, self.cli("recover", project))
                self.assertIn("could not write its report", error.getvalue())
                self.assertFalse((project / "reports" / "template-update").exists())
                if problem == "occupied":
                    self.assertEqual(
                        "user contents", (project / "reports").read_text(encoding="utf-8")
                    )
                self.assertEqual(before, (project / "README.md").read_bytes())
                self.assertFalse(journal.exists())

    def test_recover_removes_only_new_empty_parent_directories(self):
        project = self.root / "directory-recovery"
        project.mkdir()
        (project / "preexisting").mkdir()
        new_file = {"data": base64.b64encode(b"fixture\n").decode(), "executable": False}
        paths = ("new/nested/file.txt", "keep/file.txt", "preexisting/file.txt", "unused/file.txt")
        actions = [{"path": path, "before": None, "after": new_file} for path in paths]
        journal = self.root / "directory-recovery.json"
        original = update.replace_file

        def interrupt(root, path, *args, **kwargs):
            if path == "preexisting/file.txt":
                raise OSError("fixture interruption")
            return original(root, path, *args, **kwargs)

        with (
            patch.object(update, "replace_file", side_effect=interrupt),
            self.assertRaisesRegex(OSError, "fixture interruption"),
        ):
            update.apply_actions(project, journal, actions)
        recorded = json.loads(journal.read_text(encoding="utf-8"))
        self.assertEqual({"keep", "new", "new/nested"}, set(recorded["createdDirectories"]))
        (project / "keep/foreign.txt").touch()
        (project / "unused").mkdir()
        update.recover(project, journal)
        self.assertFalse((project / "new").exists())
        self.assertTrue((project / "preexisting").is_dir())
        self.assertTrue((project / "unused").is_dir())
        self.assertEqual(["foreign.txt"], [path.name for path in (project / "keep").iterdir()])
        self.assertFalse(journal.exists())

    @unittest.skipIf(os.name == "nt", "POSIX file permissions")
    def test_apply_and_recover_preserve_local_permissions(self):
        project = self.project("private-readme")
        readme = project / "README.md"
        readme.chmod(0o600)
        saved = self.saved_plan(project)
        self.assertEqual(0, self.cli("apply", project, "--plan", saved))
        self.assertIn("New first", readme.read_text(encoding="utf-8"))
        self.assertEqual(0o600, readme.stat().st_mode & 0o777)
        before = update.file_state(project, "README.md")
        after = {**before, "data": base64.b64encode(b"interrupted update").decode()}
        journal = self.root / "private-readme-journal.json"
        original = update.journal_write

        def interrupt(path, record):
            if record["state"] == "complete":
                raise OSError("fixture interruption")
            return original(path, record)

        with (
            patch.object(update, "journal_write", side_effect=interrupt),
            self.assertRaisesRegex(OSError, "fixture interruption"),
        ):
            update.apply_actions(
                project, journal, [{"path": "README.md", "before": before, "after": after}]
            )
        update.recover(project, journal)
        self.assertEqual(before, update.file_state(project, "README.md"))

    def test_case_only_rename_applies_and_updates_managed_paths(self):
        project = self.project("case-rename", adopted=True)
        receipt = project / "templates.json"
        payload = json.loads(receipt.read_bytes())
        payload["managedPaths"] = ["docs/Guide.md", "docs/release-note.md"]
        receipt.write_bytes(update.encoded(payload))
        guide = project / "docs/Guide.md"
        guide.write_text("Original guide\n\nUsage\n\nLocal project notes\n", encoding="utf-8")
        track(project, "managed guide with local notes")
        self.assertEqual(0, self.cli("plan", project, "--to", "1.3.0"))
        (plan,) = (project / ".tmp/template-update").glob("*/plan.json")
        planned = json.loads(plan.read_bytes())
        self.assertEqual("docs/Guide.md", planned["actions"][0]["from"])
        self.assertEqual(0, self.cli("apply", project, "--plan", plan))
        self.assertEqual({"guide.md"}, update.case_siblings(project, "docs/Guide.md"))
        self.assertEqual(
            "Revised guide\n\nUsage\n\nLocal project notes\n",
            (project / "docs/guide.md").read_text(encoding="utf-8"),
        )
        self.assertEqual(
            ["docs/guide.md", "docs/release-note.md"],
            json.loads(receipt.read_bytes())["managedPaths"],
        )

    def test_case_only_rename_recovers_before_or_after_installation(self):
        project = self.root / "rename-recovery"
        project.mkdir()
        source = project / "Guide.md"
        source.write_bytes(b"old guide")
        before = update.file_state(project, source.name)
        after = {**before, "data": base64.b64encode(b"updated guide").decode()}
        actions = [{"path": "guide.md", "from": "Guide.md", "before": before, "after": after}]
        journal = self.root / "rename-recovery.json"
        original = update.replace_file

        for install in (False, True):
            with self.subTest(installed=install):

                def interrupt(*args, install=install, **kwargs):
                    if install:
                        original(*args, **kwargs)
                    raise OSError("fixture interruption")

                with (
                    patch.object(update, "replace_file", side_effect=interrupt),
                    self.assertRaisesRegex(OSError, "fixture interruption"),
                ):
                    update.apply_actions(project, journal, actions)
                update.recover(project, journal)
                self.assertEqual(["Guide.md"], [path.name for path in project.iterdir()])
                self.assertEqual(before, update.file_state(project, source.name))

    def test_report_missing_unmanaged_path_required_by_target(self):
        project = self.project("missing-path", adopted=True)
        self.assertEqual(2, self.cli("plan", project, "--to", "1.2.0"))
        (report,) = (project / "reports/template-update").glob("*/report.md")
        self.assertIn("docs/release-note.md", report.read_text(encoding="utf-8"))
        self.assertEqual("1.0.0", update.read_receipt(project)[1])
        self.assertFalse((project / "docs/release-note.md").exists())

    def test_make_exposes_update_lifecycle(self):
        length = update.template_paths.windows_length
        # Reuse the same project and history, moving it between probe locations.
        leaves = [Path("x" * size) for size in (4, 44, 59, 99, 125)]
        original = self.project("make-fixture", extra_paths=leaves)
        for size in (200, 245, 255):
            with self.subTest(root_units=size):
                parent = self.root / "проект с пробелом"
                while length(parent) < size - 28:
                    parent /= "deep_directory"
                self.assertLess(length(parent), size - 1, "Use a shorter test checkout")
                project = parent / ("p" * (size - length(parent) - 1))
                update.filesystem_path(parent).mkdir(parents=True, exist_ok=True)
                update.filesystem_path(original).rename(update.filesystem_path(project))
                try:
                    self.check_make_lifecycle(project, leaves)
                finally:
                    update.filesystem_path(project).rename(update.filesystem_path(original))

    def check_make_lifecycle(self, project, leaves):
        length = update.template_paths.windows_length
        physical = update.filesystem_path(project)
        journal = project / ".git" / update.STATE / "journal.json"
        command = [
            "make",
            "-f",
            "make/Makefile",
            f"PYTHON={sys.executable}",
            f"PROJECT={project}",
        ]

        def run(target, *arguments, inaccessible=False):
            result = subprocess.run(
                [*command, target, *arguments],
                cwd=self.catalog,
                capture_output=True,
                check=False,
            )
            diagnostic = result.stderr.decode(errors="replace")
            if inaccessible:
                self.assertNotEqual(0, result.returncode)
                self.assertIn("UTF-16 units", diagnostic)
                self.assertFalse(update.filesystem_path(journal).exists())
                return
            self.assertEqual(0, result.returncode, diagnostic)

        try:
            self.assertEqual(project, update.project_root(project))
        except update.template_paths.GitPathError as error:
            if os.name != "nt" or length(project) <= 200 or "UTF-16 units" not in str(error):
                raise
            plans = list(physical.glob(".tmp/template-update/*/plan.json"))
            run("update-plan", "TO=1.1.0", inaccessible=True)
            self.assertEqual(plans, list(physical.glob(".tmp/template-update/*/plan.json")))
            print(f"Confirmed refusal before writes at {length(project)} UTF-16 units: {error}")
            return
        previous = set(physical.glob(".tmp/template-update/*/plan.json"))
        with update.replay_workspace(project, catalog=self.catalog) as scratch:
            replay = Path(scratch)
            entry = replay / "target/catalog/tools/generators/generate_repository.py"
            print(
                f"Updater paths {sys.platform} (UTF-16): Make PROJECT={length(project)}, "
                f"Python={length(sys.executable)}, Git -C={length(project)}, "
                f"replay={length(replay)}, generator={length(entry)}, "
                f"journal={length(journal)}, children={[length(project / leaf) for leaf in leaves]}"
            )
        run("update-plan", "TO=1.1.0")
        (plan,) = set(physical.glob(".tmp/template-update/*/plan.json")) - previous
        saved = json.loads(plan.read_bytes())
        self.assertEqual(str(project), saved["project"])
        if os.name == "nt":
            saved["project"] = str(physical)
            plan.write_bytes(update.encoded(saved))
        print(f"Updater Make PLAN={length(plan)} UTF-16 units")
        self.assertEqual("", git(project, "status", "--porcelain", "--untracked-files=all"))
        original = (physical / "README.md").read_bytes()
        with update.transaction(project) as current:
            self.install_first_interrupted_action(project, current, saved)
        self.assertTrue(update.filesystem_path(journal).exists())
        run("update-recover")
        self.assertEqual(original, (physical / "README.md").read_bytes())
        self.assertFalse(update.filesystem_path(journal).exists())
        run("update-apply", f"PLAN={update.template_paths.logical_path(plan)}")
        self.assertEqual("1.1.0", update.read_receipt(project)[1])
        content = (physical / "README.md").read_text(encoding="utf-8")
        self.assertIn("New first", content)
        self.assertIn("Edited fifth", content)
        for leaf in leaves:
            self.assertEqual(b"untouched\n", (physical / leaf).read_bytes())
        subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "-X",
                "utf8",
                "-c",
                release.GENERATOR_BOOTSTRAP,
                str(physical / "tools/scripts/verify_template.py"),
            ],
            cwd=project,
            check=True,
            env=release.child_environment(),
        )
        # Restore the fixture to exercise the same plan under the next root length.
        undo = [
            {"path": item["path"], "before": item["after"], "after": item["before"]}
            for item in reversed(saved["actions"])
        ]
        with update.transaction(project) as current:
            update.apply_actions(project, current, undo)
        self.assertEqual("", git(project, "status", "--porcelain", "--untracked-files=all"))

    def test_conflict_missing_tag_and_stale_plan(self):
        project = self.project("conflict", conflict=True)
        self.assertEqual(2, self.cli("plan", project, "--to", "1.1.0"))
        destination = self.root / "missing-tag" / "result"
        with (
            patch.object(release, "CATALOG", self.catalog),
            self.assertRaisesRegex(ValueError, "unavailable"),
        ):
            release.generate("9.9.9", destination, [])
        self.assertFalse(destination.parent.exists())
        project = self.project("stale")
        plan = self.saved_plan(project)
        readme = project / "README.md"
        readme.write_text(readme.read_text().replace("Edited fifth", "Committed after review"))
        track(project, "managed file changed after plan")
        with self.assertRaises(SystemExit) as error:
            self.cli("apply", project, "--plan", plan)
        self.assertEqual(1, error.exception.code)
        self.assertEqual("1.0.0", update.read_receipt(project)[1])

    def test_apply_accepts_unrelated_committed_changes(self):
        project = self.project("unrelated-change")
        plan = self.saved_plan(project)
        saved = json.loads(plan.read_bytes())
        self.assertEqual(3, saved["schemaVersion"])
        self.assertEqual(("1.0.0", "1.1.0"), (saved["source"], saved["target"]))
        self.assertEqual(
            {
                "schemaVersion",
                "project",
                "source",
                "target",
                "actions",
                "conflicts",
                "removed_fields",
            },
            set(saved),
        )
        if os.name != "nt":
            self.assertEqual(0o600, plan.stat().st_mode & 0o777)
        (project / "user.txt").write_text("committed after review", encoding="utf-8")
        track(project, "unrelated file changed after plan")
        self.assertEqual(0, self.cli("apply", project, "--plan", plan))
        self.assertEqual("1.1.0", update.read_receipt(project)[1])
        self.assertEqual(
            "committed after review", (project / "user.txt").read_text(encoding="utf-8")
        )

    def test_old_plan_requires_replanning(self):
        project = self.project("old-plan")
        path = self.saved_plan(project)
        path.write_bytes(update.encoded({"target": "1.1.0", "identity": "legacy"}))
        with redirect_stderr(io.StringIO()) as output, self.assertRaises(SystemExit) as error:
            self.cli("apply", project, "--plan", path)
        self.assertEqual(1, error.exception.code)
        self.assertIn("Unsupported update plan format; run plan again", output.getvalue())
        self.assertEqual("1.0.0", update.read_receipt(project)[1])
