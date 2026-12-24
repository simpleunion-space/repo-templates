"""Exercise .NET and Python coverage inventories, evidence and aggregation."""

import importlib.util
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import unittest
import xml.etree.ElementTree as ET
import zipfile
from contextlib import chdir
from pathlib import Path, PurePosixPath
from types import SimpleNamespace
from unittest.mock import patch

from tools.generators.generate_repository import build_tree
from tools.generators.manifest import DEFAULT_VERSIONS
from tools.scripts import build_output

ROOT = Path(__file__).resolve().parents[1]
SCRATCH = ROOT / "builds/tmp/tests" / "coverage-unit-tests"
PYTHON_GATE = ROOT / "src/python-tmpl/overlay/tools/coverage/gate.py"
NET_GATE = ROOT / "src/net-tmpl/overlay/tools/coverage/gate.py"
MERGER = ROOT / "src/net-tmpl/overlay/tools/coverage/merge.py"
NET_RUNNER = ROOT / "src/net-tmpl/overlay/tools/coverage/run.py"
sys.path.insert(0, str(NET_RUNNER.parent))
spec = importlib.util.spec_from_file_location("coverage_merge", MERGER)
merge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(merge)
runner_spec = importlib.util.spec_from_file_location("net_coverage_run", NET_RUNNER)
net_runner = importlib.util.module_from_spec(runner_spec)
runner_spec.loader.exec_module(net_runner)


