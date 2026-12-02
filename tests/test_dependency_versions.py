"""Check external dependency references in the catalog and generated projects."""

import json
import re
import runpy
import shlex
import tempfile
import tomllib
import unittest
from pathlib import Path
from xml.etree import ElementTree

import yaml

from tools.generators.generate_repository import main as generate

ROOT = Path(__file__).resolve().parents[1]
DOCKER_TAG = r"(?:latest|[0-9][A-Za-z0-9_.-]*)"
PYTHON_CONSTRAINTS = r"(?:===|==|~=|!=|>=|<=|>|<)\s*\d[\w.!*+-]*"
PYTHON_REQUIREMENT = (
    rf"[\w.-]+(?:\[[\w., -]+\])?\s*{PYTHON_CONSTRAINTS}"
    rf"(?:\s*,\s*{PYTHON_CONSTRAINTS})*"
)
PACKAGE_VERSION = r"\d[\w.+~:-]*"
NUGET_VERSION = r"\d+(?:\.\d+){0,3}(?:[-+][\w.-]+)?"
NUGET_REQUIREMENT = (
    rf"(?:{NUGET_VERSION}|\[{NUGET_VERSION}\]"
    rf"|[\[(]\s*{NUGET_VERSION}\s*,\s*(?:{NUGET_VERSION})?\s*[\])]"
    rf"|[\[(]\s*,\s*{NUGET_VERSION}\s*[\])])"
)
VERSION_TOKENS = re.compile(r"\{\{(?:DOTNET_(?:SDK|RUNTIME)|PYTHON)_VERSION\}\}")


def shell_commands(source):
    """Split the installation commands used in Dockerfiles and workflows."""
    for line in source.replace("\\\n", " ").splitlines():
        lexer = shlex.shlex(line, posix=True, punctuation_chars=";&|")
        lexer.whitespace_split = True
        command = []
        for word in lexer:
            if word in {"&&", "||", ";", "|"}:
                if command:
                    yield command
                command = []
            else:
                command.append(word)
        if command:
            yield command


