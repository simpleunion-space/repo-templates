"""Check catalog structure, profile composition and generated contracts."""

import itertools
import json
import os
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

import yaml

from tools.scripts.verify_template import contract_requirements

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src"
GENERATOR = ROOT / "tools/generators/generate_repository.py"
PROFILES = (
    "base",
    "net",
    "net-library",
    "net-cliapp",
    "net-apiapp",
    "net-webapp",
    "net-workerapp",
    "net-desktopapp",
    "net-unity",
    "mkdocs-site",
    "roadmap",
    "python",
    "python-library",
    "python-cliapp",
    "python-apiapp",
    "python-webapp",
    "python-workerapp",
    "iac-base",
    "ansible",
    "salt",
)
CATALOG_COMPONENTS = tuple(f"{profile}-tmpl" for profile in PROFILES)
BUILD_COMPONENTS = {
    "net-library": ("TemplateProject.Core",),
    "net-cliapp": ("TemplateProject.CliApp",),
    "net-apiapp": ("TemplateProject.Api",),
    "net-webapp": ("TemplateProject.WebApp",),
    "net-workerapp": ("TemplateProject.WorkerApp",),
    "net-desktopapp": ("TemplateProject.DesktopApp",),
    "net-unity": ("TemplateProject",),
    "python-library": ("library",),
    "python-cliapp": ("cliapp",),
    "python-apiapp": ("apiapp",),
    "python-webapp": ("webapp",),
    "python-workerapp": ("workerapp",),
}
MIRRORED_COMPONENT_PROFILES = frozenset(BUILD_COMPONENTS)
REQUIRED_DIRECTORY_PATHS = ("src", "make", "tests", "tools")
REQUIRED_FILE_PATHS = (
    "README.md",
    "README_EN.md",
    "AGENTS.md",
    "AGENTS_EN.md",
    "CODESTYLE.md",
    "CODESTYLE_EN.md",
    "make/Makefile",
    "tools/scripts/verify.py",
    "tools/scripts/verify_template.py",
    "tools/scripts/tests.py",
    "tools/docker/Dockerfile",
    "tools/docker/verify.yaml",
    "tools/docker/tests.yaml",
)
BUILD_PATHS = ("tools/scripts/build.py", "tools/docker/build.yaml")
COMPOSE_RUNTIME_PROFILES = frozenset(
    (
        "net-apiapp",
        "net-workerapp",
        "net-webapp",
        "python-apiapp",
        "python-webapp",
        "python-workerapp",
        "mkdocs-site",
    )
)
PROFILE_DOCS_PROFILES = frozenset(
    (
        "net",
        "net-library",
        "net-cliapp",
        "net-apiapp",
        "net-workerapp",
        "net-webapp",
        "net-desktopapp",
        "net-unity",
        "mkdocs-site",
        "python",
        "python-library",
        "python-cliapp",
        "python-apiapp",
        "python-webapp",
        "python-workerapp",
    )
)
COMMON_WORKSPACE_RECOMMENDATIONS = (
    "editorconfig.editorconfig",
    "redhat.vscode-yaml",
)

WORKSPACE_RECOMMENDATIONS = {
    "base": COMMON_WORKSPACE_RECOMMENDATIONS,
    "net": COMMON_WORKSPACE_RECOMMENDATIONS + ("ms-dotnettools.csdevkit",),
    "net-library": COMMON_WORKSPACE_RECOMMENDATIONS + ("ms-dotnettools.csdevkit",),
    "net-cliapp": COMMON_WORKSPACE_RECOMMENDATIONS + ("ms-dotnettools.csdevkit",),
    "net-apiapp": COMMON_WORKSPACE_RECOMMENDATIONS + ("ms-dotnettools.csdevkit",),
    "net-workerapp": COMMON_WORKSPACE_RECOMMENDATIONS + ("ms-dotnettools.csdevkit",),
    "net-webapp": COMMON_WORKSPACE_RECOMMENDATIONS + ("ms-dotnettools.csdevkit",),
    "net-desktopapp": COMMON_WORKSPACE_RECOMMENDATIONS + ("ms-dotnettools.csdevkit",),
    "mkdocs-site": COMMON_WORKSPACE_RECOMMENDATIONS,
    "roadmap": COMMON_WORKSPACE_RECOMMENDATIONS,
    "python": COMMON_WORKSPACE_RECOMMENDATIONS + ("ms-python.python", "charliermarsh.ruff"),
    "python-library": COMMON_WORKSPACE_RECOMMENDATIONS + ("ms-python.python", "charliermarsh.ruff"),
    "python-cliapp": COMMON_WORKSPACE_RECOMMENDATIONS + ("ms-python.python", "charliermarsh.ruff"),
    "python-apiapp": COMMON_WORKSPACE_RECOMMENDATIONS + ("ms-python.python", "charliermarsh.ruff"),
    "python-webapp": COMMON_WORKSPACE_RECOMMENDATIONS + ("ms-python.python", "charliermarsh.ruff"),
    "python-workerapp": COMMON_WORKSPACE_RECOMMENDATIONS
    + ("ms-python.python", "charliermarsh.ruff"),
    "net-unity": COMMON_WORKSPACE_RECOMMENDATIONS
    + ("ms-dotnettools.csdevkit", "Unity.unity-debug"),
    "iac-base": COMMON_WORKSPACE_RECOMMENDATIONS,
    "ansible": COMMON_WORKSPACE_RECOMMENDATIONS + ("redhat.ansible",),
    "salt": COMMON_WORKSPACE_RECOMMENDATIONS,
}

WORKSPACE_EXCLUDED_PATHS = (
    "**/.cache",
    "**/bin",
    "**/builds",
    "**/Library",
    "**/Logs",
    "**/obj",
    "**/Temp",
)


