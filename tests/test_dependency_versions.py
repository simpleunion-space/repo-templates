"""Check external dependency references in the catalog and generated projects."""

import ast
import json
import re
import runpy
import shlex
import tempfile
import tomllib
import unittest
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree

import yaml

from tools.generators.generate_repository import main as generate
from tools.scripts.template_receipt import version as catalog_version

ROOT = Path(__file__).resolve().parents[1]
DOCKER_TAG = r"(?:latest|v?[0-9]+(?:\.[0-9]+)*(?:[-_][A-Za-z0-9][A-Za-z0-9_.-]*)?)"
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
REMOTE_VERSION = r"v?\d+(?:\.\d+){1,2}(?:[-+][\w.-]+)?"


def shell_commands(source):
    """Split the installation commands used in Dockerfiles."""
    for line in source.replace("\\\n", " ").splitlines():
        line = line.strip()
        if line.upper().startswith("RUN "):
            line = line[4:].lstrip()
            # RUN accepts Docker-specific options before its shell or JSON form.
            while line.startswith("--"):
                _, _, line = line.partition(" ")
                line = line.lstrip()
            if line.startswith("["):
                command = json.loads(line)
                if not isinstance(command, list) or not all(
                    isinstance(item, str) for item in command
                ):
                    raise ValueError("Invalid exec-form RUN")
                yield command
                continue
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


def python_commands(source):
    """Find literal command vectors, including those assigned before subprocess calls."""
    nodes = list(ast.walk(ast.parse(source)))
    constants = {}
    for node in nodes:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    value = node.value.value if isinstance(node.value, ast.Constant) else None
                    constants.setdefault(target.id, set()).add(
                        value if isinstance(value, str) else None
                    )

    def literal(item):
        if isinstance(item, ast.Constant) and isinstance(item.value, str):
            return item.value
        if isinstance(item, ast.Name) and len(constants.get(item.id, ())) == 1:
            return next(iter(constants[item.id]))
        return None

    # subprocess.run([...]), command variables and local wrappers taking positional arguments.
    for node in nodes:
        if isinstance(node, (ast.List, ast.Tuple)):
            items = node.elts
        elif isinstance(node, ast.Call):
            items = node.args
            # Shell-form invocations can pass a single string (or a named constant).
            for item in items[:1] or [k.value for k in node.keywords if k.arg == "args"]:
                command = literal(item)
                if command and re.search(r"\b(?:install|clone|curl|wget|apk)\b", command):
                    yield from shell_commands(command)
        else:
            continue
        if items:
            values = [literal(item) for item in items]
            for index in range(len(values) - 2):
                if values[index : index + 3] == ["-m", "pip", "install"]:
                    yield ["python", *values[index:]]
            if (
                values[:2]
                in (
                    ["pip", "install"],
                    ["pip3", "install"],
                    ["apt-get", "install"],
                    ["apk", "add"],
                    ["gem", "install"],
                    ["git", "clone"],
                )
                or values[:3] == ["dotnet", "tool", "install"]
                or values[:1]
                in (
                    ["curl"],
                    ["wget"],
                    ["bash"],
                    ["sh"],
                )
            ):
                yield values


