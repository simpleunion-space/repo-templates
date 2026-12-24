"""Check repeated .NET API and worker profiles and publication safeguards."""

import json
import tempfile
import unittest
from pathlib import Path

from tools.generators import named

ROOT = Path(__file__).resolve().parents[1]


class NamedGeneratorTests(unittest.TestCase):
    def test_repeated_components_and_manifest(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temp:
            output = Path(temp) / "project"
            components = [
                ("net-apiapp", "PublicApi"),
                ("net-apiapp", "InternalApi"),
                ("net-workerapp", "FirstWorker"),
                ("net-workerapp", "SecondWorker"),
            ]
            named.generate("Demo", components, output)
            manifest = json.loads((output / "templates.json").read_text())
            self.assertEqual(len(manifest["generation"]["components"]), 4)
            solution = (output / "Demo.slnx").read_text()
            compose = (output / "tools/docker/compose.yaml").read_text()
            for _, component in components:
                self.assertTrue((output / "src" / component / f"{component}.csproj").is_file())
                self.assertIn(f"src/{component}/{component}.csproj", solution)
                self.assertTrue((output / "tests" / component).is_dir())
            self.assertIn("api-internalapi:", compose)
            self.assertIn("worker-secondworker:", compose)
            self.assertIn("Dockerfile.api.InternalApi", compose)

    def test_rejects_collisions_and_existing_destination(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temp:
            destination = Path(temp) / "existing"
            destination.mkdir()
            (destination / "user").write_text("unchanged")
            with self.assertRaises(ValueError):
                named.generate("Demo", [("net-apiapp", "One")], destination)
            with self.assertRaises(ValueError):
                named.generate(
                    "Demo",
                    [("net-apiapp", "One"), ("net-workerapp", "one")],
                    Path(temp) / "new",
                )
            with self.assertRaises(ValueError):
                named.generate("Demo", [("net-apiapp", "CON")], Path(temp) / "reserved")
            self.assertEqual((destination / "user").read_text(), "unchanged")
            self.assertFalse((Path(temp) / "new").exists())

    def test_no_replace_publication_keeps_both_directories(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temp:
            source, destination = Path(temp) / "source", Path(temp) / "destination"
            source.mkdir()
            destination.mkdir()
            (source / "data").write_text("source")
            (destination / "data").write_text("destination")
            with self.assertRaises(OSError):
                named.publish_new(source, destination)
            self.assertEqual((source / "data").read_text(), "source")
            self.assertEqual((destination / "data").read_text(), "destination")
