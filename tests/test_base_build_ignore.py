from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path


class BaseBuildIgnoreTests(unittest.TestCase):
    def test_generated_debug_and_release_outputs_are_ignored(self) -> None:
        template_root = Path(__file__).resolve().parents[1]
        ignore_source = template_root / "src" / "base-tmpl" / ".gitignore"
        with tempfile.TemporaryDirectory(
            prefix="base-build-ignore-", dir=template_root / "builds/tmp/tests"
        ) as temporary:
            root = Path(temporary)
            (root / ".gitignore").write_bytes(ignore_source.read_bytes())
            for relative in (
                "templates.json",
                "builds/app/debug/app.dll",
                "builds/nuget/release/package.nupkg",
                "reports/tests/run/report.md",
                ".tmp/tests/run/results.xml",
                "nested/.env-local",
                "nested/.envrc",
                "nested/.envProduction",
                "nested/.aws/credentials",
                "nested/.ssh/id_ed25519",
                "nested/private.jks",
                "nested/.VENV/private.txt",
                "nested/.State/local.txt",
                "nested/.pytest_cache/state",
                "nested/.ruff_cache/state",
                "nested/.vagrant/state",
                "nested/Node_Modules/package.js",
                "nested/.TMP/private.txt",
                "nested/artifact.PYC",
                "nested/artifact.EGG-INFO/PKG-INFO",
            ):
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()

            subprocess.run(
                ["git", "init", "--quiet", str(root)],
                check=True,
                capture_output=True,
                text=True,
            )
            for relative in (
                "builds/app/debug/app.dll",
                "builds/nuget/release/package.nupkg",
                "reports/tests/run/report.md",
                ".tmp/tests/run/results.xml",
                "nested/.env-local",
                "nested/.envrc",
                "nested/.envProduction",
                "nested/.aws/credentials",
                "nested/.ssh/id_ed25519",
                "nested/private.jks",
                "nested/.VENV/private.txt",
                "nested/.State/local.txt",
                "nested/.pytest_cache/state",
                "nested/.ruff_cache/state",
                "nested/.vagrant/state",
                "nested/Node_Modules/package.js",
                "nested/.TMP/private.txt",
                "nested/artifact.PYC",
                "nested/artifact.EGG-INFO/PKG-INFO",
            ):
                result = subprocess.run(
                    [
                        "git",
                        "-c",
                        "core.ignorecase=false",
                        "check-ignore",
                        "--quiet",
                        "--no-index",
                        relative,
                    ],
                    cwd=root,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, f"expected ignored: {relative}")

            for relative in (
                "templates.json",
                "nested/.env.example",
                "nested/.ssh/id_ed25519.pub",
                "docs/builds/guide.md",
                "docs/reports/guide.md",
            ):
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
                result = subprocess.run(
                    [
                        "git",
                        "-c",
                        "core.ignorecase=false",
                        "check-ignore",
                        "--quiet",
                        "--no-index",
                        relative,
                    ],
                    cwd=root,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(result.returncode, 1, f"expected visible: {relative}")


if __name__ == "__main__":
    unittest.main()