def load_script(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class CoverageIntegrationTests(unittest.TestCase):
    def setUp(self):
        SCRATCH.mkdir(parents=True, exist_ok=True)
        self.scratch = tempfile.TemporaryDirectory(dir=SCRATCH)
        self.addCleanup(self.scratch.cleanup)
        self.root = Path(self.scratch.name)
        (self.root / "src").mkdir()

    def test_dotnet_solution_does_not_select_unlisted_unity_ide_projects(self):
        resolver = load_script("solution", "src/net-tmpl/overlay/tools/scripts/dotnet_solution.py")
        real = self.root / "src/App/App.csproj"
        unity = self.root / "src/Game/Assembly-CSharp.csproj"
        for project in (real, unity):
            project.parent.mkdir()
            project.write_text("<Project/>", encoding="utf-8")
        solution = self.root / "Projects.slnx"
        solution.write_text('<Solution><Project Path="src/App/App.csproj"/></Solution>', "utf-8")
        with patch.object(Path, "cwd", return_value=self.root):
            self.assertEqual(
                ["src/App/App.csproj"],
                [project.as_posix() for project in resolver.solution_projects(solution)],
            )

    def test_dotnet_solution_uses_effective_msbuild_configuration(self):
        resolver = load_script("solution", "src/net-tmpl/overlay/tools/scripts/dotnet_solution.py")
        selected = PurePosixPath("src/App/App.csproj")
        excluded = PurePosixPath("tests/App.Tests/App.Tests.csproj")

        def msbuild(command, **_):
            output = next(
                argument.split("=", 1)[1]
                for argument in command
                if argument.startswith("-p:RepoTemplateSolutionOutput=")
            )
            solution = ET.Element("SolutionConfiguration")
            for path, enabled in ((selected, "True"), (excluded, "False")):
                project = ET.SubElement(
                    solution,
                    "ProjectConfiguration",
                    AbsolutePath=str(self.root / path),
                    BuildProjectInSolution=enabled,
                )
                project.text = "Release|x64"
            ET.ElementTree(solution).write(output, encoding="utf-8")

        with patch.object(resolver.subprocess, "run", side_effect=msbuild) as run:
            self.assertEqual(
                {selected: ("Release", "x64")},
                resolver.solution_configurations(
                    "App.slnx", [selected, excluded], "Debug", root=self.root
                ),
            )
        self.assertIn("-p:Configuration=Debug", run.call_args.args[0])

    def test_dotnet_projects_in_one_component_have_separate_build_outputs(self):
        first = PurePosixPath("src/Component/First.csproj")
        second = PurePosixPath("src/Component/Second.csproj")
        selected = {first: ("Debug", "AnyCPU"), second: ("Debug", "AnyCPU")}
        resolver = SimpleNamespace(
            solution_projects=lambda *_: [first, second],
            solution_configurations=lambda *_: selected,
        )
        with patch.dict(sys.modules, {"build_output": build_output, "dotnet_solution": resolver}):
            builder = load_script("net_build", "src/net-tmpl/overlay/tools/scripts/build.py")

        def build(command, **_):
            if command[:2] == ["dotnet", "build"]:
                target = Path(command[command.index("--output") + 1])
                (target / "Same.dll").write_text(command[2], encoding="utf-8")

        with (
            chdir(self.root),
            patch.dict(
                os.environ,
                {"TEMPLATE_BUILD_CONFIGURATION": "Debug", "TEMPLATE_BUILD_OUTPUT": "builds"},
            ),
            patch.object(builder.subprocess, "run", side_effect=build),
        ):
            builder.main()
        output = self.root / "builds/Component/debug"
        self.assertEqual(first.as_posix(), (output / "First.csproj/Same.dll").read_text())
        self.assertEqual(second.as_posix(), (output / "Second.csproj/Same.dll").read_text())

    def test_dotnet_cache_filter_applies_only_next_to_a_project(self):
        resolver = load_script("solution", "src/net-tmpl/overlay/tools/scripts/dotnet_solution.py")
        package = self.root / "src/group/App"
        package.mkdir(parents=True)
        (package / "App.csproj").touch()
        (self.root / "src/source").mkdir()
        with chdir(self.root):
            self.assertTrue(resolver.dotnet_artifact_path(Path("src/group/App/bin/result.txt")))
            self.assertTrue(resolver.dotnet_artifact_path(Path("src/group/App/obj/result.txt")))
            self.assertFalse(resolver.dotnet_artifact_path(Path("src/source/bin/source.txt")))
            self.assertFalse(resolver.dotnet_artifact_path(Path("docs/bin/example.md")))

    def test_build_output_replaces_artifacts_and_preserves_a_failed_build(self):
        writer = load_script("build_output", "src/base-tmpl/tools/scripts/build_output.py")
        output = self.root / "builds/App/release"
        output.mkdir(parents=True)
        (output / "obsolete.dll").write_bytes(b"old")
        with self.assertRaises(RuntimeError), writer.staged_build(output) as stage:
            (stage / "broken.dll").write_bytes(b"partial")
            raise RuntimeError("interrupted build")
        self.assertEqual(["obsolete.dll"], sorted(path.name for path in output.iterdir()))
        with writer.staged_build(output) as stage:
            (stage / "App.dll").write_bytes(b"complete")
        self.assertEqual(["App.dll"], sorted(path.name for path in output.iterdir()))

    def test_net_runner_selects_test_projects_and_ignores_helper_projects(self):
        test_project = self.root / "tests/Example.Tests/Example.Tests.csproj"
        helper_project = self.root / "tests/Example.Harness/Example.Harness.csproj"
        test_project.parent.mkdir(parents=True)
        helper_project.parent.mkdir(parents=True)
        test_project.write_text(
            '<Project><ItemGroup><PackageReference Include="Microsoft.NET.Test.Sdk" '
            'Version="17.0.0" /></ItemGroup></Project>',
            encoding="utf-8",
        )
        helper_project.write_text(
            "<Project><PropertyGroup><OutputType>Exe</OutputType></PropertyGroup></Project>",
            encoding="utf-8",
        )
        declared = [
            PurePosixPath(path.relative_to(self.root).as_posix())
            for path in (test_project, helper_project)
        ]

        # MSBuild returns metadata inherited from Directory.Build.props and NuGet targets.
        def msbuild(command, **_):
            project = Path(command[2])
            self.assertIn("-getProperty:IsTestProject", command)
            self.assertIn("-getItem:PackageReference", command)
            return SimpleNamespace(
                stdout=json.dumps(
                    {
                        "Properties": {
                            "IsTestProject": str(project.parent.name == "Example.Tests").lower()
                        },
                        "Items": {"PackageReference": []},
                    }
                )
            )

        with patch.object(net_runner.subprocess, "run", side_effect=msbuild):
            self.assertEqual([test_project], net_runner.discover_test_projects(self.root, declared))
            with self.assertRaisesRegex(ValueError, "missing from the solution"):
                net_runner.discover_test_projects(self.root, declared[1:])

            other_language = test_project.with_suffix(".fsproj")
            other_language.write_bytes(test_project.read_bytes())
            declared.append(PurePosixPath(other_language.relative_to(self.root).as_posix()))
            with self.assertRaisesRegex(ValueError, "Unsupported test project"):
                net_runner.discover_test_projects(self.root, declared)

    def test_net_runner_evaluates_conditional_imports_and_configuration(self):
        metadata = {"Properties": {"IsTestProject": "true"}, "Items": {"PackageReference": []}}
        result = SimpleNamespace(stdout=json.dumps(metadata))
        with patch.object(net_runner.subprocess, "run", return_value=result) as process:
            self.assertTrue(net_runner.evaluate_test_project("Example.csproj", "Release", "x64"))
            self.assertIn("-p:Configuration=Release", process.call_args.args[0])
            self.assertIn("-p:Platform=x64", process.call_args.args[0])
            metadata["Properties"]["IsTestProject"] = "false"
            metadata["Items"]["PackageReference"] = [{"Identity": "Microsoft.NET.Test.Sdk"}]
            result.stdout = json.dumps(metadata)
            self.assertFalse(net_runner.evaluate_test_project("Example.csproj", "Release", "x64"))
            metadata["Properties"]["IsTestProject"] = ""
            result.stdout = json.dumps(metadata)
            self.assertTrue(net_runner.evaluate_test_project("Example.csproj", "Release", "x64"))

    def test_dotnet_verify_checks_receipt_sdk_and_default_framework(self):
        project = self.root / "generated-net"
        build_tree(ROOT, ["net-library"], "Demo", project, DEFAULT_VERSIONS)

        def verify():
            return subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-c",
                    (
                        "import sys; from pathlib import Path; "
                        "sys.path.insert(0, 'tools/scripts'); import verify; verify.verify_versions(Path.cwd())"
                    ),
                ],
                cwd=project,
                check=False,
                capture_output=True,
            )

        self.assertEqual(0, verify().returncode)
        config = project / "global.json"
        original = config.read_text(encoding="utf-8")
        config.write_text(
            original.replace(DEFAULT_VERSIONS["DotnetSdkVersion"], "10.0.100"), encoding="utf-8"
        )
        self.assertIn(b"SDK version differs", verify().stderr)
        config.write_text(original, encoding="utf-8")
        props = project / "Directory.Build.props"
        original = props.read_text(encoding="utf-8")
        props.write_text(original.replace("net10.0", "net9.0"), encoding="utf-8")
        self.assertIn(b"TargetFramework differs", verify().stderr)

    def test_receipt_rejects_malformed_or_detached_net_component_names(self):
        from tools.generators.manifest import replay_arguments
        from tools.scripts.template_receipt import normalized_receipt

        project = self.root / "receipt-net"
        build_tree(ROOT, ["net-apiapp", "net-workerapp"], "Acme", project, DEFAULT_VERSIONS)
        record = project / "templates.json"
        receipt = json.loads(record.read_text(encoding="utf-8"))
        self.assertEqual(receipt, normalized_receipt(receipt))
        for name in ("Sales-App", "class", "Other.Api", "Acme.WorkerApp"):
            with self.subTest(name=name):
                receipt["generation"]["apiappName"] = name
                record.write_text(json.dumps(receipt), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "apiappName|Duplicate"):
                    normalized_receipt(receipt)
                with self.assertRaises(ValueError):
                    replay_arguments(receipt)
                result = subprocess.run(
                    [sys.executable, "-B", "tools/scripts/verify_template.py"],
                    cwd=project,
                    check=False,
                    capture_output=True,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertRegex(result.stderr.decode(), "apiappName|Duplicate")

    def test_net_verify_checks_central_nuget_and_installed_sdk(self):
        project = self.root / "pins-net"
        build_tree(ROOT, ["net-library"], "Demo", project, DEFAULT_VERSIONS)
        scripts = project / "tools/scripts"
        with patch.object(sys, "path", [str(scripts), *sys.path]):
            check = load_script("verify_pins", scripts / "verify.py")
        sdk = check.verify_versions(project)
        check.verify_sdk(project, sdk, sdk["version"])
        check.verify_sdk(project, sdk, "10.0.999")
        for selected in ("9.0.900", "11.0.100", "10.0.001", "10.0.400-preview"):
            with self.subTest(selected=selected), self.assertRaisesRegex(ValueError, "SDK"):
                check.verify_sdk(project, sdk, selected)
        with self.assertRaisesRegex(ValueError, "conflicts"):
            check.verify_sdk(project, dict(sdk, rollForward="disable"), "10.0.999")
        dockerfile = project / "tools/docker/Dockerfile.sdk"
        dockerfile.write_text("FROM mcr.microsoft.com/dotnet/sdk:latest", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "SDK image"):
            check.verify_sdk(project, sdk, sdk["version"])

        component = project / "src/Demo.Core/Demo.Core.csproj"
        component.write_text('<Project><PackageReference Include="Fake" /></Project>', "utf-8")
        with self.assertRaisesRegex(ValueError, "NuGet version for Fake"):
            check.verify_packages(project, [component])
        inventory = project / "Directory.Packages.props"
        for version in ("[1.2.3,2.0.0)", "2.0.0", "latest", "1.*"):
            inventory.write_text(
                "<Project><PropertyGroup><ManagePackageVersionsCentrally>true"
                "</ManagePackageVersionsCentrally></PropertyGroup><ItemGroup>"
                f'<PackageVersion Include="Fake" Version="{version}"/></ItemGroup></Project>',
                "utf-8",
            )
            if version in ("latest", "1.*"):
                with self.assertRaisesRegex(ValueError, "central NuGet"):
                    check.verify_packages(project, [component])
            else:
                check.verify_packages(project, [component])

    def test_net_foundation_alone_can_skip_build_and_tests(self):
        project = self.root / "cli"
        build_tree(ROOT, ["net-cliapp"], "Demo", project, DEFAULT_VERSIONS)
        scripts = project / "tools/scripts"
        with patch.object(sys, "path", [str(scripts), *sys.path]):
            build = load_script("build_cli", scripts / "build.py")
        cli = PurePosixPath("src/Demo.CliApp/Demo.CliApp.csproj")
        test = PurePosixPath("tests/Demo.CliApp/Demo.CliApp.Tests.csproj")
        skeleton = self.root / "empty"
        build_tree(ROOT, ["net"], "Demo", skeleton, DEFAULT_VERSIONS)
        with (
            patch.object(build, "solution_configurations", return_value={}),
            patch.object(build, "solution_projects", return_value=[]) as projects,
            patch.object(sys, "path", [str(scripts), *sys.path]),
        ):
            with chdir(skeleton):
                self.assertEqual(77, build.main())
            with chdir(project), self.assertRaisesRegex(ValueError, "Demo.CliApp"):
                build.main()
            projects.return_value = [cli, test]
            with self.assertRaisesRegex(ValueError, "Demo.CliApp"):
                build.main()
        resolver = SimpleNamespace(
            solution_projects=lambda _: [cli, test],
            solution_configurations=lambda *_: {test: ("Debug", "AnyCPU")},
            project_output=None,
        )
        with (
            chdir(project),
            patch.dict(sys.modules, {"dotnet_solution": resolver}),
            patch.object(net_runner.subprocess, "run") as process,
        ):
            with self.assertRaisesRegex(ValueError, "Demo.CliApp"):
                net_runner.main("Demo.slnx")
            resolver.solution_configurations = lambda *_: {}
            with self.assertRaisesRegex(ValueError, "Demo.CliApp"):
                net_runner.main("Demo.slnx")
            process.assert_not_called()
        resolver.solution_projects = lambda _: []
        with chdir(skeleton), patch.dict(sys.modules, {"dotnet_solution": resolver}):
            self.assertEqual(77, net_runner.main("Demo.slnx"))

    def test_net_runner_does_not_execute_stale_binaries_of_disabled_projects(self):
        source = PurePosixPath("src/App/App.csproj")
        test = PurePosixPath("tests/App.Tests/App.Tests.csproj")
        (self.root / source).parent.mkdir()
        (self.root / test).parent.mkdir(parents=True)
        (self.root / source).write_text("<Project />", encoding="utf-8")
        (self.root / test).write_text(
            "<Project><PropertyGroup><IsTestProject>true</IsTestProject></PropertyGroup></Project>",
            encoding="utf-8",
        )
        stale = (self.root / test).parent / "bin/Debug/net10.0/App.Tests.dll"
        stale.parent.mkdir(parents=True)
        stale.touch()
        coverage = self.root / "tools/coverage"
        coverage.mkdir(parents=True)
        (coverage / "policy.json").write_text("{}", encoding="utf-8")
        (self.root / "templates.json").write_text(
            json.dumps(
                {
                    "schemaVersion": 1,
                    "generation": {"mode": "profiles", "name": "App", "profiles": ["net"]},
                    "templates": [{"profile": "net"}],
                }
            ),
            encoding="utf-8",
        )
        resolver = SimpleNamespace(
            solution_projects=lambda _: [source, test],
            solution_configurations=lambda *_: {source: ("Debug", "AnyCPU")},
            project_output=None,
        )
        with (
            chdir(self.root),
            patch.dict(sys.modules, {"dotnet_solution": resolver}),
            patch.object(net_runner, "evaluate_test_project", return_value=True),
            patch.object(net_runner.subprocess, "run") as process,
            self.assertRaisesRegex(ValueError, "No test projects are enabled"),
        ):
            net_runner.main("App.slnx")
        self.assertEqual("restore", process.call_args.args[0][1])
        self.assertEqual(1, process.call_count)

    def test_python_pytest_rejects_all_types_of_skips_without_terminal_plugin(self):
        plugin = load_script(
            "pytest_plugin", "src/python-tmpl/overlay/tools/coverage/pytest_plugin.py"
        )
        registered = []
        plugin.pytest_configure(
            SimpleNamespace(pluginmanager=SimpleNamespace(register=registered.append))
        )
        (checker,) = registered
        checker.pytest_collectreport(SimpleNamespace(skipped=True, nodeid="test_module"))
        checker.pytest_runtest_logreport(SimpleNamespace(skipped=True, nodeid="test_setup"))
        checker.pytest_runtest_logreport(SimpleNamespace(skipped=False, wasxfail="", nodeid="test"))
        checker.pytest_runtest_logreport(SimpleNamespace(skipped=False, nodeid="pass"))
        self.assertEqual({"test_module", "test_setup", "test"}, checker.skipped)
        session = SimpleNamespace(exitstatus=0)
        checker.pytest_sessionfinish(session, 0)
        self.assertEqual(1, session.exitstatus)
        session.exitstatus = 2
        checker.pytest_sessionfinish(session, 2)
        self.assertEqual(2, session.exitstatus)

    def test_python_verifies_declared_readme_without_requiring_english(self):
        project = self.root / "generated"
        build_tree(ROOT, ["python-library"], "Demo", project, DEFAULT_VERSIONS)
        package = project / "src/library"
        self.assertTrue((package / "README.md").is_file())
        (package / "README_EN.md").unlink()

        def verify():
            return subprocess.run(
                [sys.executable, "-B", "tools/scripts/verify.py"],
                cwd=project,
                check=False,
                capture_output=True,
            )

        self.assertEqual(0, verify().returncode)
        config = package / "pyproject.toml"
        config.write_text(
            config.read_text(encoding="utf-8").replace(
                'readme = "README.md"', 'readme = "../../README.md"'
            ),
            encoding="utf-8",
        )
        self.assertIn(b"outside its directory", verify().stderr)
        config.write_text("[build-system]\nrequires = []\n", encoding="utf-8")
        self.assertIn(b"[project] metadata", verify().stderr)
        config.write_text('[project]\nname = "demo"\n', encoding="utf-8")
        self.assertIn(b"project.version", verify().stderr)

    def test_python_verify_rejects_mismatched_metadata_versions_and_local_dependencies(self):
        project = self.root / "python-metadata"
        build_tree(ROOT, ["python-apiapp", "python-library"], "Demo", project, DEFAULT_VERSIONS)
        config = project / "src/apiapp/pyproject.toml"
        original = config.read_text(encoding="utf-8")

        def verify():
            return subprocess.run(
                [sys.executable, "-B", "tools/scripts/verify.py"],
                cwd=project,
                check=False,
                capture_output=True,
            )

        self.assertEqual(0, verify().returncode)
        for old, new, diagnostic in (
            ('version = "0.1.0"', 'version = "not-a-version"', b"project.version"),
            ('requires-python = ">=3.12"', 'requires-python = ">=3.0"', b"project.requires-python"),
            ("Django>=5.2,<6", "Django", b"versioned requirement"),
            ('"demo-library==0.1.0",', "", b"compatible dependency"),
            ('name = "demo-apiapp"', 'name = "DEMO_library"', b"Duplicate normalized"),
        ):
            with self.subTest(diagnostic=diagnostic):
                self.assertIn(old, original)
                config.write_text(original.replace(old, new), encoding="utf-8")
                result = verify()
                self.assertNotEqual(0, result.returncode, result.stdout)
                self.assertIn(diagnostic, result.stderr)
        config.write_text(original, encoding="utf-8")
        root_config = project / "pyproject.toml"
        root_config.write_text(
            root_config.read_text(encoding="utf-8").replace(
                'target-version = "py312"', 'target-version = "py313"'
            ),
            encoding="utf-8",
        )
        self.assertIn(b"Ruff target", verify().stderr)

    def test_wheel_and_sdist_cannot_add_an_undeclared_dependency(self):
        with patch.object(sys, "path", [str(ROOT / "src/base-tmpl/tools/scripts"), *sys.path]):
            module = load_script(
                "metadata_policy", "src/python-tmpl/overlay/tools/scripts/package_metadata.py"
            )
        dependency = 'dep>=1; python_version < "3.13"'
        expected = module.package(
            "demo",
            "1.0",
            ">=3.12",
            [dependency],
            "source",
            extras={"dev_tools": ["pytest>=8", dependency]},
        )
        requires = [
            dependency,
            'pytest>=8; extra == "dev-tools"',
            f'{dependency} and extra == "dev-tools"',
        ]
        for extension in ("whl", "tar.gz"):
            with self.subTest(extension=extension):
                actual = module.package("demo", "1.0", ">=3.12", requires, extension)
                module.compare_artifact(expected, actual, extension)
                extra = module.package("demo", "1.0", ">=3.12", [*requires, "rogue>=1"], extension)
                with self.assertRaisesRegex(ValueError, "metadata differs"):
                    module.compare_artifact(expected, extra, extension)

    def test_python_package_checks_install_both_formats_in_fresh_environments(self):
        project = self.root / "generated-python"
        build_tree(ROOT, ["python-apiapp", "python-library"], "Demo", project, DEFAULT_VERSIONS)

        def build(project_path, output):
            data = tomllib.loads((project_path / "pyproject.toml").read_text(encoding="utf-8"))[
                "project"
            ]
            metadata = (
                f"Name: {data['name']}\nVersion: {data['version']}\n"
                f"Requires-Python: {data['requires-python']}\n"
                + "".join(f"Requires-Dist: {requirement}\n" for requirement in data["dependencies"])
            ).encode()
            with zipfile.ZipFile(output / (project_path.name + ".whl"), "w") as wheel:
                wheel.writestr("component.dist-info/METADATA", metadata)
            with tarfile.open(output / (project_path.name + ".tar.gz"), "w:gz") as source:
                item = tarfile.TarInfo("component/PKG-INFO")
                item.size = len(metadata)
                source.addfile(item, io.BytesIO(metadata))

        with (
            patch.dict(sys.modules, {"build": SimpleNamespace(build_distributions=build)}),
            patch.object(sys, "path", [str(project / "tools/scripts"), *sys.path]),
        ):
            checks = load_script("package_checks", "src/python-tmpl/overlay/tools/scripts/tests.py")
        constrained = []

        def capture(command, **_):
            if command[1:4] == ["-m", "pip", "install"] and "--constraint" in command:
                file = Path(command[command.index("--constraint") + 1])
                constrained.append(file.read_text(encoding="utf-8"))

        with (
            chdir(project),
            patch.dict(os.environ, {"PYTHONPATH": str(project / "src")}),
            patch.object(checks.subprocess, "run", side_effect=capture) as process,
        ):
            checks.verify_packages([Path("src/apiapp"), Path("src/library")])
        installs = [
            call for call in process.call_args_list if call.args[0][1:4] == ["-m", "pip", "install"]
        ]
        self.assertEqual(8, len(installs))
        isolated = [call for call in installs if "--constraint" in call.args[0]]
        self.assertEqual(4, len(isolated))
        self.assertEqual(
            {"apiapp.whl", "library.whl", "apiapp.tar.gz", "library.tar.gz"},
            {Path(call.args[0][-1]).name for call in isolated},
        )
        self.assertEqual(4, len({install.kwargs["cwd"] for install in isolated}))
        for install, constraint in zip(isolated, constrained, strict=True):
            self.assertNotIn("PYTHONPATH", install.kwargs["env"])
            self.assertIn("--find-links", install.args[0])
            other = "library" if "apiapp" in Path(install.args[0][-1]).name else "apiapp"
            self.assertIn(other, constraint)
            self.assertNotIn("pytest", install.args[0])
        for offset in range(0, len(installs), 2):
            self.assertIn("--constraint", installs[offset].args[0])
            self.assertNotIn("--constraint", installs[offset + 1].args[0])
        smoke = [
            call for call in process.call_args_list if call.args[0][1:3] == ["-c", checks.SMOKE]
        ]
        self.assertEqual(4, len(smoke))
        suites = [call for call in process.call_args_list if call.args[0][1:3] == ["-m", "pytest"]]
        self.assertEqual(4, len(suites))
        self.assertTrue(all("--import-mode=importlib" in call.args[0] for call in suites))

    def test_mkdocs_verify_allows_a_single_language_and_requires_runtime_dockerfile(self):
        project = self.root / "site"
        build_tree(ROOT, ["mkdocs-site"], "Demo", project, DEFAULT_VERSIONS)
        (project / "src/site/index_EN.md").unlink()
        config = project / "mkdocs.yml"
        config.write_text(
            config.read_text(encoding="utf-8").replace("  - Home (English): index_EN.md\n", ""),
            encoding="utf-8",
        )

        def verify():
            return subprocess.run(
                [sys.executable, "-B", "tools/scripts/verify.py"],
                cwd=project,
                check=False,
                capture_output=True,
            )

        self.assertEqual(0, verify().returncode)
        (project / "tools/docker/Dockerfile.runtime").unlink()
        self.assertIn(b"Dockerfile.runtime", verify().stderr)

    def test_roadmap_recurses_into_nonpackages_but_ignores_local_state(self):
        project = self.root / "roadmap"
        build_tree(ROOT, ["roadmap"], "Demo", project, DEFAULT_VERSIONS)
        # Exercise discovery and the real gate without the profile image's Markdown parser.
        (project / "tests").rename(project / "starter-tests")
        (project / "tests").mkdir()
        (project / "tools/scripts/check-roadmap.py").write_text(
            "def valid(value):\n    if value: return True\n    return False\n"
        )
        (project / "tests/test_roadmap.py").write_text(
            "import runpy, unittest\n"
            "valid = runpy.run_path('tools/scripts/check-roadmap.py')['valid']\n"
            "class Validator(unittest.TestCase):\n"
            "    def test_both(self): self.assertTrue(valid(1) and not valid(0))\n"
        )
        checks = project / "tests" / "feature"
        failure = (
            "import unittest\nclass TestNested(unittest.TestCase):\n"
            "    def test_nested(self): self.fail('nested test ran')\n"
        )
        for folder in (".venv", ".tmp", ".pytest_cache"):
            directory = checks / folder
            directory.mkdir(parents=True)
            (directory / "test_ignored.py").write_text("raise AssertionError('local state')\n")
        command = [sys.executable, "-B", "tools/scripts/tests.py"]
        (checks / "test_real.py").write_text(failure)
        result = subprocess.run(command, cwd=project, capture_output=True, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"nested test ran", result.stdout)
        self.assertNotIn(b"local state", result.stdout + result.stderr)
        (checks / "test_real.py").write_text(
            failure.replace("self.fail('nested test ran')", "pass")
        )
        passed = subprocess.run(command, cwd=project, capture_output=True, check=False)
        self.assertEqual(passed.returncode, 0, passed.stdout + passed.stderr)

    def test_roadmap_keeps_evidence_when_coverage_collection_fails(self):
        project = self.root / "roadmap"
        build_tree(ROOT, ["roadmap"], "Demo", project, DEFAULT_VERSIONS)
        with patch.object(sys, "path", [str(project / "tools/scripts"), *sys.path]):
            script = load_script("roadmap_tests", project / "tools/scripts/tests.py")
        with (
            chdir(project),
            patch.object(
                subprocess,
                "run",
                return_value=subprocess.CompletedProcess([], 1, stdout="failed\n"),
            ),
        ):
            self.assertEqual(1, script.main())
        (log,) = (project / ".tmp").glob("roadmap-coverage-*/check.log")
        self.assertIn("failed\n", log.read_text(encoding="utf-8"))

    def test_net_runner_inventory_accepts_additional_razor_source_globs(self):
        (self.root / "src/Example.cs").write_text("class Example {}", encoding="utf-8")
        (self.root / "src/Ui.razor").write_text("<p>@value</p>", encoding="utf-8")
        (self.root / "src/obj/Generated.cs").parent.mkdir(parents=True)
        (self.root / "src/obj/Generated.cs").write_text("generated", encoding="utf-8")
        self.assertEqual(
            ["src/Example.cs", "src/Ui.razor"],
            net_runner.source_files(self.root, ["src/**/*.cs", "src/**/*.razor"]),
        )

    def test_net_inventory_excludes_only_complete_unity_projects_in_receipt(self):
        (self.root / "templates.json").write_text(
            json.dumps(
                {
                    "templates": [{"profile": "net-unity"}],
                    "contract": {
                        "pathRequirements": [
                            {"path": "src/Client/Assets", "kind": "directory", "status": "required"}
                        ]
                    },
                }
            ),
            encoding="utf-8",
        )
        for name in (
            "src/Client/Assets/Player.cs",
            "src/Client/ProjectSettings/ProjectVersion.txt",
            "src/Client/Packages/manifest.json",
            "src/Server/Program.cs",
        ):
            file = self.root / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.touch()
        patterns = ["src/**/*.cs"]
        self.assertEqual(["src/Server/Program.cs"], net_runner.source_files(self.root, patterns))
        self.assertEqual(
            {"src/Server/Program.cs"}, net_runner.inventory(self.root, {"include": patterns})
        )
        (self.root / "src/Client/Packages/manifest.json").unlink()
        self.assertEqual(
            ["src/Client/Assets/Player.cs", "src/Server/Program.cs"],
            net_runner.source_files(self.root, patterns),
        )

    def test_net_runner_requires_an_exact_allowlist_for_skipped_tests(self):
        results = self.root / "results"
        results.mkdir()
        (results / "coverage.opencover.xml").write_text("<CoverageSession />", encoding="utf-8")
        test_name = "Example.Tests.NetworkTests.BlockedOutsideRunner"
        (results / "tests.trx").write_text(
            '<TestRun><Results><UnitTestResult testName="Example.Tests.Passes" '
            'outcome="Passed" /><UnitTestResult testName="Example.Tests.NetworkTests.BlockedOutsideRunner" '
            'outcome="NotExecuted" /></Results><ResultSummary><Counters total="2" executed="1" '
            'notExecuted="1" /></ResultSummary></TestRun>',
            encoding="utf-8",
        )
        self.assertEqual(
            results / "coverage.opencover.xml",
            net_runner.assert_test_results(results, [test_name]),
        )
        with self.assertRaisesRegex(ValueError, "unapproved skipped tests"):
            net_runner.assert_test_results(results)
        with self.assertRaisesRegex(ValueError, "unapproved skipped tests"):
            net_runner.assert_test_results(results, ["Example.Tests.DoesNotExist"])

    def test_net_runner_rejects_unsuccessful_or_empty_trx(self):
        results = self.root / "results"
        results.mkdir()
        (results / "coverage.opencover.xml").write_text("<CoverageSession />", encoding="utf-8")
        for outcome, summary, passed in (
            ("Failed", "Completed", 0),
            ("Aborted", "Completed", 0),
            ("NotExecuted", "Completed", 0),
            ("Passed", "Aborted", 1),
            ("Passed", "Completed", 0),
        ):
            with self.subTest(outcome=outcome, summary=summary, passed=passed):
                (results / "tests.trx").write_text(
                    f'<TestRun><Results><UnitTestResult testName="Example.Tests.Example" '
                    f'outcome="{outcome}" /></Results><ResultSummary outcome="{summary}">'
                    f'<Counters total="1" executed="1" notExecuted="0" passed="{passed}" />'
                    "</ResultSummary></TestRun>",
                    encoding="utf-8",
                )
                allowed = ["Example.Tests.Example"] if outcome == "NotExecuted" else []
                with self.assertRaises(ValueError):
                    net_runner.assert_test_results(results, allowed)

    def gate(self, script, config):
        (self.root / "config.json").write_text(json.dumps(config), encoding="utf-8")
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
        return subprocess.run(
            [sys.executable, str(script), "--root", str(self.root), "--config", "config.json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            check=False,
        )

    def test_net_runner_accepts_vstest_counters_that_include_skipped_tests(self):
        results = self.root / "results"
        results.mkdir()
        (results / "coverage.opencover.xml").write_text("<CoverageSession />", encoding="utf-8")
        (results / "tests.trx").write_text(
            '<TestRun><Results><UnitTestResult testName="Example.Tests.Passes" outcome="Passed" />'
            '<UnitTestResult testName="Example.Tests.InfrastructureUnavailable" outcome="NotExecuted" />'
            '</Results><ResultSummary><Counters total="2" executed="2" notExecuted="1" />'
            "</ResultSummary></TestRun>",
            encoding="utf-8",
        )
        self.assertEqual(
            results / "coverage.opencover.xml",
            net_runner.assert_test_results(results, ["Example.Tests.InfrastructureUnavailable"]),
        )

    def test_net_runner_accepts_vstest_counters_that_omit_not_executed_skips(self):
        results = self.root / "results"
        results.mkdir()
        (results / "coverage.opencover.xml").write_text("<CoverageSession />", encoding="utf-8")
        (results / "tests.trx").write_text(
            '<TestRun><Results><UnitTestResult testName="Example.Tests.Passes" outcome="Passed" />'
            '<UnitTestResult testName="Example.Tests.InfrastructureUnavailable" outcome="NotExecuted" />'
            '</Results><ResultSummary><Counters total="2" executed="1" notExecuted="0" />'
            "</ResultSummary></TestRun>",
            encoding="utf-8",
        )
        self.assertEqual(
            results / "coverage.opencover.xml",
            net_runner.assert_test_results(results, ["Example.Tests.InfrastructureUnavailable"]),
        )

    def test_python_no_branches_requires_evidence_and_no_missing_files(self):
        (self.root / "src/a.py").write_text("x = 1\n", encoding="utf-8")
        (self.root / "report.xml").write_text(
            '<coverage><packages><package><classes><class filename="a.py"><lines>'
            '<line number="1" hits="1"/></lines></class></classes></package></packages></coverage>',
            encoding="utf-8",
        )
        evidence = {
            "meta": {"branch_coverage": True},
            "files": {
                "src/a.py": {
                    "excluded_lines": [],
                    "summary": {
                        "covered_lines": 1,
                        "num_statements": 1,
                        "covered_branches": 0,
                        "num_branches": 0,
                    },
                }
            },
        }
        (self.root / "report.json").write_text(json.dumps(evidence), encoding="utf-8")
        config = {
            "include": ["src/**/*.py"],
            "reports": [{"path": "report.xml", "source_prefix": "src"}],
            "branch_evidence": "report.json",
        }
        result = self.gate(PYTHON_GATE, config)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("branches 0/0 (N/A", result.stdout)
        evidence["meta"]["branch_coverage"] = False
        (self.root / "report.json").write_text(json.dumps(evidence), encoding="utf-8")
        self.assertEqual(self.gate(PYTHON_GATE, config).returncode, 2)
        evidence["meta"]["branch_coverage"] = True
        (self.root / "report.json").write_text(json.dumps(evidence), encoding="utf-8")
        evidence["files"]["src/a.py"]["summary"]["covered_lines"] = 0
        (self.root / "report.json").write_text(json.dumps(evidence), encoding="utf-8")
        self.assertIn("counts differ", self.gate(PYTHON_GATE, config).stderr)
        evidence["files"]["src/a.py"]["summary"]["covered_lines"] = 1
        evidence["files"]["src/a.py"]["excluded_lines"] = [1]
        (self.root / "report.json").write_text(json.dumps(evidence), encoding="utf-8")
        self.assertIn("excluded source lines", self.gate(PYTHON_GATE, config).stderr)
        evidence["files"]["src/a.py"]["excluded_lines"] = []
        (self.root / "report.json").write_text(json.dumps(evidence), encoding="utf-8")
        (self.root / "src/unreported.py").write_text("y = 2\n", encoding="utf-8")
        self.assertIn("unreported.py", self.gate(PYTHON_GATE, config).stderr)

    def opencover(self, left, right):
        return f'''<CoverageSession><Modules><Module><ModuleName>App</ModuleName>
<Files><File uid="1" fullPath="/workspace/src/a.cs"/></Files><Classes><Class><FullName>App.C</FullName>
<Methods><Method><Name>System.Int32 App.C::M()</Name><SequencePoints>
<SequencePoint fileid="1" sl="1" vc="1"/></SequencePoints><BranchPoints>
<BranchPoint fileid="1" sl="1" offset="2" path="0" vc="{left}"/>
<BranchPoint fileid="1" sl="1" offset="2" path="1" vc="{right}"/>
</BranchPoints></Method></Methods></Class></Classes></Module></Modules></CoverageSession>'''

    def test_net_merge_complementary_branches_without_double_counting(self):
        (self.root / "src/a.cs").write_text("source", encoding="utf-8")
        first, second, output = (self.root / name for name in ("a.xml", "b.xml", "merged.xml"))
        first.write_text(self.opencover(1, 0), encoding="utf-8")
        second.write_text(self.opencover(0, 1), encoding="utf-8")
        identities = {
            (str(first), "App"): ("same-dll", "same-pdb"),
            (str(second), "App"): ("same-dll", "same-pdb"),
        }
        merge.merge_reports([first, second], ["src/a.cs"], output, identities)
        line = ET.parse(output).getroot().find("./packages/package/classes/class/lines/line")
        self.assertEqual(line.attrib["condition-coverage"], "100% (2/2)")
        result = self.gate(NET_GATE, {"include": ["src/**/*.cs"], "reports": ["merged.xml"]})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("branches 2/2", result.stdout)
        identities[(str(second), "App")] = ("different-dll", "same-pdb")
        with self.assertRaisesRegex(ValueError, "identity changed"):
            merge.merge_reports([first, second], ["src/a.cs"], output, identities)
        identities[(str(second), "App")] = ("same-dll", "same-pdb")
        second.write_text(self.opencover(0, 1).replace('path="1"', 'path="2"'), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "point inventory differs"):
            merge.merge_reports([first, second], ["src/a.cs"], output, identities)

    def test_net_merge_branch_only_line_uses_branch_hits_for_line_coverage(self):
        (self.root / "src/a.cs").write_text("first line\nbranch-only line\n", encoding="utf-8")
        report = self.root / "a.xml"
        output = self.root / "merged.xml"
        report.write_text(
            self.opencover(1, 0).replace(
                '<BranchPoint fileid="1" sl="1"',
                '<BranchPoint fileid="1" sl="2"',
            ),
            encoding="utf-8",
        )
        merge.merge_reports(
            [report],
            ["src/a.cs"],
            output,
            {(str(report), "App"): ("dll", "pdb")},
        )
        lines = ET.parse(output).getroot().findall("./packages/package/classes/class/lines/line")
        self.assertEqual(
            [(line.get("number"), line.get("hits")) for line in lines], [("1", "1"), ("2", "1")]
        )
        self.assertEqual(lines[1].get("condition-coverage"), "50% (1/2)")
        result = self.gate(
            NET_GATE,
            {"include": ["src/**/*.cs"], "reports": ["merged.xml"]},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("lines 2/2", result.stdout)
        self.assertIn("branches 1/2", result.stdout)

    def test_net_merge_covered_branch_marks_sequence_line_covered(self):
        (self.root / "src/a.cs").write_text("branch line\n", encoding="utf-8")
        report = self.root / "a.xml"
        output = self.root / "merged.xml"
        xml = self.opencover(1, 0).replace(
            '<SequencePoint fileid="1" sl="1" vc="1"/>',
            '<SequencePoint fileid="1" sl="1" vc="0"/>',
        )
        report.write_text(xml, encoding="utf-8")
        merge.merge_reports(
            [report],
            ["src/a.cs"],
            output,
            {(str(report), "App"): ("dll", "pdb")},
        )
        line = ET.parse(output).getroot().find("./packages/package/classes/class/lines/line")
        self.assertEqual(line.get("hits"), "1")
        self.assertEqual(line.get("condition-coverage"), "50% (1/2)")

    def test_net_missing_source_and_duplicate_class_names_fail(self):
        report = self.root / "a.xml"
        report.write_text(
            self.opencover(1, 0).replace("/workspace/src/a.cs", "a.cs"), encoding="utf-8"
        )
        with self.assertRaisesRegex(ValueError, "uniquely map"):
            merge.merge_reports(
                [report],
                ["src/a.cs", "src/nested/a.cs"],
                self.root / "merged.xml",
                {(str(report), "App"): ("dll", "pdb")},
            )


if __name__ == "__main__":
    unittest.main()
