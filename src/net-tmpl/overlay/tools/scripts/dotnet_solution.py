"""Read and validate the projects selected by a generated .NET solution."""

import json
import subprocess
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

PROJECT_SUFFIXES = frozenset({".csproj", ".fsproj", ".vbproj"})
UNITY_CACHE_DIRECTORIES = frozenset(
    {"build", "builds", "library", "logs", "memorycaptures", "obj", "temp", "usersettings"}
)


def read_xml(path, expected_root):
    try:
        result = ElementTree.parse(path).getroot()
    except (OSError, ElementTree.ParseError) as error:
        raise ValueError(f"Invalid .NET XML in {path}: {error}") from error
    if result.tag.rsplit("}", 1)[-1] != expected_root:
        raise ValueError(f"Expected {expected_root} in {path}")
    return result


def solution_projects(solution, *, root=None):
    root = Path(root or Path.cwd()).resolve()
    projects = []
    seen = set()
    for entry in read_xml(solution, "Solution").iter():
        if entry.tag.rsplit("}", 1)[-1] != "Project":
            continue
        value = entry.get("Path", "")
        project = PurePosixPath(value.replace("\\", "/"))
        if (
            len(project.parts) < 3
            or project.parts[0] not in {"src", "tests"}
            or ".." in project.parts
            or project.suffix.casefold() not in PROJECT_SUFFIXES
            or not (root / project).resolve().is_relative_to(root)
        ):
            raise ValueError(f"Unexpected .NET solution project path: {value!r}")
        if project.as_posix().casefold() in seen:
            raise ValueError(f"Duplicate .NET solution project: {value}")
        seen.add(project.as_posix().casefold())
        read_xml(root / project, "Project")
        projects.append(project)
    return projects


def solution_configurations(solution, members, configuration, *, root=None):
    """Ask MSBuild which solution projects are enabled and how each one is mapped."""
    if not members:
        return {}
    root = Path(root or Path.cwd()).resolve()
    scratch = root / ".tmp"
    scratch.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix="solution-config-", dir=scratch) as temporary:
        directory = Path(temporary)
        targets = directory / "selection.targets"
        output = directory / "selection.xml"
        targets.write_text(
            """<Project>
  <PropertyGroup>
    <DefaultSolutionTargets>$([MSBuild]::GetPathOfFileAbove('Directory.Solution.targets', '$(SolutionDir)'))</DefaultSolutionTargets>
  </PropertyGroup>
  <Import Project="$(DefaultSolutionTargets)" Condition="'$(DefaultSolutionTargets)' != ''" />
  <Target Name="RepoTemplateReadSolutionConfiguration">
    <WriteLinesToFile File="$(RepoTemplateSolutionOutput)" Lines="$(CurrentSolutionConfigurationContents)" Overwrite="true" Encoding="UTF-8" />
  </Target>
</Project>
""",
            encoding="utf-8",
        )
        subprocess.run(
            [
                "dotnet", "msbuild", str(solution), "-nologo", f"-p:Configuration={configuration}",
                f"-p:DirectorySolutionTargetsPath={targets}", f"-p:RepoTemplateSolutionOutput={output}",
                "-t:RepoTemplateReadSolutionConfiguration",
            ],
            cwd=root,
            check=True,
        )
        mappings = read_xml(output, "SolutionConfiguration")
    declared = set(members)
    selected = {}
    for entry in mappings.findall("ProjectConfiguration"):
        if entry.get("BuildProjectInSolution", "").casefold() != "true":
            continue
        path = PurePosixPath(Path(entry.attrib["AbsolutePath"]).relative_to(root).as_posix())
        if path not in declared or path in selected:
            raise ValueError(f"Unexpected project in the MSBuild solution configuration: {path}")
        mapped_configuration, separator, platform = (entry.text or "").partition("|")
        if not (mapped_configuration and separator and platform):
            raise ValueError(f"Missing MSBuild configuration or platform: {path}")
        selected[path] = mapped_configuration, platform
    return selected


def project_output(project, configuration, platform):
    """Resolve the output directory using the same project properties as VSTest."""
    result = subprocess.run(
        [
            "dotnet", "msbuild", str(project), "-nologo", f"-p:Configuration={configuration}",
            f"-p:Platform={platform}", "-getProperty:TargetDir,OutputPath",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    properties = json.loads(result.stdout)["Properties"]
    location = properties.get("TargetDir") or properties.get("OutputPath")
    if not location:
        raise ValueError(f"Cannot determine the MSBuild output directory for {project}")
    output = (project.parent / location).resolve()
    if not output.is_relative_to(Path.cwd().resolve()):
        raise ValueError(f"MSBuild output is outside the project: {output}")
    return output


def unity_cache_path(path):
    """Recognize Unity's derived directories beneath an actual Unity project."""
    parts = path.parts
    return (
        len(parts) >= 3
        and parts[0] == "src"
        and parts[2].casefold() in UNITY_CACHE_DIRECTORIES
        and (Path(*parts[:2]) / "ProjectSettings/ProjectVersion.txt").is_file()
    )


def dotnet_artifact_path(path):
    """Recognize Unity caches and bin/obj beside an actual .NET project."""
    if unity_cache_path(path):
        return True
    parts = path.parts
    if not parts or parts[0] not in {"src", "tests"}:
        return False
    for index, part in enumerate(parts[2:], start=2):
        if part.casefold() in {"bin", "obj"}:
            parent = Path(*parts[:index])
            if any(
                item.suffix.casefold() in PROJECT_SUFFIXES and item.is_file()
                for item in parent.iterdir()
            ):
                return True
    return False
