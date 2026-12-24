"""Check the Roadmap profile and its public Make target behavior."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class RoadmapContract(unittest.TestCase):
    def test_generate_and_inapplicable_public_targets(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as tmp:
            env = dict(os.environ, TEMP=tmp, TMP=tmp, TMPDIR=tmp, PYTHONDONTWRITEBYTECODE="1")
            out = Path(tmp) / "project"
            subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "tools/generators/generate_repository.py"),
                    "--profile",
                    "roadmap",
                    "--name",
                    "Example",
                    "--destination",
                    str(out),
                ],
                check=True,
                cwd=ROOT,
                env=env,
                capture_output=True,
            )
            command = ["make", "-f", "make/Makefile", f"PYTHON={sys.executable}"]
            result = subprocess.run(
                [*command, "help"], cwd=out, env=env, capture_output=True, check=False
            )
            self.assertEqual(0, result.returncode, result.stderr)
            for arguments in (["build"], ["up"], ["down"], ["LOCAL_VM=1", "tests"]):
                unsupported = subprocess.run(
                    [*command, *arguments], cwd=out, env=env, capture_output=True, check=False
                )
                self.assertNotEqual(0, unsupported.returncode, arguments)

            self.assertIn(b"roadmap", (out / "docs/profile.md").read_bytes().lower())
            self.assertIn("Профиль Roadmap", (out / "AGENTS.md").read_text(encoding="utf-8"))
            self.assertFalse((out / "builds").exists())
            self.assertFalse((out / "tools/docker/build.yaml").exists())
            self.assertFalse((out / "tools/scripts/build.py").exists())
            self.assertTrue((out / "tools/coverage/gate.py").is_file())
            self.assertTrue((out / "tools/scripts/check_coverage.py").is_file())
            compose = (out / "tools/docker/tests.yaml").read_text(encoding="utf-8")
            self.assertIn('name: "example"', compose)
            self.assertNotIn("{{PROJECT_SLUG}}", compose)
            self.assertIn("tmpfs:", compose)
            self.assertIn("/worktmp:mode=1777", compose)
            self.assertNotIn("../../.tmp:/worktmp", compose)
            development = (out / "docs/development.md").read_text(encoding="utf-8")
            development_en = (out / "docs/development_EN.md").read_text(encoding="utf-8")
            self.assertNotIn("пока не реализован", development)
            self.assertNotIn("только выводит инструкцию", development)
            self.assertNotIn("only prints IDE guidance", development_en)

    def test_uses_measured_coverage(self):
        script = (ROOT / "src/roadmap-tmpl/overlay/tools/scripts/tests.py").read_text(
            encoding="utf-8"
        )
        self.assertIn('"coverage"', script)
        self.assertIn('"--branch"', script)
        self.assertIn("check_coverage", script)
        self.assertNotIn("не измеряется", script)
        self.assertNotIn("coverage неприменим", script)
        base_script = (ROOT / "src/base-tmpl/tools/scripts/tests.py").read_text(encoding="utf-8")
        self.assertIn('print("SKIP:', base_script)
        self.assertIn("SystemExit(NO_TESTS)", base_script)
        self.assertNotIn("coverage неприменим", base_script)


if __name__ == "__main__":
    unittest.main()