class DependencyVersionsTest(unittest.TestCase):
    def assert_image(self, image):
        repository, delimiter, tag = image.rsplit("/", 1)[-1].rpartition(":")
        self.assertTrue(repository and delimiter and "@" not in image, image)
        self.assertRegex(tag, rf"^{DOCKER_TAG}$")

    def assert_shell_packages(self, source, *, apt_wrapper=False):
        tools = {
            "apt": "install",
            "apt-get": "install",
            "apk": "add",
            "pip": "install",
            "gem": "install",
        }
        if apt_wrapper:
            tools["$@"] = "install"
        for command in shell_commands(source):
            if command[0].upper() == "RUN":
                command = command[1:]
            if command[:1] == ["sudo"]:
                command = command[1:]
            if not command:
                continue
            if command[:3] == ["python", "-m", "pip"]:
                command = command[2:]
            tool = command[0].rsplit("/", 1)[-1]
            if command[1:2] == [tools.get(tool)]:
                arguments = command[2:]
                if tool in {"apt", "apt-get", "$@", "apk"}:
                    packages = [item for item in arguments if not item.startswith("-")]
                    constraint = r"(?:=|~|[<>]=?)" if tool == "apk" else "="
                    for package in packages:
                        self.assertRegex(package, rf"^[\w.+-]+{constraint}{PACKAGE_VERSION}$")
                elif tool == "pip" and "-r" not in arguments:
                    for package in arguments:
                        if not package.startswith("-"):
                            self.assertRegex(package, rf"^{PYTHON_REQUIREMENT}$")
                elif tool == "gem":
                    self.assertIn("--version", arguments)
                    version = arguments[arguments.index("--version") + 1]
                    if version != "$(cat /tmp/catalog-jekyll.version)":
                        self.assertRegex(version, rf"^{PACKAGE_VERSION}$")
            elif command[:3] == ["dotnet", "tool", "install"]:
                self.assertIn("--version", command)
                version = command[command.index("--version") + 1]
                self.assertRegex(version, rf"^{NUGET_REQUIREMENT}$")
            elif command[:3] == ["choco", "install", "make"]:
                self.assertIn("--version=4.4.1", command)

    def assert_dockerfile(self, source, *, is_template=False):
        aliases = {"scratch"}
        if is_template:
            source = VERSION_TOKENS.sub("1.2.3", source)
        for frontend in re.findall(r"(?im)^\s*#\s*syntax\s*=\s*(\S+)", source):
            self.assert_image(frontend)
        for image, alias in re.findall(
            r"(?im)^\s*FROM\s+(?:--platform=\S+\s+)?(\S+)(?:[ \t]+AS[ \t]+(\S+))?", source
        ):
            if image.casefold() not in aliases:
                self.assert_image(image)
            if alias:
                aliases.add(alias.casefold())
        for image in re.findall(r"(?im)^\s*COPY\s+--from=(\S+)", source):
            if image.casefold() not in aliases and not image.isdecimal():
                self.assert_image(image)
        commands = re.findall(r"(?im)^\s*RUN[ \t]+.*$", source.replace("\\\n", " "))
        self.assert_shell_packages("\n".join(commands))

    def assert_python_requirements(self, path, *, is_template=False):
        source = path.read_text(encoding="utf-8")
        if is_template:
            source = VERSION_TOKENS.sub("1.2.3", source).replace(
                "{{PYTHON_LIBRARY_DEPENDENCY}}", ""
            )
        document = tomllib.loads(source)
        project = document.get("project", {})
        requirements = [
            *document.get("build-system", {}).get("requires", []),
            *project.get("dependencies", []),
        ]
        for group in (
            *project.get("optional-dependencies", {}).values(),
            *document.get("dependency-groups", {}).values(),
        ):
            requirements.extend(group)
        for requirement in requirements:
            self.assertRegex(requirement.split(";", 1)[0].strip(), rf"^{PYTHON_REQUIREMENT}$")
        if "requires-python" in project:
            self.assertRegex("python" + project["requires-python"], rf"^{PYTHON_REQUIREMENT}$")

    def assert_services(self, services):
        for service in services.values():
            if "image" in service:
                self.assert_image(service["image"])

    def test_workflow_versions(self):
        for host in (".github", ".gitverse"):
            for path in (ROOT / host / "workflows").glob("*.yaml"):
                with self.subTest(path=path):
                    workflows = yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
                    for job in workflows["jobs"].values():
                        runner = job.get("runs-on")
                        if isinstance(runner, str) and runner.endswith("-latest"):
                            self.assertEqual((".gitverse", "ubuntu-latest"), (host, runner))
                        if container := job.get("container"):
                            self.assert_image(
                                container["image"] if isinstance(container, dict) else container
                            )
                        self.assert_services(job.get("services", {}))
                        for item in (job, *job.get("steps", [])):
                            if (action := item.get("uses")) and not action.startswith("./"):
                                if action.startswith("docker://"):
                                    self.assert_image(action.removeprefix("docker://"))
                                else:
                                    self.assertRegex(action, r"^[^@\s]+@v[1-9]\d*$")
                            if command := item.get("run"):
                                self.assert_shell_packages(command, apt_wrapper=host == ".gitverse")

    def test_catalog_declares_versions(self):
        source = ROOT / "src"
        for path in [*(ROOT / "tools/docker").glob("Dockerfile*"), *source.rglob("Dockerfile*")]:
            with self.subTest(path=path):
                self.assert_dockerfile(path.read_text(encoding="utf-8"), is_template=True)
        helper = runpy.run_path(str(ROOT / "tests/prepare_cli_offline_image.py"))
        self.assert_dockerfile(helper["DOCKERFILE"])
        for path in [ROOT / "pyproject.toml", *source.rglob("pyproject.toml")]:
            with self.subTest(path=path):
                self.assert_python_requirements(path, is_template=True)
        for path in [
            (ROOT / "tools/docker/requirements-dev.txt"),
            *source.rglob("requirements.txt"),
        ]:
            for requirement in path.read_text(encoding="utf-8").splitlines():
                if requirement.strip() and not requirement.lstrip().startswith("#"):
                    self.assertRegex(requirement, rf"^{PYTHON_REQUIREMENT}$", str(path))
        version = (ROOT / "tools/docker/jekyll.version").read_text(encoding="utf-8").strip()
        self.assertRegex(version, rf"^{PACKAGE_VERSION}$")
        for path in (ROOT / "tools/docker").glob("*.yaml"):
            config = yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
            self.assert_services(config["services"])

    def assert_packages(self, project):
        for path in project.rglob("pyproject.toml"):
            self.assert_python_requirements(path)
        for path in project.glob("src/*/Packages/manifest.json"):
            packages = json.loads(path.read_text(encoding="utf-8"))
            for version in packages["dependencies"].values():
                if not version.startswith("file:"):
                    self.assertRegex(version, r"^\d+\.\d+\.\d+(?:[-+][\w.-]+)?$")
        central = set()
        for path in project.glob("Directory.Packages.props"):
            for item in ElementTree.parse(path).findall(".//PackageVersion"):
                self.assertRegex(item.get("Version") or "", rf"^{NUGET_REQUIREMENT}$")
                central.add(item.attrib["Include"].casefold())
        for path in project.rglob("*.csproj"):
            for item in ElementTree.parse(path).findall(".//PackageReference"):
                name = item.attrib["Include"]
                version = item.get("Version")
                if version is not None:
                    self.assertRegex(version, rf"^{NUGET_REQUIREMENT}$")
                else:
                    self.assertIn(name.casefold(), central)

    def test_generated_docker_and_package_versions(self):
        profiles = sorted(path.name.removesuffix("-tmpl") for path in (ROOT / "src").glob("*-tmpl"))
        selections = [["--profile", name] for name in profiles]
        for branch in ("net", "python"):
            selection = ["--profile", branch]
            for name in profiles:
                if name.startswith(branch + "-"):
                    selection.extend(("--with-profile", name))
            selections.append(selection)
        selections.append(
            [
                "--component",
                "python-apiapp=Accounts",
                "--component",
                "python-apiapp=Orders",
                "--component",
                "python-library=Shared",
                "--python-version",
                "3.13",
            ]
        )
        scratch = ROOT / ".tmp"
        scratch.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="dependency-versions-", dir=scratch) as temporary:
            for index, selection in enumerate(selections):
                with self.subTest(selection=selection):
                    project = Path(temporary) / str(index)
                    generate(["--name", "VersionRules", "--destination", str(project), *selection])
                    for path in (project / "tools/docker").glob("Dockerfile*"):
                        self.assert_dockerfile(path.read_text(encoding="utf-8"))
                    for path in (project / "tools/docker").glob("*.yaml"):
                        config = yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
                        self.assert_services(config["services"])
                    self.assert_packages(project)

    def test_version_rules_accept_tags_and_reject_floating_and_object_references(self):
        self.assert_dockerfile(
            "FROM alpine:latest AS base\nFROM base\nFROM registry:5000/org/image:3.21\n"
        )
        self.assert_shell_packages(
            """python -m pip install 'pytest>=8.3,<9'
dotnet tool install example --version '[2.0,3.0)'
apk add 'git~2.47'"""
        )
        for dockerfile in ("FROM alpine", "FROM alpine:main", "FROM alpine:3.21@object"):
            with self.subTest(dockerfile=dockerfile), self.assertRaises(AssertionError):
                self.assert_dockerfile(dockerfile)
        for command in ("apt-get install git", "apk add git", "python -m pip install pytest"):
            with self.subTest(command=command), self.assertRaises(AssertionError):
                self.assert_shell_packages(command)


if __name__ == "__main__":
    unittest.main()