class DependencyVersionsTest(unittest.TestCase):
    def assert_image(self, image):
        repository, delimiter, tag = image.rsplit("/", 1)[-1].rpartition(":")
        self.assertTrue(repository and delimiter and "@" not in image, image)
        self.assertRegex(tag, rf"^{DOCKER_TAG}$")

    def assert_shell_packages(self, source):
        for command in shell_commands(source):
            self.assert_install_command(command)

    def assert_install_command(self, command, *, python_source=False):
        tools = {
            "apt": "install",
            "apt-get": "install",
            "apk": "add",
            "pip": "install",
            "gem": "install",
        }
        if command[:1] == ["sudo"]:
            command = command[1:]
        if command[:1] == ["env"]:
            command = command[1:]
        while command and command[0] and re.match(r"^\w+=", command[0]):
            command = command[1:]
        if not command or command[0] is None:
            return
        if command[0].rsplit("/", 1)[-1] in {"sh", "bash"}:
            for index, option in enumerate(command[1:], 1):
                if option and re.fullmatch(r"-[a-zA-Z]*c[a-zA-Z]*", option):
                    self.assertIsNotNone(command[index + 1], "Dynamic shell installation command")
                    for nested in shell_commands(command[index + 1]):
                        self.assert_install_command(nested)
                    return
        if re.fullmatch(r"python(?:\d+(?:\.\d+)?)?", command[0].rsplit("/", 1)[-1]) and command[
            1:3
        ] == ["-m", "pip"]:
            command = command[2:]
        tool = command[0].rsplit("/", 1)[-1]
        if re.fullmatch(r"pip\d+(?:\.\d+)?", tool):
            tool = "pip"
        if command[1:2] == [tools.get(tool)]:
            arguments = command[2:]
            if tool in {"apt", "apt-get", "apk"}:
                packages = [item for item in arguments if item and not item.startswith("-")]
                constraint = r"(?:=|~|[<>]=?)" if tool == "apk" else "="
                for package in packages:
                    self.assertRegex(package, rf"^[\w.+-]+{constraint}{PACKAGE_VERSION}$")
            elif tool == "pip":
                self.assert_pip_packages(arguments, python_source=python_source)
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
        elif tool in {"curl", "wget"}:
            for address in command[1:]:
                if self.remote_address(address):
                    self.assert_versioned_address(address)
        elif command[:2] == ["git", "clone"]:
            if any(self.remote_address(arg) for arg in command[2:]):
                references = []
                for index, arg in enumerate(command[2:], 2):
                    if arg in {"--branch", "-b"}:
                        references.append(command[index + 1])
                    elif arg and arg.startswith("--branch="):
                        references.append(arg.split("=", 1)[1])
                self.assertEqual(len(references), 1, "External Git clone requires a version tag")
                self.assertRegex(references[0], rf"^{REMOTE_VERSION}$")

    def assert_pip_packages(self, arguments, *, python_source):
        value_flags = {
            "-r",
            "--requirement",
            "-c",
            "--constraint",
            "-t",
            "--target",
            "--index-url",
            "-i",
            "--extra-index-url",
            "--find-links",
            "-f",
            "--prefix",
            "--root",
            "--cache-dir",
            "--trusted-host",
        }
        source_flags = {"-r", "--requirement", "-c", "--constraint"}
        arguments = iter(arguments)
        for package in arguments:
            if package in value_flags:
                value = next(arguments, "")
                self.assertTrue(value is None and python_source or bool(value), package)
                if package in source_flags and value:
                    self.assertFalse("://" in value or value.startswith("git@"), value)
                continue
            if package is None:
                self.assertTrue(python_source, "Dynamic external dependency")
                continue
            if package.startswith("-"):
                self.assertNotRegex(package, r"^--(?:require-hashes|hash)(?:=|$)")
                if package.split("=", 1)[0] in source_flags and "=" in package:
                    value = package.split("=", 1)[1]
                    self.assertFalse("://" in value or value.startswith("git@"), value)
                elif package.startswith(("-r", "-c")) and not package.startswith("--"):
                    value = package[2:]
                    self.assertFalse("://" in value or value.startswith("git@"), value)
                continue
            if "://" not in package and (
                package == "."
                or package.startswith(("./", "../", "/"))
                or package.endswith((".whl", ".tar.gz"))
            ):
                continue
            self.assertRegex(package, rf"^{PYTHON_REQUIREMENT}$")

    @staticmethod
    def remote_address(address):
        return bool(address and ("://" in address or address.startswith("git@")))

    def assert_versioned_address(self, address):
        parsed = urlsplit(address)
        self.assertNotRegex(
            address, r"(?i)(?:[@#?&](?:sha|md5|digest)|/(?:main|master|develop)(?:/|$))"
        )
        if parsed.fragment:
            self.assertRegex(parsed.fragment, rf"^{REMOTE_VERSION}$")
        else:
            self.assertRegex(
                parsed.path,
                rf"/(?:{REMOTE_VERSION}(?:\.tar\.gz|\.zip)?$"
                rf"|(?:releases/(?:download/)?|archive/(?:refs/tags/)?){REMOTE_VERSION}/[^/]+$)",
                f"External retrieval has no version reference: {address}",
            )

    def assert_versioned_add(self, source):
        for instruction in re.findall(r"(?im)^\s*ADD[ \t]+(.+)$", source):
            values = instruction.strip()
            while values.startswith("--"):
                _, _, values = values.partition(" ")
                values = values.lstrip()
            arguments = json.loads(values) if values.startswith("[") else shlex.split(values)
            for address in arguments[:-1]:
                if self.remote_address(address):
                    self.assert_versioned_address(address)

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
        for instruction in re.findall(r"(?im)^\s*COPY\s+(.+)$", source.replace("\\\n", " ")):
            for image in re.findall(r"(?:^|\s)--from(?:=|\s+)(\S+)", instruction):
                if image.casefold() not in aliases and not image.isdecimal():
                    self.assert_image(image)
        commands = re.findall(r"(?im)^\s*RUN[ \t]+.*$", source.replace("\\\n", " "))
        self.assert_shell_packages("\n".join(commands))
        self.assert_versioned_add(source.replace("\\\n", " "))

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
            *source.rglob("requirements*.txt"),
        ]:
            for requirement in path.read_text(encoding="utf-8").splitlines():
                if requirement.strip() and not requirement.lstrip().startswith("#"):
                    self.assertRegex(requirement, rf"^{PYTHON_REQUIREMENT}$", str(path))
        version = (ROOT / "tools/docker/jekyll.version").read_text(encoding="utf-8").strip()
        self.assertRegex(version, rf"^{PACKAGE_VERSION}$")
        for path in (ROOT / "tools/docker").glob("*.yaml"):
            config = yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
            self.assert_services(config["services"])
        for path in [*(ROOT / "tools").rglob("*.py"), *source.rglob("*.py")]:
            # Some template source contains Python identifiers or literals with tokens.
            if "/tools/" not in path.relative_to(ROOT).as_posix() and path.is_relative_to(source):
                continue
            content = path.read_text(encoding="utf-8")
            if not re.search(r"\b(?:install|clone|curl|wget|apk)\b", content):
                continue
            content = re.sub(r"\{\{[A-Z_0-9]+\}\}", "TemplateToken", content)
            for command in python_commands(content):
                with self.subTest(path=path, command=command):
                    self.assert_install_command(command, python_source=True)

    def test_browser_image_and_playwright_package_use_the_same_version(self):
        dockerfile = (ROOT / "tools/docker/Dockerfile.browser").read_text(encoding="utf-8")
        image = re.search(
            r"(?m)^FROM mcr\.microsoft\.com/playwright/python:v([^\s]+)-noble$", dockerfile
        )
        package = re.search(r"\bplaywright==([\d.]+)", dockerfile)
        self.assertIsNotNone(image)
        self.assertIsNotNone(package)
        self.assertEqual(image[1], package[1])

    def assert_packages(self, project):
        for path in project.rglob("pyproject.toml"):
            self.assert_python_requirements(path)
        for path in project.rglob("requirements*.txt"):
            for requirement in path.read_text(encoding="utf-8").splitlines():
                if requirement.strip() and not requirement.lstrip().startswith("#"):
                    self.assertRegex(requirement, rf"^{PYTHON_REQUIREMENT}$", str(path))
        for path in project.glob("src/*/Packages/manifest.json"):
            packages = json.loads(path.read_text(encoding="utf-8"))
            for version in packages["dependencies"].values():
                if not version.startswith("file:"):
                    self.assertEqual(version, catalog_version(version))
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
        scratch = ROOT / "builds/tmp/tests"
        scratch.mkdir(parents=True, exist_ok=True)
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

    def test_dependency_checks_cover_exec_form_and_remote_add(self):
        self.assert_dockerfile(
            'FROM alpine:3.21\nRUN ["python3", "-m", "pip", "install", "pytest>=8.3,<9"]\n'
            "RUN python3 -m pip install .\n"
            "ADD https://example.invalid/releases/v1.2.3/tool /tool\n"
        )
        for statement in (
            "RUN python3 -m pip install pytest",
            'RUN ["python", "-m", "pip", "install", "pytest"]',
            "RUN pip3 install -r requirements.txt pytest",
            "RUN --mount=type=cache,target=/tmp/cache python3 -m pip install pytest",
            "RUN env PIP_NO_CACHE_DIR=1 python3 -m pip install pytest",
            "RUN sh -c 'python3 -m pip install pytest'",
            "RUN python3 -m pip install -rhttps://example.invalid/requirements.txt",
            "RUN python3 -m pip install pytest==8.3.0 --require-hashes",
            "ADD https://example.invalid/main/tool /tool",
            'ADD ["https://example.invalid/tool.tar.gz", "/tool"]',
        ):
            with self.subTest(statement=statement), self.assertRaises(AssertionError):
                self.assert_dockerfile(f"FROM alpine:3.21\n{statement}\n")
        commands = python_commands(
            'subprocess.run([sys.executable, "-m", "pip", "install", "pytest"])'
        )
        with self.assertRaises(AssertionError):
            self.assert_install_command(next(commands), python_source=True)

    def test_external_retrieval_and_assigned_install_commands(self):
        for sample in (
            'subprocess.run("pip install pytest", shell=True)',
            'command = "pip install pytest"\nsubprocess.run(command, shell=True)',
            'subprocess.run(args="python -m pip install pytest", shell=True)',
        ):
            with self.subTest(sample=sample):
                commands = list(python_commands(sample))
                self.assertIn(["pip", "install", "pytest"], [cmd[-3:] for cmd in commands])
                with self.assertRaises(AssertionError):
                    self.assert_install_command(commands[0], python_source=True)
        self.assert_dockerfile(
            "FROM alpine:3.21 AS build\n"
            "RUN curl -fsSL https://example.invalid/releases/v1.2.3/install.sh | sh\n"
            "RUN git clone --branch v1.2.3 https://example.invalid/project.git\n"
            "RUN bash -lc \"python3 -m pip install 'pytest>=8.3'\"\n"
            "COPY --chown=1000 --from=build /out /out\n"
        )
        for statement in (
            "RUN curl -fsSL https://example.invalid/main/install.sh | sh",
            "RUN wget https://example.invalid/install.sh",
            "RUN curl https://example.invalid/api/v1.2.3/files/latest/tool",
            "RUN git clone https://example.invalid/project.git",
            "RUN git clone --branch main https://example.invalid/project.git",
            "RUN bash -lc 'python3 -m pip install pytest'",
            "COPY --chown=1000 --from=org/image /out /out",
        ):
            with self.subTest(statement=statement), self.assertRaises(AssertionError):
                self.assert_dockerfile(f"FROM alpine:3.21\n{statement}\n")
        for source in (
            'command = [sys.executable, "-m", "pip", "install", "pytest"]\nsubprocess.run(command)',
            'package = "pytest"\ncommand = ["pip", "install", package]\nsubprocess.run(command)',
        ):
            with self.subTest(source=source), self.assertRaises(AssertionError):
                self.assert_install_command(next(python_commands(source)), python_source=True)


if __name__ == "__main__":
    unittest.main()
