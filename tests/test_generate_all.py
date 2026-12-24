"""Verify the generation-only Make target and its shared full-run cases."""

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.build_catalog import PROFILES
from tools.generators import generate_all
from tools.generators.profile_sets import selections
from tools.scripts import layout
from tools.scripts.build_output import lock_build

ROOT = Path(__file__).resolve().parents[1]


class GenerateAllTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(
            self.enterContext(tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests"))
        )

    def test_make_target_only_invokes_preview(self):
        command = ["make", "-n", "-f", "make/Makefile", "generate-all"]
        lines = subprocess.check_output(command, cwd=ROOT, text=True).strip().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].endswith("-m tools.generators.generate_all"))

    def test_previews_replace_the_full_set_and_invalidate_previous_links(self):
        cases = selections()
        self.assertEqual(list(cases), [*PROFILES, "net-all", "python-all"])
        self.assertEqual(len(cases), 22)
        for branch in ("net", "python"):
            first, *rest = [p for p in PROFILES if p.startswith(branch + "-")]
            self.assertEqual(
                cases[branch + "-all"],
                [f"PROFILE={first}", f"WITH_PROFILES={','.join(rest)}"],
            )
        env = {
            "UNITY_ENV_FILE": "absent",
            "GITHUB_API_TOKEN": "fixture",
            "MAKEFLAGS": "COMPONENTS=unexpected",
            "CATALOG_VERSION": "0.0.0",
        }

        def create(command, **kw):
            Path(command[-1].split("=", 1)[1]).mkdir()

        with patch.object(generate_all, "run_command", side_effect=create) as run:
            first_run = generate_all.generate_all(self.root, env)
            sentinel = first_run / "notes"
            sentinel.write_text("keep", encoding="utf-8")
            summary = self.root / "reports/full.md"
            self.assertFalse(summary.exists())
            summary.parent.mkdir(exist_ok=True)
            summary.write_text("PASS\n## Журналы\n[test](../old)\n", encoding="utf8")
            second_run = generate_all.generate_all(self.root, env)
        self.assertEqual(first_run, second_run)
        self.assertFalse(sentinel.exists())
        self.assertIn("Проекты пересозданы после проверки", summary.read_text(encoding="utf8"))
        self.assertNotIn("../old", summary.read_text(encoding="utf8"))
        self.assertEqual(run.call_count, 2 * len(cases))
        for work in (first_run, second_run):
            self.assertEqual(work.parent, self.root / "builds")
            for name, args in cases.items():
                call = run.call_args_list.pop(0)
                self.assertEqual(call.args[0][:4], ["make", "-f", "make/Makefile", "generate"])
                self.assertEqual(call.args[0][4:-2], args)
                self.assertEqual(
                    call.args[0][-1],
                    f"DESTINATION={self.root / 'builds/tmp/generation/next/projects' / name}",
                )
                self.assertTrue(call.kwargs["check"])
                self.assertTrue(env.keys().isdisjoint(call.kwargs["env"]))

    def test_failure_identifies_the_case_and_preserves_completed_projects(self):
        def generate(command, **kwargs):
            destination = Path(command[-1].split("=", 1)[1])
            if destination.name == "net":
                raise subprocess.CalledProcessError(2, command)
            destination.mkdir()

        marker = self.root / "builds/projects/base/file"
        marker.parent.mkdir(parents=True)
        marker.write_bytes(b"old")
        summary = self.root / "reports/full.md"
        summary.parent.mkdir()
        summary.write_bytes(b"unchanged")
        with (
            patch.object(generate_all, "run_command", side_effect=generate),
            self.assertRaisesRegex(ValueError, "Generation failed for net in"),
        ):
            generate_all.generate_all(self.root, {})
        self.assertEqual(b"old", marker.read_bytes())
        self.assertEqual(b"unchanged", summary.read_bytes())

    def test_project_set_recovers_between_moves_without_losing_summary(self):
        old = self.root / "builds/projects/base"
        old.mkdir(parents=True)
        (old / "local").write_bytes(b"edited")
        report = self.root / "reports/full.md"
        report.parent.mkdir()
        report.write_bytes(b"PASS")

        def stop_after_backup(src, dst):
            layout.move_output(src, dst)
            raise KeyboardInterrupt

        with (
            patch.object(generate_all, "move_output", side_effect=stop_after_backup),
            self.assertRaises(KeyboardInterrupt),
            generate_all.project_session(self.root),
            generate_all.stage_projects(self.root, old.parent) as stage,
        ):
            (stage / "fresh").mkdir()
        self.assertEqual(b"edited", (old / "local").read_bytes())
        self.assertEqual(b"PASS", report.read_bytes())
        with generate_all.project_session(self.root), self.assertRaises(ValueError):
            generate_all.generate_all(self.root, {})

    def test_windows_access_denied_identifies_locks_and_keeps_old_set(self):
        projects = self.root / "builds/projects"
        projects.mkdir(parents=True)
        marker = projects / "local"
        marker.write_bytes(b"edited")
        failure = PermissionError("directory busy")
        failure.winerror = 5

        with (
            patch.object(generate_all, "move_output", side_effect=failure),
            self.assertRaisesRegex(ValueError, "Unity Editor.*Docker bind mounts"),
            generate_all.project_session(self.root),
            generate_all.stage_projects(self.root, projects) as stage,
        ):
            (stage / "fresh").mkdir()
        self.assertEqual(b"edited", marker.read_bytes())
        self.assertFalse((self.root / "builds/tmp/generation").exists())
        self.assertFalse((self.root / "builds/tmp/generation.json").exists())

    def test_hard_interruption_restores_projects_and_cleans_only_recorded_stage(self):
        area = layout.workspace(self.root)
        projects = self.root / "builds/projects"
        projects.mkdir()
        (projects / "local").write_bytes(b"edited")
        stage = area / "generation/next/projects"
        stage.mkdir(parents=True)
        (stage / "fresh").mkdir()
        record = {
            "old": generate_all.directory_id(projects),
            "new": generate_all.directory_id(stage),
        }
        journal = area / "generation.json"
        generate_all.save_json(journal, record)
        layout.move_output(projects, area / "previous-projects")

        generate_all.save_json(journal, {**record, "new": None})
        with self.assertRaises(ValueError):
            generate_all.recover_projects(self.root)
        self.assertEqual(b"edited", (area / "previous-projects/local").read_bytes())
        generate_all.save_json(journal, record)
        extra = stage.parent / "user-file"
        extra.write_bytes(b"keep")
        with self.assertRaises(ValueError):
            generate_all.recover_projects(self.root)
        self.assertEqual(b"edited", (projects / "local").read_bytes())
        self.assertEqual(b"keep", extra.read_bytes())
        self.assertTrue(journal.exists())
        extra.rename(area / "user-file")

        stage.rename(area / "original")
        stage.mkdir()
        with self.assertRaises(ValueError):
            generate_all.recover_projects(self.root)
        self.assertTrue(stage.is_dir())
        stage.rename(area / "unrelated")
        (area / "original").rename(stage)
        with generate_all.project_session(self.root):
            self.assertTrue((projects / "local").is_file())
            self.assertFalse((area / "generation").exists())
            self.assertFalse(journal.exists())

    def test_layout_migration_retries_after_interruption_and_validates_every_path(self):
        root = self.root
        previous = [
            "reports/build/run",
            "builds/catalog/debug",
            "builds/catalog/release",
            "builds/site/debug",
            "builds/publication/release/v1.1.1",
            "builds/publication/release/v1.1.2",
        ]
        for name in previous:
            folder = root / name
            folder.mkdir(parents=True)
            (folder / "local").write_bytes(name.encode())
        (root / ".tmp").mkdir()
        (root / ".tmp/local").write_bytes(b"assistant")
        unexpected = root / "builds/catalog/owner"
        unexpected.mkdir()
        with self.assertRaises(ValueError):
            layout.migrate(root)
        unexpected.rmdir()
        folder = root / "builds/legacy"
        folder.mkdir()
        local = folder / "occupied"
        local.touch()
        with self.assertRaises(ValueError):
            layout.migrate(root)
        self.assertTrue((root / ".tmp/local").exists())
        local.unlink()
        with (
            lock_build(root / "builds/publication/publication.lock"),
            self.assertRaises(ValueError),
        ):
            layout.migrate(root)

        def interrupt(source, target):
            source.rename(target)
            raise KeyboardInterrupt

        with (
            patch.object(layout, "move_output", side_effect=interrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            layout.migrate(root)
        conflict = root / "reports"
        conflict.mkdir(parents=True, exist_ok=True)
        modification = conflict / "changed"
        modification.touch()
        with self.assertRaises(ValueError):
            layout.migrate(root)
        modification.unlink()
        conflict.rmdir()
        layout.migrate(root)
        layout.migrate(root)
        for name in previous:
            self.assertEqual(
                name.encode(), (folder / name.removeprefix("builds/") / "local").read_bytes()
            )
        self.assertEqual((root / ".tmp/local").read_bytes(), b"assistant")
        self.assertFalse((root / "builds/release").exists())
        self.assertFalse(list((root / "reports").iterdir()))

    def test_layout_refuses_legacy_links_and_skips_empty_legacy(self):
        root = self.root
        fresh = root / "fresh"
        fresh.mkdir()
        layout.migrate(fresh)
        self.assertFalse((fresh / "builds/legacy").exists())
        temp = root / "builds/publication"
        temp.mkdir(parents=True)
        try:
            (temp / "shortcut").symlink_to(fresh, target_is_directory=True)
        except OSError:
            self.skipTest("Links are unavailable on this host")
        with self.assertRaises(ValueError):
            layout.migrate(root)
        self.assertTrue((temp / "shortcut").is_symlink())
        self.assertFalse((root / "builds/legacy").exists())

    def test_transition_preserves_workspace_and_ignores_assistant_directory(self):
        root = self.root
        old = root / "builds/.work"
        old.mkdir(parents=True)
        (old / "migrated").write_bytes(b"1")
        (old / "local").write_bytes(b"proof")
        for group in ("publication", "reviewed"):
            (old / group).mkdir()
            (old / group / "completed").write_bytes(b"1")
        owned = root / ".tmp"
        owned.mkdir()
        (owned / "plan").write_bytes(b"keep")
        prior = root / "builds/legacy/.tmp"
        prior.mkdir(parents=True)
        (prior / "note").write_bytes(b"history")
        with lock_build(old / "publication.lock"), self.assertRaises(ValueError):
            layout.migrate(root)
        self.assertEqual(b"proof", (old / "local").read_bytes())
        layout.migrate(root)
        self.assertFalse(old.exists())
        kept = root / "builds/legacy/work"
        self.assertEqual(b"proof", (kept / "local").read_bytes())
        for group in ("publication", "reviewed"):
            self.assertEqual(b"1", (kept / group / "completed").read_bytes())
        self.assertTrue((kept / "publication.lock").exists())
        self.assertEqual(b"history", (prior / "note").read_bytes())
        self.assertEqual(b"keep", (owned / "plan").read_bytes())
        (root / "builds/tmp").rmdir()
        layout.migrate(root)
        self.assertFalse(old.exists())
        self.assertFalse((root / "tmp").exists())

    def test_compose_mounts_remove_only_directories_created_by_this_run(self):
        area = layout.workspace(self.root)
        with self.assertRaises(KeyboardInterrupt), layout.test_mounts(self.root):
            self.assertTrue((area / "tests").is_dir())
            self.assertTrue((area / "template-bind-mount").is_dir())
            raise KeyboardInterrupt
        self.assertEqual([], list(area.iterdir()))
        (area / "tests").mkdir()
        with layout.test_mounts(self.root):
            pass
        self.assertEqual([area / "tests"], list(area.iterdir()))
        with layout.test_mounts(self.root):
            note = area / "template-bind-mount/other-run"
            note.write_text("active", encoding="utf-8")
        self.assertEqual("active", note.read_text(encoding="utf-8"))

    def test_scoped_cleanup_keeps_other_files_and_excludes_concurrent_sessions(self):
        area = layout.workspace(self.root)
        local = area / "owner.txt"
        local.write_bytes(b"keep")
        with layout.command_lock(self.root, "catalog"):
            with self.assertRaises(ValueError), layout.command_lock(self.root, "catalog"):
                self.fail("duplicate lock")
            with layout.session_directory(self.root, "one-") as first:
                with (
                    self.assertRaises(KeyboardInterrupt),
                    layout.session_directory(self.root, "two-") as second,
                ):
                    (second / "scratch").touch()
                    raise KeyboardInterrupt
                self.assertFalse(second.exists())
                self.assertTrue(first.is_dir())
        self.assertEqual([local], list(area.iterdir()))

    def test_migration_tolerates_lock_contention_and_current_output_folders(self):
        layout.migrate(self.root)
        (self.root / "builds/site").mkdir(parents=True)
        (self.root / "builds/site/index.html").touch()
        (self.root / "reports/logs").mkdir(parents=True)
        layout.migrate(self.root)
        self.assertTrue((self.root / "builds/site/index.html").exists())

    def test_migration_refuses_unfinished_work_and_busy_legacy(self):
        old = self.root / "builds/.work"
        old.mkdir(parents=True)
        with self.assertRaises(ValueError):
            layout.migrate(self.root)
        (old / "migrated").touch()
        (old / "generation.json").touch()
        with self.assertRaises(ValueError):
            layout.migrate(self.root)
        self.assertTrue((old / "generation.json").is_file())
        occupied = self.root / "builds/legacy/work"
        occupied.mkdir(parents=True)
        with self.assertRaises(ValueError):
            layout.migrate(self.root)
        self.assertTrue(old.is_dir())
