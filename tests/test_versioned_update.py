"""Exercise local release replay, project updates and interruption recovery."""

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

from tools.generators import release
from tools.generators import update_repository as update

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
        shutil.copytree(ROOT / "make", cls.catalog / "make")
        shutil.copyfile(ROOT / ".gitattributes", cls.catalog / ".gitattributes")
        cls.document = cls.catalog / "src/base-tmpl/README.md"
        cls.document.write_text("First\n\nSecond\n\nThird\n\nFourth\n\nFifth\n")
        (cls.catalog / "VERSION").write_text("1.0.0\n")
        git(cls.catalog, "init", "-q")
        track(cls.catalog, "old fixture")
        git(cls.catalog, "tag", "v1.0.0")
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
        head = git(project, "rev-parse", "HEAD")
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
        self.assertEqual(head, git(project, "rev-parse", "HEAD"))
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
        with self.assertRaisesRegex(ValueError, "unavailable"):
            release.tag_commit(self.catalog, "9.9.9")
        project = self.project("stale")
        plan = self.saved_plan(project)
        (project / "user.txt").write_text("committed after review")
        track(project, "changed after plan")
        with self.assertRaises(SystemExit) as error:
            self.cli("apply", project, "--plan", plan)
        self.assertEqual(1, error.exception.code)
        self.assertEqual("1.0.0", update.read_receipt(project)[1])