def tree_files(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def tree_directories(root: Path) -> set[str]:
    return {path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_dir()}


def tree_snapshot(
    root: Path, *, ignore_dotnet_outputs: bool = False
) -> dict[str, tuple[str, str | None]]:
    snapshot = {}
    for path in root.rglob("*"):
        relative = path.relative_to(root)
        if ignore_dotnet_outputs and {"bin", "obj"}.intersection(relative.parts):
            continue
        if path.is_dir():
            snapshot[relative.as_posix()] = ("directory", None)
        else:
            snapshot[relative.as_posix()] = ("file", path.read_bytes())
    return snapshot


def snapshot_drift(
    before: dict[str, tuple[str, str | None]],
    after: dict[str, tuple[str, str | None]],
) -> set[str]:
    return {path for path in set(before) | set(after) if before.get(path) != after.get(path)}


def direct_directories(root: Path) -> set[str]:
    return {path.name for path in root.iterdir() if path.is_dir()}


def has_real_content(root: Path) -> bool:
    return any(path.is_file() and path.name != ".gitkeep" for path in root.rglob("*"))


def has_unsafe_path_characters(path: str) -> bool:
    return any(character in path for character in "*?[]<>|:")


def unresolved_token_paths(root: Path) -> set[str]:
    return {path.relative_to(root).as_posix() for path in root.rglob("*") if "{{" in path.name}


class TemplateCatalogTests(unittest.TestCase):
    def run_generator(self, command: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(command, text=True, capture_output=True, check=False)

    def generate(self, destination: Path, profile: str, *profiles: str):
        command = [
            sys.executable,
            str(GENERATOR),
            "--profile",
            profile,
            "--name",
            "TemplateProject",
            "--destination",
            str(destination),
        ]
        for extra in profiles:
            command.extend(("--with-profile", extra))
        return self.run_generator(command)

    def assert_component_mirroring(self, repository: Path) -> None:
        self.assertEqual(
            direct_directories(repository / "src"),
            direct_directories(repository / "tests"),
        )

    def assert_generated_workspace(self, repository: Path, profile: str) -> None:
        workspace_path = repository / "TemplateProject.code-workspace"
        workspace = json.loads(workspace_path.read_text(encoding="utf-8"))
        self.assertEqual([{"path": "."}], workspace["folders"])
        self.assertEqual(
            WORKSPACE_RECOMMENDATIONS[profile],
            tuple(workspace["extensions"]["recommendations"]),
        )
        expected_exclusions = {path: True for path in WORKSPACE_EXCLUDED_PATHS}
        for setting in ("files.exclude", "search.exclude"):
            self.assertEqual(expected_exclusions, workspace["settings"][setting])
        expected_watchers = {f"{path}/**": True for path in WORKSPACE_EXCLUDED_PATHS}
        self.assertEqual(
            expected_watchers,
            workspace["settings"]["files.watcherExclude"],
        )
        self.assertNotIn("tasks", workspace)
        self.assertNotIn("launch", workspace)
        if profile.startswith("net"):
            solution_path = repository / "TemplateProject.slnx"
            self.assertTrue(solution_path.is_file(), profile)
            self.assertFalse((repository / "src" / solution_path.name).exists())
            solution = solution_path.read_text(encoding="utf-8")
            self.assertNotIn('Path="../tests/', solution)
            if profile == "net-library":
                self.assertIn('Path="src/TemplateProject.Core/', solution)
                self.assertIn('Path="tests/TemplateProject.Core/', solution)
            else:
                self.assertNotIn("TemplateProject.Core", solution, profile)
            expected_application = {
                "net-cliapp": "CliApp",
                "net-apiapp": "Api",
                "net-workerapp": "WorkerApp",
                "net-webapp": "WebApp",
                "net-desktopapp": "DesktopApp",
            }.get(profile)
            if expected_application is not None:
                self.assertIn(f'Path="src/TemplateProject.{expected_application}/', solution)
                self.assertIn(f'Path="tests/TemplateProject.{expected_application}/', solution)

    def assert_generated_common_layout(self, repository: Path, profile: str) -> None:
        for directory in REQUIRED_DIRECTORY_PATHS + ("tools/scripts", "tools/docker"):
            self.assertTrue((repository / directory).is_dir(), directory)
        for file in REQUIRED_FILE_PATHS:
            self.assertTrue((repository / file).is_file(), file)
        can_build = profile == "mkdocs-site" or profile.startswith(("net", "python"))
        for file in BUILD_PATHS:
            self.assertEqual(can_build, (repository / file).is_file(), (profile, file))
        self.assertFalse((repository / "tools/scripts/run_environment.py").exists())
        compose_files = sorted((repository / "tools" / "docker").glob("*.yaml"))
        self.assertTrue(compose_files, profile)
        for compose_file in compose_files:
            compose_document = yaml.safe_load(compose_file.read_text(encoding="utf-8"))
            self.assertEqual("templateproject", compose_document.get("name"), compose_file)
        compose = repository / "tools" / "docker" / "compose.yaml"
        self.assertEqual(profile in COMPOSE_RUNTIME_PROFILES, compose.is_file(), profile)
        if compose.is_file():
            compose_document = yaml.safe_load(compose.read_text(encoding="utf-8"))
            self.assertEqual("templateproject", compose_document["name"], profile)
            if profile == "mkdocs-site":
                self.assertEqual({"site"}, set(compose_document["services"]), profile)
            else:
                service_name = {
                    "net-apiapp": "api",
                    "net-webapp": "web",
                    "net-workerapp": "worker",
                    "python-apiapp": "api",
                    "python-webapp": "web",
                    "python-workerapp": "worker",
                }[profile]
                self.assertEqual({service_name}, set(compose_document["services"]), profile)
        self.assertFalse((repository / "tools" / "verify.ps1").exists())
        for platform_path in (
            ".github",
            ".gitlab",
            ".gitlab-ci.yml",
            ".gitverse",
            "gitflic-ci.yaml",
        ):
            self.assertFalse((repository / platform_path).exists(), (profile, platform_path))
        self.assert_generated_workspace(repository, profile)
        agents = (repository / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("Правила проекта", agents, profile)
        current = profile
        while current != "base":
            self.assertIn(f"# Profile overlay: {current}", agents, profile)
            manifest = json.loads(
                (SOURCE / f"{current}-tmpl/.template/profile.json").read_text(encoding="utf-8")
            )
            current = manifest["parentProfile"]
        result = subprocess.run(
            [
                "make",
                "-n",
                "-f",
                "make/Makefile",
                "LOCAL_PROJECT=src/Example.csproj",
                "CONFIG=Release",
                "ENV=local_docker",
                "help",
                "verify",
                "tests",
                "build",
                "up",
                "down",
            ],
            cwd=repository,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)

        if profile in MIRRORED_COMPONENT_PROFILES:
            self.assert_component_mirroring(repository)
        elif profile in {"mkdocs-site", "roadmap"}:
            self.assertEqual(set(), direct_directories(repository / "tests"), profile)
            expected_tests = (
                {"test_site.py"}
                if profile == "mkdocs-site"
                else {"test_roadmap.py", "test_coverage_gate.py", "test_roadmap_extra.py"}
            )
            self.assertEqual(expected_tests, set(tree_files(repository / "tests")), profile)
        else:
            self.assertEqual(set(), direct_directories(repository / "tests"), profile)
            self.assertEqual({".gitkeep"}, set(tree_files(repository / "tests")), profile)

        self.assertEqual(
            has_real_content(SOURCE / "base-tmpl" / "docs") or profile in PROFILE_DOCS_PROFILES,
            (repository / "docs").is_dir(),
            profile,
        )

        if profile == "mkdocs-site":
            self.assertTrue((repository / "tests" / "test_site.py").is_file())
            self.assertFalse((repository / "tests" / ".gitkeep").exists())
            self.assertFalse((repository / "src" / ".gitkeep").exists())
            self.assertFalse((repository / "docs" / "site").exists())

        self.assertFalse((repository / "build").exists(), profile)
        self.assertFalse((repository / "builds").exists(), profile)
        receipt = json.loads((repository / "templates.json").read_text(encoding="utf-8"))
        self.assertEqual(receipt["source"], "working-tree")
        entries = receipt["templates"]
        self.assertEqual(
            {(ROOT / "VERSION").read_text().strip()}, {entry["version"] for entry in entries}
        )
        self.assertTrue({"base", profile} <= {entry["profile"] for entry in entries})
        requirements = receipt["contract"]["pathRequirements"]
        self.assertIn({"path": "make/Makefile", "kind": "file", "status": "required"}, requirements)
        self.assertFalse(
            any(
                has_unsafe_path_characters(item["path"]) or "{{" in item["path"]
                for item in requirements
            )
        )
        self.assertFalse((repository / ".template/applied.json").exists())

    def test_catalog_layout_and_documents(self) -> None:
        for name in (
            "README.md",
            "README_EN.md",
            "AGENTS.md",
            "AGENTS_EN.md",
            "CODESTYLE.md",
            "CODESTYLE_EN.md",
        ):
            self.assertTrue((ROOT / name).is_file(), name)
        for name in (
            "README.md",
            "README_EN.md",
            "development.md",
            "development_EN.md",
            "architecture.md",
            "architecture_EN.md",
            "index.md",
            "index_EN.md",
            "template-adoption.md",
            "template-adoption_EN.md",
            "root-coverage.md",
            "root-coverage_EN.md",
            "_config.yml",
            "_layouts/default.html",
        ):
            self.assertTrue((ROOT / "docs" / name).is_file(), name)
        for directory in REQUIRED_DIRECTORY_PATHS + (
            "docs",
            "tools/scripts",
            "tools/docker",
        ):
            self.assertTrue((ROOT / directory).is_dir(), directory)
        self.assertFalse((ROOT / "base-tmpl").exists())
        self.assertFalse((ROOT / "iac-tmpl").exists())
        self.assertFalse((ROOT / "tools" / "New-RepositoryFromTemplate.ps1").exists())
        self.assertFalse((ROOT / "tools" / "New-RepositoryFromTemplate.sh").exists())
        self.assertTrue(GENERATOR.is_file())
        self.assertTrue((ROOT / "tools/generators/update_repository.py").is_file())
        self.assertEqual(set(CATALOG_COMPONENTS), direct_directories(SOURCE))
        self.assertEqual(set(), direct_directories(ROOT / "tests") - {"__pycache__"})
        self.assertEqual(
            {
                "test_build_catalog.py",
                "test_ci_checks.py",
                "test_contract_rename.py",
                "test_dependency_versions.py",
                "test_generator_paths.py",
                "test_coverage_integration.py",
                "test_cli_smoke_coverage.py",
                "cli_smoke_e2e.py",
                "prepare_cli_offline_image.py",
                "test_named_generator.py",
                "test_named_dotnet.py",
                "test_named_entrypoints.py",
                "test_named_python.py",
                "test_named_unity.py",
                "test_roadmap_contract.py",
                "test_make_portable.py",
                "test_templates.py",
                "test_ansible_local_vm_contract.py",
                "test_base_build_ignore.py",
                "test_root_coverage.py",
                "test_release_workflow.py",
                "test_versioned_update.py",
            },
            {path.name for path in (ROOT / "tests").iterdir() if path.is_file()},
        )

    def test_catalog_root_implements_base_contract(self) -> None:
        base_template = SOURCE / "base-tmpl"
        requirements = contract_requirements(ROOT, catalog=True)
        paths = {requirement["path"] for requirement in requirements}
        self.assertIn("repo-template.code-workspace", paths)
        self.assertNotIn("templates.json", paths)
        self.assertNotIn("tools/scripts/run_unit_tests.py", paths)
        for requirement in requirements:
            if requirement["status"] != "required":
                continue
            relative_path = requirement["path"]
            target = ROOT / relative_path
            if requirement["kind"] == "directory":
                self.assertTrue(target.is_dir(), relative_path)
            else:
                self.assertTrue(target.is_file(), relative_path)

        self.assertTrue((ROOT / "docs").is_dir())
        self.assertFalse((ROOT / "tools" / "docker" / "tests.Dockerfile").exists())
        self.assertEqual(
            (base_template / ".editorconfig").read_text(encoding="utf-8"),
            (ROOT / ".editorconfig").read_text(encoding="utf-8"),
        )
        self.assertEqual(
            (base_template / ".gitattributes").read_text(encoding="utf-8"),
            (ROOT / ".gitattributes").read_text(encoding="utf-8"),
        )
        self.assertEqual(
            (base_template / ".dockerignore").read_text(encoding="utf-8"),
            (ROOT / ".dockerignore").read_text(encoding="utf-8").removesuffix("build/\n"),
        )
        expected_gitignore = (base_template / ".gitignore").read_text(encoding="utf-8")
        self.assertEqual(
            expected_gitignore + "/build/\n",
            (ROOT / ".gitignore").read_text(encoding="utf-8"),
        )
        expected_workspace = (
            (base_template / "{{PRJ_NAME}}.code-workspace")
            .read_text(encoding="utf-8")
            .replace("{{PRJ_NAME}}", "repo-template")
        )
        self.assertEqual(
            expected_workspace,
            (ROOT / "repo-template.code-workspace").read_text(encoding="utf-8"),
        )

        verify = (ROOT / "tools" / "scripts" / "verify.py").read_text(encoding="utf-8")
        self.assertIn("verify_template", verify)
        self.assertNotIn("unittest", verify)
        self.assertTrue((ROOT / "tools" / "build_catalog.py").is_file())
        expected_services = {
            "verify.yaml": "verify",
            "build.yaml": "build",
            "tests.yaml": "tests",
        }
        for compose_file, service in expected_services.items():
            content = (ROOT / "tools" / "docker" / compose_file).read_text(encoding="utf-8")
            self.assertTrue(content.startswith("name: repo-template\n"), compose_file)
            self.assertIn("dockerfile: Dockerfile", content, compose_file)
            self.assertIn(f"services:\n  {service}:", content, compose_file)
        compose = (ROOT / "tools" / "docker" / "compose.yaml").read_text(encoding="utf-8")
        self.assertTrue(compose.startswith("name: repo-template\n"))

        self.assertEqual(set(CATALOG_COMPONENTS), direct_directories(SOURCE))
        self.assertEqual(
            {
                "test_build_catalog.py",
                "test_ci_checks.py",
                "test_contract_rename.py",
                "test_dependency_versions.py",
                "test_generator_paths.py",
                "test_coverage_integration.py",
                "test_cli_smoke_coverage.py",
                "cli_smoke_e2e.py",
                "prepare_cli_offline_image.py",
                "test_named_generator.py",
                "test_named_dotnet.py",
                "test_named_entrypoints.py",
                "test_named_python.py",
                "test_named_unity.py",
                "test_roadmap_contract.py",
                "test_make_portable.py",
                "test_templates.py",
                "test_ansible_local_vm_contract.py",
                "test_base_build_ignore.py",
                "test_root_coverage.py",
                "test_release_workflow.py",
                "test_versioned_update.py",
            },
            {path.name for path in (ROOT / "tests").iterdir() if path.is_file()},
        )
        self.assertTrue(GENERATOR.is_file())
        self.assertTrue((ROOT / "tools/generators/update_repository.py").is_file())
        self.assertEqual(
            {
                "Makefile",
                "common.mk",
            },
            {path.name for path in (ROOT / "make").iterdir() if path.is_file()},
        )
        for root_only_path in (
            ".yamllint",
            ".github/PULL_REQUEST_TEMPLATE.md",
            "docs/_config.yml",
            "docs/_layouts/default.html",
        ):
            self.assertTrue((ROOT / root_only_path).is_file(), root_only_path)
        dockerfile = (ROOT / "tools" / "docker" / "Dockerfile").read_text(encoding="utf-8")
        for required_tool in (
            "FROM ubuntu:24.04",
            "jekyll",
            "python3",
        ):
            self.assertIn(required_tool, dockerfile)
        requirements = ROOT / "tools/docker/requirements-dev.txt"
        pins = requirements.read_text(encoding="utf-8").splitlines()
        self.assertEqual(
            {"coverage", "pyyaml", "ruff", "yamllint"}, {pin.split("==")[0] for pin in pins}
        )
        self.assertIn("COPY requirements-dev.txt /tmp/catalog-requirements-dev.txt", dockerfile)
        self.assertIn("pip install --no-cache-dir -r /tmp/catalog-requirements-dev.txt", dockerfile)
        project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        dynamic = project["tool"]["setuptools"]["dynamic"]
        self.assertEqual(["VERSION"], dynamic["version"]["file"])
        self.assertEqual(
            [requirements.relative_to(ROOT).as_posix()],
            dynamic["optional-dependencies"]["dev"]["file"],
        )
        for removed_tool in ("powershell", "nodejs", "shellcheck", "PSScriptAnalyzer"):
            self.assertNotIn(removed_tool, dockerfile)
        unexpected_token_paths = {
            path.relative_to(ROOT).as_posix()
            for path in ROOT.rglob("*")
            if "{{" in path.name
            and path.relative_to(ROOT).parts[0]
            not in {".git", ".cache", ".tmp", "build", "builds", "reports", "src"}
        }
        self.assertEqual(set(), unexpected_token_paths)

    def test_shared_issue_templates_match_github_forms(self) -> None:
        github = ROOT / ".github"
        merge_template = ".github/PULL_REQUEST_TEMPLATE.md"
        readmes = [
            (ROOT / name).read_text(encoding="utf-8") for name in ("README.md", "README_EN.md")
        ]
        for issue_kind in ("Bug", "Feature"):
            form = yaml.safe_load(
                (github / f"ISSUE_TEMPLATE/{issue_kind.lower()}.yml").read_text(encoding="utf-8")
            )
            template = ROOT / f"docs/issue-templates/{issue_kind}.md"
            markdown = template.read_text(encoding="utf-8")
            fields = [field["attributes"] for field in form["body"] if field["type"] != "markdown"]
            self.assertEqual(
                [field["label"] for field in fields],
                re.findall(r"^## (.+)$", markdown, re.MULTILINE),
            )
            for option in fields[-1]["options"]:
                self.assertIn(f"- [ ] {option['label']}", markdown)
            for readme in readmes:
                self.assertIn(f"({template.relative_to(ROOT).as_posix()})", readme)
        for readme in readmes:
            self.assertIn(f"({merge_template})", readme)

    def test_gitverse_tag_push_and_manual_release_use_a_separate_source_checkout(self) -> None:
        verse = yaml.load(
            (ROOT / ".gitverse/workflows/release.yaml").read_text(encoding="utf-8"),
            Loader=yaml.BaseLoader,
        )
        self.assertEqual({"push", "workflow_dispatch"}, set(verse["on"]))
        self.assertEqual({"tags": ["v*"]}, verse["on"]["push"])
        inputs = verse["on"]["workflow_dispatch"]["inputs"]
        self.assertEqual({"tag", "mode"}, set(inputs))
        self.assertEqual("string", inputs["tag"]["type"])
        self.assertEqual("true", inputs["tag"]["required"])
        self.assertEqual("choice", inputs["mode"]["type"])
        self.assertEqual(["check", "publish", "compare"], inputs["mode"]["options"])
        self.assertEqual("check", inputs["mode"]["default"])
        release = verse["jobs"]["release"]
        self.assertIn(
            "gitverse.event_name == 'push' && startsWith(gitverse.ref, 'refs/tags/')",
            release["if"],
        )
        self.assertIn(
            "gitverse.event_name == 'workflow_dispatch' && gitverse.ref == 'refs/heads/master'",
            release["if"],
        )
        self.assertEqual("ubuntu-latest", release["runs-on"])
        self.assertEqual("release-tools", release["defaults"]["run"]["working-directory"])
        for name, event, manual in (
            ("RELEASE_TAG", "gitverse.ref_name", "inputs.tag"),
            ("RELEASE_MODE", "'publish'", "inputs.mode"),
        ):
            self.assertEqual(
                f"${{{{ gitverse.event_name == 'push' && {event} || {manual} }}}}",
                release["env"][name],
            )
        steps = release["steps"]
        checkouts = [step["with"] for step in steps if "actions/checkout@" in step.get("uses", "")]
        self.assertEqual(["release-tools", "release-source"], [step["path"] for step in checkouts])
        self.assertEqual("refs/tags/${{ env.RELEASE_TAG }}", checkouts[1]["ref"])
        self.assertTrue(all(step["persist-credentials"] == "false" for step in checkouts))
        access = next(step for step in steps if step["name"] == "Check GitVerse release API access")
        self.assertNotIn("if", access)
        commands = [step for step in steps if "run" in step and step["run"].startswith("python3")]
        self.assertEqual(
            [
                f"python3 -m tools.scripts.release_workflow {stage} --source-root ../release-source"
                for stage in (
                    "gitverse-preflight",
                    "checks",
                    "archive",
                    "publish --host gitverse",
                    "gitverse-compare",
                )
            ],
            [step["run"] for step in commands],
        )
        for step in commands[1:-1]:
            self.assertEqual("${{ env.RELEASE_MODE == 'publish' }}", step["if"])
        self.assertEqual(
            "${{ env.RELEASE_MODE == 'publish' || env.RELEASE_MODE == 'compare' }}",
            commands[-1]["if"],
        )
        token = "${{ secrets.REPO_RELEASE_TOKEN }}"
        self.assertEqual(token, access["env"]["GITVERSE_API_TOKEN"])
        self.assertEqual(token, commands[-2]["env"]["GITVERSE_API_TOKEN"])
        self.assertEqual(token, commands[-1]["env"]["GITVERSE_API_TOKEN"])
        for path in (".gitlab", ".gitlab-ci.yml", "gitflic-ci.yaml"):
            self.assertFalse((ROOT / path).exists(), path)

    def test_github_catalog_integration_is_root_only(self) -> None:
        github = ROOT / ".github"
        workflows = github / "workflows"
        self.assertTrue(github.is_dir())
        self.assertTrue((github / "PULL_REQUEST_TEMPLATE.md").is_file())
        workflows_content = {
            path.name: path.read_text(encoding="utf-8") for path in workflows.glob("*.yaml")
        }
        self.assertEqual({"ci.yaml", "release.yaml"}, set(workflows_content))
        self.assertEqual(set(), {path.name for path in workflows.glob("*.yml")})
        for name, content in workflows_content.items():
            self.assertNotIn("pull_request_target", content, name)

        release = workflows_content["release.yaml"]
        self.assertIn("runs-on: ubuntu-24.04", release)
        workflow = yaml.load(release, Loader=yaml.BaseLoader)
        self.assertEqual({"push": {"tags": ["v*"]}}, workflow["on"])
        self.assertEqual({"contents": "read"}, workflow["permissions"])
        jobs = workflow["jobs"]
        self.assertEqual({"checks", "archive", "publish"}, set(jobs))
        for job in ("checks", "archive"):
            self.assertNotIn("permissions", jobs[job])
        self.assertEqual("checks", jobs["archive"]["needs"])
        self.assertEqual({"contents": "write"}, jobs["publish"]["permissions"])
        self.assertEqual("archive", jobs["publish"]["needs"])
        self.assertEqual({"CONFIG", "RELEASE_TAG"}, set(workflow["env"]))
        for job in jobs.values():
            self.assertEqual("refs/tags/${{ env.RELEASE_TAG }}", job["steps"][0]["with"]["ref"])
        archive = next(
            step["with"]
            for step in jobs["archive"]["steps"]
            if step.get("with", {}).get("name") == "release-assets"
        )
        self.assertEqual("release-assets/*.tar.gz", archive["path"])
        gitverse = yaml.load(
            (ROOT / ".gitverse/workflows/release.yaml").read_text(encoding="utf-8"),
            Loader=yaml.BaseLoader,
        )
        pinned_image = jobs["archive"]["container"]["image"]
        self.assertEqual(pinned_image, gitverse["jobs"]["release"]["container"]["image"])
        self.assertRegex(pinned_image, r"^python:\d+\.\d+\.\d+-bookworm$")
        for path in (workflows / "ci.yaml", ROOT / ".gitverse/workflows/ci.yaml"):
            content = path.read_text(encoding="utf-8")
            ci = yaml.load(content, Loader=yaml.BaseLoader)
            self.assertEqual({"push", "pull_request"}, set(ci["on"]))
            self.assertEqual({"contents": "read"}, ci["permissions"])
            self.assertNotIn("secrets.", content)
            self.assertIn("Upload Markdown reports", content)
            self.assertIn("ci_checks whitespace", content)
        for content in (
            *workflows_content.values(),
            (ROOT / ".gitverse/workflows/release.yaml").read_text(encoding="utf-8"),
            (ROOT / ".gitverse/workflows/ci.yaml").read_text(encoding="utf-8"),
        ):
            for action in re.findall(r"^\s+.*uses:\s+(\S+)", content, re.MULTILINE):
                self.assertRegex(action, r"@v\d+(?:\.\d+){0,2}$")
        self.assertIn("RELEASE_TAG", release)
        self.assertIn("actions/checkout@", release)
        for operation in ("source", "archive", "publish --host github"):
            self.assertIn(f"python3 -m tools.scripts.release_workflow {operation}", release)
        self.assertNotIn("shell: bash", release)
        self.assertNotIn("run: |", release)
        self.assertIn("GH_TOKEN", release)
        self.assertIn("contents: write", release)
        self.assertLess(
            release.index("Create deterministic release archive"),
            release.index("Upload and publish the release archive"),
        )
        self.assertIn("python3 -m tools.scripts.ci_checks docker", release)

        pull_request_template = (github / "PULL_REQUEST_TEMPLATE.md").read_text(encoding="utf-8")
        for required_text in (
            "tests",
            "verify",
            "build",
            "Russian and English documentation",
            "secrets",
            "# Pull request / Запрос на слияние",
            "## Shared checklist / Общая проверка",
            "## repo-template checklist / Проверка repo-template",
        ):
            self.assertIn(required_text, pull_request_template)
        self.assertNotIn("CodeQL", pull_request_template)

        issue_templates = github / "ISSUE_TEMPLATE"
        self.assertEqual(
            {"bug.yml", "config.yml", "feature.yml", "private-contact.yml"},
            {path.name for path in issue_templates.glob("*.yml")},
        )
        self.assertEqual(
            "blank_issues_enabled: false\n",
            (issue_templates / "config.yml").read_text(encoding="utf-8"),
        )
        contact = yaml.safe_load(
            (issue_templates / "private-contact.yml").read_text(encoding="utf-8")
        )
        self.assertEqual(["markdown", "checkboxes"], [field["type"] for field in contact["body"]])
        self.assertTrue(contact["body"][1]["attributes"]["options"][0]["required"])
        for label in contact["name"].split(" / "):
            self.assertIn(label, (ROOT / "SECURITY.md").read_text(encoding="utf-8"))
        expected_issue_fields = {
            "bug.yml": ("area", "environment", "steps", "expected", "actual"),
            "feature.yml": (
                "area",
                "problem",
                "proposal",
                "acceptance",
                "alternatives",
            ),
        }
        for filename, fields in expected_issue_fields.items():
            content = (issue_templates / filename).read_text(encoding="utf-8")
            for field in fields + ("safe-data",):
                self.assertIn(f"id: {field}", content, filename)
            self.assertIn(" / ", content, filename)
            self.assertIn("secrets", content, filename)
            self.assertIn("персональные данные", content, filename)
            self.assertNotIn("labels:", content, filename)
            self.assertNotIn("assignees:", content, filename)
            self.assertNotIn("projects:", content, filename)

        for unwanted in (
            github / "dependabot.yml",
            github / "labels.json",
            github / "rulesets",
            workflows / "ci.yml",
            workflows / "codeql.yml",
            workflows / "project-item.yml",
            workflows / "sync-labels.yml",
            ROOT / "SECURITY_EN.md",
            ROOT / "SUPPORT.md",
            ROOT / "SUPPORT_EN.md",
            ROOT / "docs" / "assets" / "social-preview.png",
        ):
            self.assertFalse(unwanted.exists(), unwanted)
        for guide in (ROOT / "CONTRIBUTING.md", ROOT / "SECURITY.md"):
            self.assertTrue(guide.is_file(), guide)

        self.assertFalse(any(SOURCE.rglob(".github")))

    def test_site_quick_start_and_changelog(self) -> None:
        for index, routes in (
            (
                "index.md",
                (
                    "architecture/",
                    "template-adoption/",
                    "template-update/",
                    "changelog/",
                ),
            ),
            (
                "index_EN.md",
                (
                    "../architecture_EN/",
                    "../template-adoption_EN/",
                    "../template-update_EN/",
                    "../changelog_EN/",
                ),
            ),
        ):
            content = (ROOT / "docs" / index).read_text(encoding="utf-8")
            self.assertIn("layout: default", content)
            self.assertIn("make -f make/Makefile generate", content)
            for route in routes:
                self.assertIn(f'href="{route}"', content)

        version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        for suffix, language in (("", "ru"), ("_EN", "en")):
            changelog = ROOT / f"CHANGELOG{suffix}.md"
            page = ROOT / "docs" / f"changelog{suffix}.md"
            _, header, body = page.read_text(encoding="utf-8").split("---\n", 2)
            self.assertEqual(language, yaml.safe_load(header)["lang"])
            self.assertEqual(changelog.read_text(encoding="utf-8").strip(), body.strip())
            self.assertEqual(f"## {version}", re.search(r"^## .+$", body, re.MULTILINE)[0])

    def test_profile_manifests_form_an_acyclic_graph(self) -> None:
        base = json.loads(
            (SOURCE / "base-tmpl" / ".template" / "template.json").read_text(encoding="utf-8")
        )
        self.assertEqual(2, base["schemaVersion"])
        base_requirements = {
            (item["path"], item["kind"]): item["status"] for item in base["pathRequirements"]
        }
        self.assertEqual(
            "required",
            base_requirements[("{{PRJ_NAME}}.code-workspace", "file")],
        )
        self.assertEqual(
            "optional",
            base_requirements[("tools/docker/compose.yaml", "file")],
        )
        manifests = {}
        for profile in PROFILES[1:]:
            manifest = json.loads(
                (SOURCE / f"{profile}-tmpl" / ".template" / "profile.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(profile, manifest["id"])
            self.assertEqual(2, manifest["schemaVersion"])
            self.assertEqual(base["schemaVersion"], manifest["requiredBaseSchemaVersion"])
            manifests[profile] = manifest

        net_requirements = {
            (item["path"], item["kind"]): item["status"]
            for item in manifests["net"]["pathRequirements"]
        }
        self.assertEqual("required", net_requirements[("{{PRJ_NAME}}.slnx", "file")])
        dotnet_dockerignore = (SOURCE / "net-tmpl" / "fragments" / ".dockerignore").read_text(
            encoding="utf-8"
        )
        self.assertIn("**/bin/**", dotnet_dockerignore)
        self.assertIn("**/obj/**", dotnet_dockerignore)
        self.assertEqual("net", manifests["net-library"]["parentProfile"])
        self.assertEqual("net", manifests["net-cliapp"]["parentProfile"])
        self.assertEqual("net", manifests["net-apiapp"]["parentProfile"])
        self.assertEqual("net", manifests["net-workerapp"]["parentProfile"])
        self.assertEqual("net", manifests["net-webapp"]["parentProfile"])
        self.assertEqual("net", manifests["net-desktopapp"]["parentProfile"])
        self.assertEqual("net", manifests["net-unity"]["parentProfile"])
        for profile in (
            "python-library",
            "python-cliapp",
            "python-apiapp",
            "python-webapp",
            "python-workerapp",
        ):
            self.assertEqual("python", manifests[profile]["parentProfile"])
        self.assertEqual("iac-base", manifests["ansible"]["parentProfile"])
        ansible_paths = {item["path"] for item in manifests["ansible"]["pathRequirements"]}
        self.assertIn("tools/scripts/verify.py", ansible_paths)
        self.assertIn("tools/scripts/tests.py", ansible_paths)
        for path in BUILD_PATHS:
            self.assertNotIn((path, "file"), base_requirements)
            self.assertNotIn(path, ansible_paths)
            for profile in ("net", "python", "mkdocs-site"):
                self.assertIn(
                    {"path": path, "kind": "file", "status": "required"},
                    manifests[profile]["pathRequirements"],
                )
        self.assertEqual("iac-base", manifests["salt"]["parentProfile"])

        for manifest in (base, *manifests.values()):
            for requirement in manifest["pathRequirements"]:
                self.assertEqual({"path", "kind", "status"}, set(requirement))
                self.assertIn(requirement["kind"], {"file", "directory"})
                self.assertIn(requirement["status"], {"required", "optional"})
                self.assertFalse(Path(requirement["path"]).is_absolute())
                self.assertNotIn("..", Path(requirement["path"]).parts)
                self.assertFalse(has_unsafe_path_characters(requirement["path"]))
                self.assertFalse(
                    requirement["path"] == ".github" or requirement["path"].startswith(".github/")
                )

        for profile, manifest in manifests.items():
            seen = set()
            current = profile
            while current != "base":
                self.assertNotIn(current, seen)
                seen.add(current)
                parent = manifests[current]["parentProfile"]
                expected = (
                    base["schemaVersion"]
                    if parent == "base"
                    else manifests[parent]["schemaVersion"]
                )
                self.assertEqual(expected, manifests[current]["requiredParentSchemaVersion"])
                current = parent

        for manifest in manifests.values():
            self.assertFalse(
                any(
                    item["path"].split("/")[0] in {"build", "builds"}
                    for item in manifest["pathRequirements"]
                )
            )

        for profile in COMPOSE_RUNTIME_PROFILES:
            requirements = {
                (item["path"], item["kind"]): item["status"]
                for item in manifests[profile]["pathRequirements"]
            }
            self.assertEqual(
                "required",
                requirements[("tools/docker/compose.yaml", "file")],
                profile,
            )

        for profile in (
            "net",
            "net-apiapp",
            "net-webapp",
            "net-workerapp",
            "net-library",
            "net-cliapp",
            "net-desktopapp",
            "net-unity",
        ):
            self.assertEqual("net-components", manifests[profile]["compositionGroup"])
        self.assertEqual("python-components", manifests["python"]["compositionGroup"])
        for profile in (
            "python-library",
            "python-cliapp",
            "python-apiapp",
            "python-webapp",
            "python-workerapp",
        ):
            self.assertEqual("python-components", manifests[profile]["compositionGroup"])
        self.assertEqual(10, manifests["net-apiapp"]["compositionOrder"])
        self.assertEqual(20, manifests["net-webapp"]["compositionOrder"])
        self.assertEqual(30, manifests["net-workerapp"]["compositionOrder"])
        self.assertEqual(40, manifests["net-library"]["compositionOrder"])
        self.assertEqual(0, manifests["net"]["compositionOrder"])
        self.assertEqual(0, manifests["python"]["compositionOrder"])
        self.assertFalse((SOURCE / "unity-tmpl").exists())

    def test_generator_is_deterministic_for_every_profile(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT / ".tmp") as temporary:
            root = Path(temporary)
            for profile in PROFILES:
                with self.subTest(profile=profile):
                    first, second = root / profile / "first", root / profile / "second"
                    for destination in (first, second):
                        result = self.generate(destination, profile)
                        self.assertEqual(0, result.returncode, result.stderr)
                        self.assertFalse(unresolved_token_paths(destination))
                        self.assert_generated_common_layout(destination, profile)
                    self.assertEqual(tree_snapshot(first), tree_snapshot(second))
                    self.assertFalse(
                        any(
                            re.search(rb"\{\{[A-Z0-9_]+\}\}", content)
                            for content in tree_files(first).values()
                        )
                    )

    def test_generator_supports_individual_api_and_worker_names(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT / ".tmp") as temporary:
            destination = Path(temporary) / "project"
            command = [
                sys.executable,
                str(GENERATOR),
                "--profile",
                "net-apiapp",
                "--with-profile",
                "net-workerapp",
                "--name",
                "TemplateProject",
                "--apiapp-name",
                "Gateway",
                "--workerapp-name",
                "Jobs",
                "--destination",
                str(destination),
            ]
            result = self.run_generator(command)
            self.assertEqual(0, result.returncode, result.stdout + result.stderr)
            self.assertTrue((destination / "src/Gateway/Gateway.csproj").is_file())
            self.assertTrue((destination / "src/Jobs/Jobs.csproj").is_file())
            solution = (destination / "TemplateProject.slnx").read_text(encoding="utf-8")
            self.assertIn("src/Gateway/Gateway.csproj", solution)
            self.assertIn("src/Jobs/Jobs.csproj", solution)
            self.assertFalse(unresolved_token_paths(destination))

    def test_generator_composes_custom_api_worker_web_and_library_names(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT / ".tmp") as temporary:
            destination = Path(temporary) / "project"
            command = [
                sys.executable,
                str(GENERATOR),
                "--profile",
                "net-apiapp",
                "--with-profile",
                "net-workerapp",
                "--with-profile",
                "net-webapp",
                "--with-profile",
                "net-library",
                "--name",
                "GameSM",
                "--apiapp-name",
                "GameSM.Server",
                "--workerapp-name",
                "GameSM.Agent",
                "--destination",
                str(destination),
            ]
            result = self.run_generator(command)
            self.assertEqual(0, result.returncode, result.stdout + result.stderr)

            project_names = ("GameSM.Server", "GameSM.Agent", "GameSM.WebApp", "GameSM.Core")
            for project_name in project_names:
                project = destination / "src" / project_name / f"{project_name}.csproj"
                self.assertTrue(project.is_file(), project)
            for project_name in (
                "GameSM.Server",
                "GameSM.Agent",
                "GameSM.WebApp",
                "GameSM.Core",
            ):
                tests = destination / "tests" / project_name
                self.assertTrue(tests.is_dir(), tests)
            solution = (destination / "GameSM.slnx").read_text(encoding="utf-8")
            for project_name in project_names:
                self.assertIn(f"src/{project_name}/{project_name}.csproj", solution)
                self.assertIn(f"tests/{project_name}/", solution)
            for project_name in ("GameSM.Server", "GameSM.Agent"):
                project = destination / "src" / project_name / f"{project_name}.csproj"
                self.assertIn("GameSM.Core.csproj", project.read_text(encoding="utf-8"))
            compose = yaml.safe_load(
                (destination / "tools/docker/compose.yaml").read_text(encoding="utf-8")
            )
            self.assertEqual({"api", "web", "worker"}, set(compose["services"]))
            self.assertIn("Dockerfile.api", str(compose["services"]["api"]))
            self.assertIn("Dockerfile.web", str(compose["services"]["web"]))
            self.assertIn("Dockerfile.worker", str(compose["services"]["worker"]))
            self.assertFalse(unresolved_token_paths(destination))

    def test_generator_combines_dotnet_profiles(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT / ".tmp") as temporary:
            destination = Path(temporary) / "project"
            selected = ("net-webapp", "net-workerapp", "net-library")
            result = self.generate(destination, "net-apiapp", *selected)
            self.assertEqual(0, result.returncode, result.stderr)
            self.assertFalse(unresolved_token_paths(destination))
            agents = (destination / "AGENTS.md").read_text(encoding="utf-8")
            for profile in ("net", "net-apiapp", *selected):
                self.assertEqual(1, agents.count(f"# Profile overlay: {profile}\n"))

            solution = (destination / "TemplateProject.slnx").read_text(encoding="utf-8")
            for component in ("Api", "WebApp", "WorkerApp", "Core"):
                self.assertIn(f"src/TemplateProject.{component}/", solution)
                self.assertIn(f"tests/TemplateProject.{component}/", solution)
            package_versions = (destination / "Directory.Packages.props").read_text(
                encoding="utf-8"
            )
            self.assertIn(
                'Include="Microsoft.AspNetCore.Mvc.Testing" Version="10.0.0"',
                package_versions,
            )
            self.assertIn(
                'Include="Microsoft.Extensions.Hosting" Version="10.0.0"',
                package_versions,
            )
            for application in ("Api", "WebApp", "WorkerApp"):
                project = (
                    destination
                    / "src"
                    / f"TemplateProject.{application}"
                    / f"TemplateProject.{application}.csproj"
                )
                self.assertIn("TemplateProject.Core.csproj", project.read_text(encoding="utf-8"))
            compose = (destination / "tools/docker/compose.yaml").read_text(encoding="utf-8")
            self.assertLess(compose.index("  api:"), compose.index("  web:"))
            self.assertLess(compose.index("  web:"), compose.index("  worker:"))
            self.assertIn("Dockerfile.api", compose)
            self.assertIn("Dockerfile.web", compose)
            self.assertIn("Dockerfile.worker", compose)
            compose_document = yaml.safe_load(compose)
            self.assertEqual({"api", "web", "worker"}, set(compose_document["services"]))
            self.assertIn("ports", compose_document["services"]["api"])
            self.assertIn("ports", compose_document["services"]["web"])
            self.assertNotIn("ports", compose_document["services"]["worker"])
            self.assertIn("healthcheck", compose_document["services"]["worker"])

    def test_generator_composes_every_pair_and_full_component_sets(self) -> None:
        net_components = (
            "net-library",
            "net-cliapp",
            "net-apiapp",
            "net-webapp",
            "net-workerapp",
            "net-desktopapp",
            "net-unity",
        )
        python_components = (
            "python-library",
            "python-cliapp",
            "python-apiapp",
            "python-webapp",
            "python-workerapp",
        )
        combinations = list(itertools.combinations(net_components, 2))
        combinations.extend(itertools.combinations(python_components, 2))
        combinations.extend(
            (
                ("net-apiapp", "net-webapp", "net-workerapp"),
                (
                    "net-library",
                    "net-cliapp",
                    "net-apiapp",
                    "net-webapp",
                    "net-workerapp",
                    "net-desktopapp",
                    "net-unity",
                ),
                ("python-library", "python-apiapp", "python-webapp", "python-workerapp"),
                python_components,
                ("net", *net_components),
                ("python", *python_components),
            )
        )

        with tempfile.TemporaryDirectory(dir=ROOT / ".tmp") as temporary:
            root = Path(temporary)
            for index, selected in enumerate(combinations):
                destination = root / str(index)
                result = self.generate(destination, *selected)
                self.assertEqual(0, result.returncode, (selected, result.stdout, result.stderr))
                self.assertFalse(unresolved_token_paths(destination), selected)
                agents = (destination / "AGENTS.md").read_text(encoding="utf-8")
                for profile in selected:
                    self.assertEqual(1, agents.count(f"# Profile overlay: {profile}\n"), selected)
                parent = "net" if selected[0].startswith("net") else "python"
                self.assertEqual(1, agents.count(f"# Profile overlay: {parent}\n"), selected)

                if "python-library" in selected and any(
                    profile.startswith("python-") and profile != "python-library"
                    for profile in selected
                ):
                    app_files = tree_files(destination / "src")
                    self.assertTrue(
                        any(
                            b"from templateproject_library import project_name" in content
                            for content in app_files.values()
                        ),
                        selected,
                    )

                runtime_compose = destination / "tools/docker/compose.yaml"
                if runtime_compose.is_file():
                    compose = yaml.safe_load(runtime_compose.read_text(encoding="utf-8"))
                    self.assertEqual("templateproject", compose["name"])
                    expected_services = {
                        "api"
                        if profile.endswith("apiapp")
                        else "web"
                        if profile.endswith("webapp")
                        else "worker"
                        if profile.endswith("workerapp")
                        else None
                        for profile in selected
                    }
                    expected_services.discard(None)
                    self.assertEqual(expected_services, set(compose["services"]), selected)

    def test_generator_combines_unity_with_dotnet_components(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT / ".tmp") as temporary:
            destination = Path(temporary) / "project"
            command = [
                sys.executable,
                str(GENERATOR),
                "--profile",
                "net-unity",
                "--with-profile",
                "net-apiapp",
                "--with-profile",
                "net-cliapp",
                "--with-profile",
                "net-library",
                "--name",
                "TemplateProject",
                "--destination",
                str(destination),
            ]
            result = self.run_generator(command)
            self.assertEqual(0, result.returncode, result.stdout + result.stderr)
            self.assertTrue((destination / "TemplateProject.slnx").is_file())
            self.assertTrue(
                (destination / "src/TemplateProject/ProjectSettings/ProjectVersion.txt").is_file()
            )
            self.assertTrue(
                (
                    destination
                    / "src/TemplateProject/Assets/TemplateProject/Runtime/TemplateProject.Runtime.asmdef"
                ).is_file()
            )
            self.assertTrue((destination / "tools/scripts/verify.py").is_file())
            self.assertTrue((destination / "tools/scripts/native_tasks.py").is_file())
            self.assertTrue(
                (destination / "src/TemplateProject.Api/TemplateProject.Api.csproj").is_file()
            )
            self.assertTrue(
                (destination / "src/TemplateProject.CliApp/TemplateProject.CliApp.csproj").is_file()
            )
            self.assertTrue(
                (destination / "src/TemplateProject.Core/TemplateProject.Core.csproj").is_file()
            )
            workspace = json.loads(
                (destination / "TemplateProject.code-workspace").read_text(encoding="utf-8")
            )
            self.assertIn("Unity.unity-debug", workspace["extensions"]["recommendations"])
            self.assertIn("ms-dotnettools.csdevkit", workspace["extensions"]["recommendations"])
            for compose_name, expected_services in (
                ("verify.yaml", {"verify", "verify-unity"}),
                ("tests.yaml", {"tests"}),
                ("build.yaml", {"build"}),
            ):
                compose = yaml.safe_load(
                    (destination / "tools/docker" / compose_name).read_text(encoding="utf-8")
                )
                self.assertEqual("templateproject", compose["name"])
                self.assertEqual(expected_services, set(compose["services"]))
            runtime = yaml.safe_load(
                (destination / "tools/docker/compose.yaml").read_text(encoding="utf-8")
            )
            self.assertEqual({"api"}, set(runtime["services"]))
            for component in ("Api", "CliApp"):
                project = (
                    destination
                    / "src"
                    / f"TemplateProject.{component}"
                    / f"TemplateProject.{component}.csproj"
                )
                self.assertIn("TemplateProject.Core.csproj", project.read_text(encoding="utf-8"))
            unity_asmdef = (
                destination
                / "src/TemplateProject/Assets/TemplateProject/Runtime/TemplateProject.Runtime.asmdef"
            )
            self.assertNotIn("Core", unity_asmdef.read_text(encoding="utf-8"))
            self.assertFalse(unresolved_token_paths(destination))

    def test_composed_profiles_still_reject_unlisted_overlay_collisions(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT / ".tmp") as temporary:
            root = Path(temporary)
            catalog = root / "catalog"
            shutil.copytree(SOURCE, catalog / "src")
            shutil.copytree(ROOT / "tools/generators", catalog / "tools/generators")
            scripts = catalog / "tools/scripts"
            scripts.mkdir()
            shutil.copy2(ROOT / "tools/scripts/template_receipt.py", scripts)
            shutil.copy2(ROOT / "tools/scripts/template_paths.py", scripts)
            shutil.copy2(ROOT / "tools/scripts/verify_template.py", scripts)
            shutil.copy2(ROOT / "VERSION", catalog / "VERSION")
            for profile in ("net-cliapp", "net-apiapp"):
                collision = catalog / "src" / f"{profile}-tmpl/overlay/unlisted-collision.txt"
                collision.write_text("collision\n", encoding="utf-8")
            destination = root / "collision"
            result = self.run_generator(
                [
                    sys.executable,
                    str(catalog / GENERATOR.relative_to(ROOT)),
                    "--profile",
                    "net-cliapp",
                    "--with-profile",
                    "net-apiapp",
                    "--name",
                    "TemplateProject",
                    "--destination",
                    str(destination),
                ]
            )
            self.assertNotEqual(0, result.returncode)
            self.assertIn("Combined profile overlays conflict", result.stdout + result.stderr)
            self.assertFalse(destination.exists())

    def test_python_runtime_ports_settings_and_version_override(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT / ".tmp") as temporary:
            dest = Path(temporary) / "project"
            generated = self.run_generator(
                [
                    sys.executable,
                    str(GENERATOR),
                    "--name",
                    "Demo",
                    "--destination",
                    str(dest),
                    "--profile",
                    "python-apiapp",
                    "--with-profile",
                    "python-webapp",
                    "--python-version",
                    "3.13.1",
                ]
            )
            self.assertEqual(0, generated.returncode, generated.stdout + generated.stderr)
            config = tomllib.loads((dest / "pyproject.toml").read_text(encoding="utf-8"))
            self.assertEqual("py313", config["tool"]["ruff"]["target-version"])
            compose = yaml.safe_load(
                (dest / "tools/docker/compose.yaml").read_text(encoding="utf-8")
            )
            for service, port in (("api", "${API_PORT:-8081}"), ("web", "${SERVER_PORT:-8080}")):
                self.assertEqual([f"127.0.0.1:{port}:8080"], compose["services"][service]["ports"])
                self.assertEqual(
                    {
                        f"DJANGO_{key}": "${DJANGO_" + key + ":-}"
                        for key in ("DEBUG", "ALLOWED_HOSTS", "SECRET_KEY")
                    },
                    {
                        key: value
                        for key, value in compose["services"][service]["environment"].items()
                        if key.startswith("DJANGO_")
                    },
                )
                dockerfile = (dest / f"tools/docker/Dockerfile.{service}").read_text(
                    encoding="utf-8"
                )
                self.assertIn("FROM python:3.13.1-slim", dockerfile)
                project = dest / f"src/{service}app"
                config = tomllib.loads((project / "pyproject.toml").read_text(encoding="utf-8"))
                self.assertEqual(">=3.13.1", config["project"]["requires-python"])
                settings = project / f"src/demo_{service}/settings.py"
                with patch.dict(os.environ, clear=True):
                    defaults = runpy.run_path(str(settings))
                    self.assertFalse(defaults["DEBUG"])
                    self.assertEqual(["localhost", "127.0.0.1", "[::1]"], defaults["ALLOWED_HOSTS"])
                    self.assertNotEqual(
                        defaults["SECRET_KEY"], runpy.run_path(str(settings))["SECRET_KEY"]
                    )
                with patch.dict(
                    os.environ,
                    {
                        "DJANGO_DEBUG": "1",
                        "DJANGO_ALLOWED_HOSTS": "example.test, 127.0.0.1",
                        "DJANGO_SECRET_KEY": "test-only",
                    },
                    clear=True,
                ):
                    override = runpy.run_path(str(settings))
                    self.assertTrue(override["DEBUG"])
                    self.assertEqual(["example.test", "127.0.0.1"], override["ALLOWED_HOSTS"])
                    self.assertEqual("test-only", override["SECRET_KEY"])

    def test_project_policy_can_exempt_english_root_documents(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT / ".tmp") as temporary:
            destination = Path(temporary) / "base-project"
            generated = self.run_generator(
                [
                    sys.executable,
                    str(GENERATOR),
                    "--profile",
                    "base",
                    "--name",
                    "TemplateProject",
                    "--destination",
                    str(destination),
                ]
            )
            self.assertEqual(0, generated.returncode, generated.stdout + generated.stderr)
            for name in ("README_EN.md", "AGENTS_EN.md", "CODESTYLE_EN.md"):
                (destination / name).unlink()
            verifier = destination / "tools/scripts/verify_template.py"
            result = subprocess.run(
                [sys.executable, str(verifier)],
                cwd=destination,
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(0, result.returncode, result.stdout + result.stderr)
            (destination / "README.md").unlink()
            result = subprocess.run(
                [sys.executable, str(verifier)],
                cwd=destination,
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertNotEqual(0, result.returncode)

    def test_local_contract_checks_composed_required_paths_and_optional_types(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT / ".tmp") as temporary:
            destination = Path(temporary) / "самостоятельный проект"
            result = self.generate(destination, "python-apiapp", "python-workerapp")
            self.assertEqual(0, result.returncode, result.stderr)
            receipt = json.loads((destination / "templates.json").read_text(encoding="utf-8"))
            required_paths = {
                item["path"]
                for item in receipt["contract"]["pathRequirements"]
                if item["status"] == "required"
            }
            self.assertIn("src/apiapp/pyproject.toml", required_paths)
            self.assertIn("src/workerapp/pyproject.toml", required_paths)
            command = [sys.executable, "tools/scripts/verify.py"]

            def verify():
                return subprocess.run(
                    command, cwd=destination, text=True, capture_output=True, check=False
                )

            self.assertEqual(0, verify().returncode)
            with (destination / "src/apiapp/pyproject.toml").open("a", encoding="utf-8") as stream:
                stream.write("\n# local customization\n")
            (destination / "src/apiapp/support.py").write_text(
                "# extra project file\n", encoding="utf-8"
            )
            self.assertEqual(0, verify().returncode)
            (destination / "README_EN.md").unlink()
            self.assertEqual(0, verify().returncode)
            (destination / "README_EN.md").mkdir()
            result = verify()
            self.assertNotEqual(0, result.returncode)
            self.assertIn("README_EN.md", result.stdout + result.stderr)
            (destination / "README_EN.md").rmdir()
            (destination / "src/workerapp/pyproject.toml").unlink()
            result = verify()
            self.assertNotEqual(0, result.returncode)
            self.assertIn("src/workerapp/pyproject.toml", result.stdout + result.stderr)

    @unittest.skipUnless(
        os.environ.get("TEMPLATE_BIND_MOUNT_ROOT"),
        "requires the Compose-provided host bind mount",
    )
    def test_generator_handles_bind_mounted_destinations(self) -> None:
        bind_mount_root = Path(os.environ["TEMPLATE_BIND_MOUNT_ROOT"])
        self.assertTrue(bind_mount_root.is_dir())
        profiles = ("net-cliapp", "net-workerapp", "net-webapp", "net-desktopapp")
        bind_run_root = bind_mount_root / f"template-bind-mount-{uuid.uuid4().hex}"
        bind_run_root.mkdir()
        with tempfile.TemporaryDirectory(dir=ROOT / ".tmp") as temporary:
            reference_root = Path(temporary)
            for profile in profiles:
                with self.subTest(profile=profile):
                    reference = reference_root / profile
                    destination = bind_run_root / profile
                    for project in (reference, destination):
                        result = self.generate(project, profile)
                        self.assertEqual(0, result.returncode, result.stderr)
                        self.assertFalse(unresolved_token_paths(project))
                        self.assert_generated_common_layout(project, profile)
                    self.assertEqual(
                        tree_snapshot(reference),
                        tree_snapshot(destination, ignore_dotnet_outputs=True),
                    )

    def test_shared_verifier_scans_docs_and_tokens_but_prunes_runtime_artifacts(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT / ".tmp") as temporary:
            root = Path(temporary)
            destination = root / "project"
            result = self.run_generator(
                [
                    sys.executable,
                    str(GENERATOR),
                    "--profile",
                    "base",
                    "--name",
                    "VerifierProject",
                    "--destination",
                    str(destination),
                ]
            )
            self.assertEqual(0, result.returncode, result.stderr)
            command = [sys.executable, "tools/scripts/verify_template.py"]
            for artifact in (
                "tools/vagrant/local_vm/.vagrant/private.txt",
                "tools/vagrant/local_vm/.vagrant/machines/default/hyperv/ubuntu-noble-24.04-hyperv.vhd",
                "src/images/disk.vhd",
                "src/images/disk.VHDX",
                "src/images/install.iso",
                "src/images/disk.qcow2",
                "src/images/disk.vmdk",
                "src/images/disk.vdi",
                "src/images/disk.img",
                "src/images/disk.raw",
                "src/images/archive.ova",
                "src/images/process.vmem",
                "src/images/bundle.zip",
                "src/images/library.dll",
                "reports/Project/artifacts/payload.txt",
                ".state/payload.txt",
                ".cache/payload.txt",
                "node_modules/package/payload.txt",
                ".venv/lib/payload.txt",
                ".tmp/payload.txt",
                "builds/Project/bin/payload.txt",
                "builds/Project/obj/payload.txt",
                "docs/local/.ENV.state",
                "docs/local/activation.ULF",
                "docs/local/token.PEM",
            ):
                artifact_path = destination / artifact
                artifact_path.parent.mkdir(parents=True, exist_ok=True)
                artifact_path.write_text("{{PRJ_NAME}}\n", encoding="utf-8")
            clean_result = subprocess.run(
                command, cwd=destination, text=True, capture_output=True, check=False
            )
            self.assertEqual(0, clean_result.returncode, clean_result.stdout + clean_result.stderr)

            readme = destination / "README.md"
            original_readme = readme.read_text(encoding="utf-8")
            readme.write_text(
                original_readme
                + "\nJinja example: {{ user_name }} and {{ UNRELATED_UPPERCASE }}\n",
                encoding="utf-8",
            )
            jinja_result = subprocess.run(
                command, cwd=destination, text=True, capture_output=True, check=False
            )
            self.assertEqual(0, jinja_result.returncode, jinja_result.stdout + jinja_result.stderr)
            readme.write_text(original_readme + "\n{{UNKNOWN_TEMPLATE_TOKEN}}\n", encoding="utf-8")
            token_result = subprocess.run(
                command, cwd=destination, text=True, capture_output=True, check=False
            )
            self.assertNotEqual(0, token_result.returncode)
            readme.write_text(original_readme, encoding="utf-8")
            docs = destination / "docs"
            docs.mkdir(exist_ok=True)
            (docs / "guide.md").write_text("{{APIAPP_NAME}}\n", encoding="utf-8")
            docs_result = subprocess.run(
                command, cwd=destination, text=True, capture_output=True, check=False
            )
            self.assertNotEqual(0, docs_result.returncode)
            (docs / "guide.md").unlink()

            custom_template = destination / "src" / "custom-tmpl"
            custom_template.mkdir()
            custom_token = custom_template / "fixture.txt"
            custom_token.write_text("{{PRJ_NAME}}\n", encoding="utf-8")
            custom_result = subprocess.run(
                command, cwd=destination, text=True, capture_output=True, check=False
            )
            self.assertNotEqual(0, custom_result.returncode)
            self.assertIn("Unresolved template tokens", custom_result.stderr)
            custom_token.unlink()

    def test_tree_snapshot_detects_post_generation_drift(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT / ".tmp") as temporary:
            destination = Path(temporary) / "base"
            result = self.run_generator(
                [
                    sys.executable,
                    str(GENERATOR),
                    "--profile",
                    "base",
                    "--name",
                    "TemplateProject",
                    "--destination",
                    str(destination),
                ]
            )
            self.assertEqual(0, result.returncode, result.stderr)
            before = tree_snapshot(destination)
            (destination / "external-change.txt").write_text("external", encoding="utf-8")
            self.assertEqual(
                {"external-change.txt"},
                snapshot_drift(before, tree_snapshot(destination)),
            )

    def test_generated_profile_layouts(self) -> None:
        expected_paths = {
            "base": ("src/.gitkeep", "tests/.gitkeep"),
            "roadmap": (
                "docs/profile.md",
                "tests/test_roadmap.py",
                "tools/scripts/check-roadmap.py",
            ),
            "net": ("TemplateProject.slnx",),
            "net-library": (
                "TemplateProject.slnx",
                "src/TemplateProject.Core/TemplateMarker.cs",
                "tests/TemplateProject.Core/TemplateIntegrityTests.cs",
            ),
            "net-cliapp": (
                "src/TemplateProject.CliApp/Program.cs",
                "tests/TemplateProject.CliApp/ProgramTests.cs",
            ),
            "net-apiapp": (
                "src/TemplateProject.Api/Program.cs",
                "tests/TemplateProject.Api/HealthEndpointTests.cs",
                "tools/docker/compose.yaml",
            ),
            "net-workerapp": (
                "src/TemplateProject.WorkerApp/Program.cs",
                "src/TemplateProject.WorkerApp/Worker.cs",
                "tests/TemplateProject.WorkerApp/WorkerTests.cs",
                "tools/docker/compose.yaml",
            ),
            "net-webapp": (
                "src/TemplateProject.WebApp/Pages/Index.cshtml",
                "tests/TemplateProject.WebApp/HealthEndpointTests.cs",
                "tools/docker/compose.yaml",
            ),
            "net-desktopapp": (
                "src/TemplateProject.DesktopApp/App.axaml",
                "src/TemplateProject.DesktopApp/MainWindow.axaml",
                "tests/TemplateProject.DesktopApp/ApplicationIdentityTests.cs",
            ),
            "mkdocs-site": (
                "mkdocs.yml",
                "requirements.txt",
                "src/site/index.md",
                "src/site/index_EN.md",
                "tests/test_site.py",
                "tools/docker/compose.yaml",
            ),
            "net-unity": (
                "src/TemplateProject/Assets/TemplateProject/Editor/TemplateBuild.cs",
                "src/TemplateProject/Assets/TemplateProject/Scenes/Bootstrap.unity",
                "tests/TemplateProject/unity-runner.json",
            ),
            "python": ("pyproject.toml", "docs/profiles/python.md"),
            "python-library": (
                "src/library/pyproject.toml",
                "src/library/src/templateproject_library/__init__.py",
                "tests/library/test_library.py",
            ),
            "python-cliapp": (
                "src/cliapp/pyproject.toml",
                "src/cliapp/src/templateproject_cli/cli.py",
                "tests/cliapp/test_cliapp.py",
            ),
            "python-apiapp": (
                "src/apiapp/pyproject.toml",
                "src/apiapp/src/templateproject_api/urls.py",
                "tests/apiapp/test_apiapp.py",
                "tools/docker/compose.yaml",
            ),
            "python-webapp": (
                "src/webapp/pyproject.toml",
                "src/webapp/src/templateproject_web/urls.py",
                "tests/webapp/test_webapp.py",
                "tools/docker/compose.yaml",
            ),
            "python-workerapp": (
                "src/workerapp/pyproject.toml",
                "src/workerapp/src/templateproject_worker/__main__.py",
                "tests/workerapp/test_workerapp.py",
                "tools/docker/compose.yaml",
            ),
            "iac-base": (
                "src/modules/.gitkeep",
                "src/environments/.gitkeep",
                "tests/.gitkeep",
            ),
            "ansible": (
                "docs/local-vm-contract.md",
                "docs/local-vm-contract_EN.md",
                ".ansible-lint",
                "src/playbooks/.gitkeep",
                "src/roles/.gitkeep",
                "src/inventories/.gitkeep",
                "tests/.gitkeep",
            ),
            "salt": (
                ".salt-lint",
                "src/states/.gitkeep",
                "src/pillar/.gitkeep",
                "tests/.gitkeep",
            ),
        }
        with tempfile.TemporaryDirectory(dir=ROOT / ".tmp") as temporary:
            temporary_root = Path(temporary)
            for profile, paths in expected_paths.items():
                destination = temporary_root / profile
                result = self.run_generator(
                    [
                        sys.executable,
                        str(GENERATOR),
                        "--profile",
                        profile,
                        "--name",
                        "TemplateProject",
                        "--destination",
                        str(destination),
                    ]
                )
                self.assertEqual(0, result.returncode, result.stderr)
                for path in paths:
                    self.assertTrue((destination / path).exists(), path)
                if profile not in BUILD_COMPONENTS:
                    self.assertFalse((destination / "build").exists(), profile)

    def test_generator_rejects_nonempty_destination_and_retired_profiles(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT / ".tmp") as temporary:
            root = Path(temporary)
            destination = root / "not-empty"
            destination.mkdir()
            marker = destination / "existing.txt"
            marker.write_text("keep", encoding="utf-8")
            file_destination = root / "destination-file"
            file_destination.write_text("keep-file", encoding="utf-8")
            for occupied in (destination, file_destination):
                self.assertNotEqual(0, self.generate(occupied, "base").returncode)
            self.assertEqual("keep", marker.read_text(encoding="utf-8"))
            self.assertEqual("keep-file", file_destination.read_text(encoding="utf-8"))
            for retired_profile in ("iac", "net-consoleapp", "unity"):
                result = self.generate(root / retired_profile, retired_profile)
                self.assertNotEqual(0, result.returncode, retired_profile)
                self.assertIn("Unsupported profile", result.stderr)
            for primary, extra, error_text in (
                ("net-apiapp", "python-cliapp", "incompatible"),
                ("python-apiapp", "net-unity", "incompatible"),
                ("ansible", "salt", "incompatible"),
                ("net-library", "net-library", "more than once"),
                ("base", "net-apiapp", "base profile"),
            ):
                with self.subTest(primary=primary, extra=extra):
                    candidate = root / f"invalid-{primary}-{extra}"
                    result = self.generate(candidate, primary, extra)
                    self.assertNotEqual(0, result.returncode)
                    self.assertIn(error_text, result.stdout + result.stderr)
                    self.assertFalse(candidate.exists())

    def test_compose_scripts_and_linter_templates(self) -> None:
        for profile in PROFILES:
            template = SOURCE / f"{profile}-tmpl"
            for pattern in ("*.ps1", "*.sh"):
                self.assertFalse(any(template.rglob(pattern)), profile)
        for yaml_file, script in (
            ("verify.yaml", "verify.py"),
            ("tests.yaml", "tests.py"),
        ):
            content = (SOURCE / "base-tmpl" / "tools" / "docker" / yaml_file).read_text(
                encoding="utf-8"
            )
            self.assertIn(f"tools/scripts/{script}", content)
        for path in BUILD_PATHS:
            self.assertFalse((SOURCE / "base-tmpl" / path).exists())

        catalog_tests = (ROOT / "tools" / "scripts" / "tests.py").read_text(encoding="utf-8")
        for command in (
            "unittest",
            "yamllint",
            "ruff",
        ):
            self.assertIn(command, catalog_tests)
        self.assertIn(
            "tools.build_catalog",
            (ROOT / "tools" / "scripts" / "build.py").read_text(encoding="utf-8"),
        )
        self.assertIn(
            "--disable-disk-cache",
            (ROOT / "tools" / "scripts" / "build.py").read_text(encoding="utf-8"),
        )

        for verify in SOURCE.glob("*-tmpl/overlay/tools/scripts/verify.py"):
            content = verify.read_text(encoding="utf-8")
            self.assertNotIn("tools/scripts/build.py", content)
            self.assertNotIn("tools/scripts/tests.py", content)
        cli_scripts = SOURCE / "net-cliapp-tmpl/overlay/tools/scripts/profile-tests"
        self.assertFalse(list(cli_scripts.glob("*.py")))
        cli_runner = (SOURCE / "net-tmpl/overlay/tools/coverage/run.py").read_text(encoding="utf-8")
        self.assertIn("cli_smoke.py", cli_runner)
        self.assertIn('"--expected"', cli_runner)
        self.assertNotIn("dotnet run", cli_runner)
        root_verify = (ROOT / "tools" / "docker" / "verify.yaml").read_text(encoding="utf-8")
        self.assertNotIn("TEMPLATE_BIND_MOUNT_ROOT", root_verify)
        root_tests = (ROOT / "tools" / "docker" / "tests.yaml").read_text(encoding="utf-8")
        self.assertIn("TEMPLATE_BIND_MOUNT_ROOT", root_tests)
        self.assertIn("../../.tmp/template-bind-mount", root_tests)
        root_build = (ROOT / "tools" / "docker" / "build.yaml").read_text(encoding="utf-8")
        self.assertIn("../../builds:/workspace/builds", root_build)
        base_preflight = (
            SOURCE / "base-tmpl" / "tools" / "scripts" / "verify_template.py"
        ).read_text(encoding="utf-8")
        self.assertIn("--cached", base_preflight)
        from tools.scripts.template_receipt import TOKEN_BYTES

        self.assertRegex(b"{{PRJ_NAME}}", TOKEN_BYTES)
        self.assertRegex(b"{{DOTNET_RUNTIME_VERSION}}", TOKEN_BYTES)
        self.assertIn("local_path", base_preflight)
        self.assertNotIn("tools/docker/compose.yaml", base_preflight)
        self.assertFalse((SOURCE / "base-tmpl" / "tools" / "docker" / "compose.yaml").exists())
        for profile, linter in (("ansible", "ansible-lint"), ("salt", "salt-lint")):
            tests = (
                SOURCE / f"{profile}-tmpl" / "overlay" / "tools" / "scripts" / "tests.py"
            ).read_text(encoding="utf-8")
            self.assertIn(linter, tests)
            self.assertIn("unittest", tests)
            compose = (
                SOURCE / f"{profile}-tmpl" / "overlay" / "tools" / "docker" / "tests.yaml"
            ).read_text(encoding="utf-8")
            self.assertIn("tools/scripts/tests.py", compose)
            self.assertIn(":ro", compose)

        unity_build = (
            SOURCE / "net-unity-tmpl" / "overlay" / "tools" / "scripts" / "native_tasks.py"
        ).read_text(encoding="utf-8")
        self.assertIn("UNITY_BUILD_TARGET", unity_build)
        self.assertIn("--execute-method", unity_build)
        unity_credentials = (
            SOURCE / "net-unity-tmpl" / "overlay/tools/scripts/unity_credentials.py"
        ).read_text(encoding="utf-8")
        self.assertIn("UNITY_SERVICE_ACCOUNT_ID", unity_credentials)
        self.assertIn("UNITY_SERVICE_ACCOUNT_SECRET", unity_credentials)
        desktop_manifest = json.loads(
            (SOURCE / "net-desktopapp-tmpl" / ".template" / "profile.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(
            {
                "Avalonia": "12.1.1",
                "Avalonia.Desktop": "12.1.1",
                "Avalonia.Headless": "12.1.1",
                "Avalonia.Themes.Fluent": "12.1.1",
            },
            desktop_manifest["packageVersions"],
        )
        worker_dockerfile = (
            SOURCE / "net-workerapp-tmpl" / "overlay" / "tools" / "docker" / "Dockerfile.worker"
        ).read_text(encoding="utf-8")
        self.assertIn(
            "mcr.microsoft.com/dotnet/runtime:{{DOTNET_RUNTIME_VERSION}}", worker_dockerfile
        )
        self.assertIn("{{WORKERAPP_NAME}}.dll", worker_dockerfile)
        worker_compose = (
            SOURCE / "net-workerapp-tmpl" / "fragments" / "compose-service.yaml"
        ).read_text(encoding="utf-8")
        self.assertIn("kill -0 1", worker_compose)
        self.assertNotIn("ports:", worker_compose)
        web_dockerfile = (
            SOURCE / "net-webapp-tmpl" / "overlay" / "tools" / "docker" / "Dockerfile.web"
        ).read_text(encoding="utf-8")
        self.assertIn("mcr.microsoft.com/dotnet/aspnet:{{DOTNET_RUNTIME_VERSION}}", web_dockerfile)
        self.assertIn("ASPNETCORE_URLS=http://+:8080", web_dockerfile)
        web_compose = (SOURCE / "net-webapp-tmpl" / "fragments" / "compose-service.yaml").read_text(
            encoding="utf-8"
        )
        self.assertIn("{{COMPOSE_PORTS}}", web_compose)
        self.assertIn("/health", web_compose)
        api_dockerfile = (
            SOURCE / "net-apiapp-tmpl" / "overlay" / "tools" / "docker" / "Dockerfile.api"
        ).read_text(encoding="utf-8")
        self.assertIn("mcr.microsoft.com/dotnet/aspnet:{{DOTNET_RUNTIME_VERSION}}", api_dockerfile)
        api_compose = (SOURCE / "net-apiapp-tmpl" / "fragments" / "compose-service.yaml").read_text(
            encoding="utf-8"
        )
        self.assertIn("{{COMPOSE_PORTS}}", api_compose)
        self.assertIn("/health", api_compose)
        mkdocs_manifest = json.loads(
            (SOURCE / "mkdocs-site-tmpl" / ".template" / "profile.json").read_text(encoding="utf-8")
        )
        self.assertIn(
            "tools/docker/compose.yaml",
            {requirement["path"] for requirement in mkdocs_manifest["pathRequirements"]},
        )
        self.assertTrue(
            (SOURCE / "mkdocs-site-tmpl" / "overlay" / "tools/docker/Dockerfile.runtime").is_file()
        )
        mkdocs_tests = (
            SOURCE / "mkdocs-site-tmpl" / "overlay" / "tools/scripts/tests.py"
        ).read_text(encoding="utf-8")
        self.assertIn("unittest", mkdocs_tests)
        for pattern in ("*.ps1", "*.sh"):
            self.assertFalse(any((ROOT / "tools").rglob(pattern)))

    def test_git_diff_has_no_whitespace_errors(self) -> None:
        if not shutil.which("git"):
            self.skipTest("git is unavailable")
        probe = subprocess.run(
            ["git", "-C", str(ROOT), "rev-parse", "--is-inside-work-tree"],
            text=True,
            capture_output=True,
            check=False,
        )
        if probe.returncode != 0 or probe.stdout.strip() != "true":
            self.skipTest("catalog is not in a Git worktree")
        for command in (
            ["git", "-C", str(ROOT), "diff", "--check"],
            ["git", "-C", str(ROOT), "diff", "--cached", "--check"],
        ):
            with self.subTest(command=command):
                result = subprocess.run(
                    command,
                    text=True,
                    capture_output=True,
                    check=False,
                )
                self.assertEqual(0, result.returncode, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
