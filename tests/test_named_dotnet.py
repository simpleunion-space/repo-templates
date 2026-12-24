"""Named .NET profile composition checks."""

import json
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree

from tools.generators import generate_repository, named
from tools.generators.manifest import DEFAULT_VERSIONS

ROOT = Path(__file__).resolve().parents[1]


class NamedDotnetTests(unittest.TestCase):
    def test_repeated_component_names_do_not_change_xml_or_root_folders(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary:
            for name in ("src", "tests", "Project"):
                with self.subTest(name=name):
                    output = Path(temporary) / name
                    named.generate(
                        "Demo", [("net-library", name), ("net-library", "Other")], output
                    )
                    nodes = list(ElementTree.parse(output / "Demo.slnx").getroot())
                    self.assertTrue(all(node.tag == "Project" for node in nodes))
                    paths = {node.attrib["Path"] for node in nodes}
                    self.assertEqual(
                        {
                            f"src/{name}/{name}.csproj",
                            f"tests/{name}/{name}.Tests.csproj",
                            "src/Other/Other.csproj",
                            "tests/Other/Other.Tests.csproj",
                        },
                        paths,
                    )
                    self.assertTrue(all((output / path).is_file() for path in paths))

    def test_components_cannot_use_ignored_output_directories(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary:
            output = Path(temporary) / "project"
            for profile, name in (
                ("net-library", "bin"),
                ("net-workerapp", "Obj"),
                ("python-apiapp", "dist"),
            ):
                with self.subTest(profile=profile, name=name):
                    with self.assertRaisesRegex(ValueError, "ignored .* output directory"):
                        named.generate("Demo", [(profile, name)], output)
                    self.assertFalse(output.exists())
            with self.assertRaisesRegex(ValueError, "APIAPP_NAME names an ignored"):
                generate_repository.build_tree(
                    ROOT, ["net-apiapp"], "Demo", output, DEFAULT_VERSIONS, api_name="Obj"
                )
            self.assertFalse(output.exists())

    def test_ordinary_profiles_emit_qualified_names_for_framework_collisions(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary:
            repository = Path(temporary) / "project"
            generate_repository.build_tree(
                ROOT,
                ["net-cliapp", "net-apiapp", "net-workerapp", "net-webapp"],
                "Console",
                repository,
                DEFAULT_VERSIONS,
                "Task",
                "Worker",
            )
            for path, snippet in (
                ("src/Console.CliApp/Program.cs", "global::System.Console.WriteLine"),
                ("src/Worker/Program.cs", "AddHostedService<global::Worker.Worker>"),
                ("tests/Task/HealthEndpointTests.cs", "global::System.Threading.Tasks.Task"),
                (
                    "src/Console.WebApp/Pages/Index.cshtml",
                    "global::Console.WebApp.Pages.IndexModel",
                ),
            ):
                self.assertIn(snippet, (repository / path).read_text(encoding="utf-8"))

    def test_multiple_types_and_default_library_references(self):
        components = [
            ("net-library", "SharedLib"),
            ("net-library", "Extra"),
            ("net-cliapp", "ConsoleApp"),
            ("net-cliapp", "Tools"),
            ("net-webapp", "Main"),
            ("net-webapp", "Admin"),
            ("net-desktopapp", "Desktop"),
            ("net-desktopapp", "Monitor"),
            ("net-apiapp", "PublicApi"),
            ("net-apiapp", "PrivateApi"),
            ("net-workerapp", "Jobs"),
            ("net-workerapp", "Queue"),
        ]
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary:
            output = Path(temporary) / "project"
            named.generate("Demo", components, output)
            solution = (output / "Demo.slnx").read_text()
            for _, name in components:
                self.assertTrue((output / "src" / name / f"{name}.csproj").is_file(), name)
                self.assertTrue((output / "tests" / name / f"{name}.Tests.csproj").is_file(), name)
                self.assertIn(f"src/{name}/{name}.csproj", solution)
            self.assertIn(
                "../SharedLib/SharedLib.csproj", (output / "src/Tools/Tools.csproj").read_text()
            )
            self.assertIn(
                "SharedLib.TemplateMarker", (output / "src/PrivateApi/Program.cs").read_text()
            )
            self.assertIn("Console.WriteLine", (output / "src/Tools/Program.cs").read_text())
            self.assertIn("Avalonia.Desktop", (output / "src/Monitor/Monitor.csproj").read_text())
            self.assertIn("Tools.Program", (output / "tests/Tools/ProgramTests.cs").read_text())
            self.assertIn(
                "Monitor.ApplicationIdentity",
                (output / "tests/Monitor/ApplicationIdentityTests.cs").read_text(),
            )
            self.assertIn(
                "Extra.TemplateMarker",
                (output / "tests/Extra/TemplateIntegrityTests.cs").read_text(),
            )
            self.assertFalse((output / "tools/scripts/profile-tests").exists())
            receipt = json.loads((output / "templates.json").read_text(encoding="utf-8"))
            self.assertEqual(
                ["ConsoleApp", "Tools"],
                [
                    item["name"]
                    for item in receipt["generation"]["components"]
                    if item["profile"] == "net-cliapp"
                ],
            )
            policy = json.loads((output / "tools/coverage/policy.json").read_text(encoding="utf-8"))
            self.assertIn("src/**/*.axaml", policy["include"])
            self.assertEqual(
                [
                    {"project": "src/ConsoleApp/ConsoleApp.csproj", "expected": "Demo"},
                    {"project": "src/Tools/Tools.csproj", "expected": "Demo"},
                ],
                policy["cli_smoke"],
            )
            compose = (output / "tools/docker/compose.yaml").read_text()
            for service in ("api", "api-privateapi", "web", "web-admin", "worker", "worker-queue"):
                self.assertIn(f"  {service}:", compose)

    def test_component_identifier_is_not_replaced_inside_other_names(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary:
            root = Path(temporary)
            file = root / "input.cs"
            file.write_text(
                "namespace A; using Alpha; A.Type value; Alpha.Type other;", encoding="utf-8"
            )
            named.rename_dotnet(root, {"A": "B"})
            self.assertEqual(
                file.read_text(), "namespace B; using Alpha; B.Type value; Alpha.Type other;"
            )

    def test_rejects_language_and_framework_identifiers(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary:
            for name in ("Shared", "Public", "Console"):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    named.generate("Demo", [("net-library", name)], Path(temporary) / name)

    def test_dotnet_profiles_reject_invalid_csharp_names_before_render(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary:
            destination = Path(temporary) / "project"
            for profile, name, kwargs, option in (
                ("net-library", "My-App", {}, "NAME"),
                ("net-cliapp", "Example.class", {}, "NAME"),
                ("net-unity", "Example..Unity", {}, "NAME"),
                ("net-apiapp", "Example", {"api_name": "Order-Api"}, "APIAPP_NAME"),
                ("net-workerapp", "Example", {"worker_name": "Service.2"}, "WORKERAPP_NAME"),
            ):
                with self.subTest(profile=profile, name=name, kwargs=kwargs):
                    with self.assertRaisesRegex(
                        ValueError, f"^{option} must use valid C# namespace"
                    ):
                        generate_repository.build_tree(
                            ROOT, [profile], name, destination, DEFAULT_VERSIONS, **kwargs
                        )
                    self.assertFalse(destination.exists())
            with self.assertRaisesRegex(ValueError, "^NAME must use valid C# namespace"):
                named.generate("class", [("net-cliapp", "Command")], destination)
            self.assertFalse(destination.exists())

    def test_dotted_csharp_names_and_other_branch_slugs_are_preserved(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "builds/tmp/tests") as temporary:
            root = Path(temporary)
            generate_repository.build_tree(
                ROOT,
                ["net-apiapp", "net-workerapp"],
                "Example.App",
                root / "net",
                DEFAULT_VERSIONS,
                "Example._Api",
                "Example.Jobs",
            )
            self.assertTrue((root / "net/src/Example._Api/Example._Api.csproj").is_file())
            self.assertTrue((root / "net/src/Example.Jobs/Example.Jobs.csproj").is_file())
            generate_repository.build_tree(
                ROOT, ["python"], "Example-app", root / "python", DEFAULT_VERSIONS
            )
            self.assertTrue((root / "python/Example-app.code-workspace").is_file())
