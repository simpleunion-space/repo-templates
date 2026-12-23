"""Exercise local release replay, project updates and interruption recovery."""

import base64
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from itertools import batched
from pathlib import Path
from unittest.mock import patch

from tools.generators import release
from tools.generators import update_repository as update
from tools.generators.manifest import DEFAULT_VERSIONS, metadata, replay_arguments

ROOT = Path(__file__).resolve().parents[1]


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args]).decode().strip()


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


class VersionedUpdateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = ROOT / ".tmp"
        scratch.mkdir(exist_ok=True)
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

    def project(self, name, *, adopted=False, conflict=False):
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
            update.atomic_write(
                journal, update.encoded({"state": "pending", "actions": plan["actions"]})
            )
            action = plan["actions"][0]
            update.replace_file(project, action["path"], action["after"])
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
                arguments = {
                    flag: value
                    for flag, value in batched(replay_arguments(receipt), 2)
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
    if destination == root / "README.md":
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
                    update.atomic_write(
                        journal, update.encoded({"state": "pending", "actions": plan["actions"]})
                    )
                    action = next(item for item in plan["actions"] if item["path"] == "README.md")
                    update.replace_file(project, action["path"], action["after"])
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
        project = self.project("проект с пробелом")
        command = [
            "make",
            "-f",
            "make/Makefile",
            f"PYTHON={sys.executable}",
            f"PROJECT={project}",
        ]

        def run(target, *arguments):
            result = subprocess.run(
                [*command, target, *arguments],
                cwd=self.catalog,
                capture_output=True,
                check=False,
            )
            self.assertEqual(0, result.returncode, result.stderr.decode(errors="replace"))

        run("update-plan", "TO=1.1.0")
        (plan,) = (project / ".tmp/template-update").glob("*/plan.json")
        run("update-apply", f"PLAN={plan}")
        self.assertEqual("1.1.0", update.read_receipt(project)[1])
        run("update-recover")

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
