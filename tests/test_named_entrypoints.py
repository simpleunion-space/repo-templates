"""Exercise the public Make generator interface and its private Python engine."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = [sys.executable, str(ROOT / "tools/generators/generate_repository.py")]
MAKE = ["make", "-f", "make/Makefile", f"PYTHON={sys.executable}", "generate"]


class EntrypointTests(unittest.TestCase):
    def invoke(self, command):
        return subprocess.run(command, cwd=ROOT, text=True, capture_output=True, check=False)

    def test_make_and_engine_share_named_generation_for_unicode_path(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary:
            parent = Path(temporary) / "каталог с пробелом"
            direct = parent / "direct"
            make_output = parent / "make"
            commands = [
                [
                    *ENGINE,
                    "--name",
                    "Demo",
                    "--destination",
                    str(direct),
                    "--component",
                    "python-apiapp=FirstApi",
                    "--component",
                    "python-apiapp=SecondApi",
                    "--python-version",
                    "3.13",
                ],
                [
                    *MAKE,
                    "NAME=Demo",
                    f"DESTINATION={make_output}",
                    "COMPONENTS=python-apiapp=FirstApi,python-apiapp=SecondApi",
                    "PYTHON_VERSION=3.13",
                ],
            ]
            for command in commands:
                result = self.invoke(command)
                self.assertEqual(0, result.returncode, result.stdout + result.stderr)
            for output in (direct, make_output):
                self.assertTrue((output / "src/secondapi/src/demo_secondapi_api/urls.py").is_file())
                receipt = json.loads((output / "templates.json").read_text(encoding="utf-8"))
                self.assertEqual("3.13", receipt["generation"]["versions"]["PythonVersion"])
                contract = {rule["path"] for rule in receipt["contract"]["pathRequirements"]}
                self.assertIn("src/firstapi/pyproject.toml", contract)
                self.assertIn("src/secondapi/pyproject.toml", contract)
            self.assertEqual(
                (direct / "templates.json").read_bytes(),
                (make_output / "templates.json").read_bytes(),
            )

    def test_invalid_combinations_fail_without_destination(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary:
            root = Path(temporary)
            for index, selections in enumerate(
                (
                    ("COMPONENTS=net-apiapp=One,net-apiapp=one",),
                    ("COMPONENTS=net-unity=One,net-unity=one",),
                    ("COMPONENTS=net-apiapp=One,python-apiapp=Two",),
                    ("COMPONENTS=python-apiapp=One,",),
                    ("COMPONENTS=python-apiapp=One\npython-apiapp=Two",),
                    ("COMPONENTS=net-apiapp=One", "PROFILE=net-apiapp"),
                )
            ):
                with self.subTest(selections=selections):
                    dest = root / str(index)
                    result = self.invoke([*MAKE, "NAME=Demo", f"DESTINATION={dest}", *selections])
                    self.assertNotEqual(0, result.returncode)
                    self.assertFalse(dest.exists())

    def test_mixed_generation_modes_rejected_in_engine(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary:
            dest = Path(temporary) / "unused"
            result = self.invoke(
                [
                    *ENGINE,
                    "--profile",
                    "net-apiapp",
                    "--component",
                    "net-apiapp=One",
                    "--name",
                    "Demo",
                    "--destination",
                    str(dest),
                ]
            )
            self.assertNotEqual(0, result.returncode)
            self.assertFalse(dest.exists())

    def test_make_exposes_version_and_application_names(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary:
            dest = Path(temporary) / "project"
            result = self.invoke(
                [
                    *MAKE,
                    "NAME=Demo",
                    f"DESTINATION={dest}",
                    "PROFILE=net-apiapp",
                    "WITH_PROFILES=net-workerapp,net-library",
                    "APIAPP_NAME=Gateway",
                    "WORKERAPP_NAME=Jobs",
                    "DOTNET_SDK_VERSION=10.0.301",
                    "TARGET_FRAMEWORK=net10.0",
                ]
            )
            self.assertEqual(0, result.returncode, result.stdout + result.stderr)
            global_config = json.loads((dest / "global.json").read_text(encoding="utf-8"))
            self.assertEqual("10.0.301", global_config["sdk"]["version"])
            self.assertIn("net10.0", (dest / "Directory.Build.props").read_text(encoding="utf-8"))
            for image in ("sdk", "api", "worker"):
                dockerfile = (dest / f"tools/docker/Dockerfile.{image}").read_text(encoding="utf-8")
                self.assertIn("mcr.microsoft.com/dotnet/sdk:10.0.301", dockerfile)
            self.assertTrue((dest / "src/Gateway/Gateway.csproj").is_file())
            self.assertTrue((dest / "src/Jobs/Jobs.csproj").is_file())
            self.assertTrue((dest / "src/Demo.Core/Demo.Core.csproj").is_file())

    def test_make_rejects_unsupported_dotnet_versions_before_publication(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary:
            dest = Path(temporary) / "project"
            for selection in ("PROFILE=net-apiapp", "COMPONENTS=net-apiapp=Gateway"):
                for option in ("TARGET_FRAMEWORK=net9.0", "DOTNET_SDK_VERSION=9.0.100"):
                    with self.subTest(selection=selection, option=option):
                        result = self.invoke(
                            [*MAKE, "NAME=Demo", f"DESTINATION={dest}", selection, option]
                        )
                        self.assertNotEqual(0, result.returncode)
                        self.assertIn(option.split("=")[0], result.stdout + result.stderr)
                        self.assertFalse(dest.exists())

    def test_make_treats_values_as_data(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary:
            root = Path(temporary)
            marker = root / "injected"
            dest = root / "output"
            result = self.invoke(
                [*MAKE, f'NAME=Bad";touch {marker};#', f"DESTINATION={dest}", "PROFILE=base"]
            )
            self.assertNotEqual(0, result.returncode)
            self.assertFalse(marker.exists())
            self.assertFalse(dest.exists())

    def test_concurrent_named_publication_preserves_the_winner(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary:
            dest = Path(temporary) / "new project"
            commands = [
                [
                    *ENGINE,
                    "--name",
                    "Demo",
                    "--destination",
                    str(dest),
                    "--component",
                    f"net-apiapp={name}",
                ]
                for name in ("First", "Second")
            ]
            processes = [
                subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                for command in commands
            ]
            results = [process.communicate(timeout=90) for process in processes]
            self.assertEqual(1, sum(process.returncode == 0 for process in processes), results)
            receipt = json.loads((dest / "templates.json").read_text(encoding="utf-8"))
            winner = receipt["generation"]["components"][0]["name"]
            self.assertEqual({winner}, {child.name for child in (dest / "src").iterdir()})
            self.assertTrue((dest / "src" / winner / f"{winner}.csproj").is_file())


if __name__ == "__main__":
    unittest.main()
