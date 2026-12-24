"""Render repeated named .NET and Python components."""

import ctypes
import os
import re
import shutil
import stat
import sys
import tempfile
import tomllib
import uuid
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree

if __package__:
    from ..scripts import template_paths, template_receipt
    from . import release
    from .manifest import (
        DEFAULT_VERSIONS,
        catalog_version,
        metadata,
        profile_ids,
        validate_versions,
        write_manifest,
    )
else:
    import release
    from manifest import (
        DEFAULT_VERSIONS,
        catalog_version,
        metadata,
        profile_ids,
        validate_versions,
        write_manifest,
    )
    from scripts import template_paths, template_receipt

CATALOG = Path(__file__).resolve().parents[2]
NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
DOTNET_SUFFIXES = frozenset({".csproj", ".fsproj", ".vbproj"})
SUPPORTED = {
    "net-apiapp": (None, "api"),
    "net-workerapp": (None, "worker"),
    "net-webapp": ("WebApp", "web"),
    "net-cliapp": ("CliApp", None),
    "net-library": ("Core", None),
    "net-desktopapp": ("DesktopApp", None),
    "net-unity": (None, None),
}
PYTHON_PROFILES = {
    "python-library": ("library", "library", None),
    "python-cliapp": ("cliapp", "cli", None),
    "python-apiapp": ("apiapp", "api", "api"),
    "python-webapp": ("webapp", "web", "web"),
    "python-workerapp": ("workerapp", "worker", "worker"),
}
RESERVED = {"con", "prn", "aux", "nul"} | {
    f"{prefix}{number}" for prefix in ("com", "lpt") for number in range(1, 10)
}


def valid_name(value):
    return bool(NAME.fullmatch(value)) and value.casefold() not in RESERVED


filesystem_path = template_paths.filesystem_path
strict_entries = template_paths.strict_entries


def publish_new(source, destination):
    """Publish a directory without ever replacing an existing destination."""
    if os.name == "nt":
        release.rename(source, destination)  # Windows rename fails if the target exists.
        return
    release.retry_rename(rename_exclusive, source, destination)


def rename_exclusive(source, destination):
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "linux" and hasattr(libc, "renameat2"):
        result = libc.renameat2(-100, os.fsencode(source), -100, os.fsencode(destination), 1)
    elif sys.platform == "darwin" and hasattr(libc, "renamex_np"):
        result = libc.renamex_np(os.fsencode(source), os.fsencode(destination), 0x00000004)
    else:
        raise OSError("Atomic no-replace directory publication is unsupported on this platform")
    if result:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), str(destination))


def replace_tree(root, replacements):
    """Replace known template identifiers in files and names of one component."""
    values = {before.encode(): after.encode() for before, after in replacements}
    pattern = re.compile(b"|".join(map(re.escape, sorted(values, key=len, reverse=True))))
    for path in sorted(strict_entries(root), key=lambda item: len(item.parts), reverse=True):
        if path.is_symlink():
            raise ValueError(f"Unexpected component symlink: {path}")
        if stat.S_ISREG(path.lstat().st_mode):
            path.write_bytes(pattern.sub(lambda match: values[match.group()], path.read_bytes()))
        new_name = pattern.sub(lambda match: values[match.group()], path.name.encode()).decode()
        if new_name != path.name:
            release.rename(path, path.with_name(new_name))


def rename_dotnet(root, replacements):
    """Rewrite complete identifiers simultaneously, preserving unrelated names."""
    if not replacements:
        return
    pattern = re.compile(
        rb"(?<![A-Za-z0-9_.])(?:"
        + b"|".join(re.escape(key.encode()) for key in sorted(replacements, key=len, reverse=True))
        + rb")(?![A-Za-z0-9_])"
    )
    names = {key.encode(): value.encode() for key, value in replacements.items()}
    for path in sorted(strict_entries(root), key=lambda item: len(item.parts), reverse=True):
        if path.is_symlink():
            raise ValueError(f"Unexpected component symlink: {path}")
        if stat.S_ISREG(path.lstat().st_mode):
            path.write_bytes(pattern.sub(lambda match: names[match.group()], path.read_bytes()))
        new_name = pattern.sub(lambda match: names[match.group()], path.name.encode()).decode()
        if new_name != path.name:
            target = path.with_name(new_name)
            if target.exists():
                raise ValueError(f"Path collision: {target}")
            release.rename(path, target)


def render_profiles(
    profile,
    extra,
    project,
    destination,
    versions,
    api_name=None,
    worker_name=None,
    *,
    components=None,
):
    """Reuse the ordinary profile renderer for the named component inputs."""
    if __package__:
        from .generate_repository import build_tree
    else:
        from generate_repository import build_tree
    return build_tree(
        CATALOG,
        [profile, *extra],
        project,
        destination,
        versions,
        api_name,
        worker_name,
        components=components,
    )


def render_python(project, components, initial, scratch, versions):
    if __package__:
        from .generate_repository import python_runtime_values, substitute
    else:
        from generate_repository import python_runtime_values, substitute

    profiles = list(dict.fromkeys(profile for profile, _ in components))
    render_profiles(profiles[0], profiles[1:], project, initial, versions, components=components)
    slug = re.sub(r"[^a-z0-9]+", "-", project.lower()).strip("-")
    package = slug.replace("-", "_")
    library = next((name for profile, name in components if profile == "python-library"), None)
    library = library.lower() if library else None
    originals = scratch / "python-originals"
    originals.mkdir()
    for profile in profiles:
        folder, _, _ = PYTHON_PROFILES[profile]
        for kind in ("src", "tests"):
            source = initial / kind / folder
            target = originals / kind / folder
            target.parent.mkdir(parents=True, exist_ok=True)
            release.rename(source, target)
        names = [name.lower() for kind, name in components if kind == profile]
        for suffix, label in (("", "Пути к компонентам"), ("_EN", "Component directories")):
            doc = initial / f"docs/profiles/{profile}{suffix}.md"
            body = doc.read_text(encoding="utf-8")
            directory = names[0] if len(names) == 1 else "<component>"
            for parent in ("src", "tests", "builds"):
                body = body.replace(f"`{parent}/{folder}", f"`{parent}/{directory}")
            if len(names) > 1:
                body += f"\n{label} — " + ", ".join(f"`src/{name}`" for name in names) + ".\n"
            doc.write_text(body, encoding="utf-8", newline="\n")
    docker_dir = initial / "tools/docker"
    dockerfiles = {}
    for profile in profiles:
        _, _, service = PYTHON_PROFILES[profile]
        if service:
            path = docker_dir / f"Dockerfile.{service}"
            template = CATALOG / f"src/{profile}-tmpl/overlay/tools/docker" / path.name
            dockerfiles[profile] = template.read_text(encoding="utf-8")
            path.unlink()
    for profile, name in components:
        folder, module_suffix, service = PYTHON_PROFILES[profile]
        component = name.lower()
        old_module = f"{package}_{module_suffix}"
        new_module = f"{package}_{component}_{module_suffix}"
        replacements = [
            (old_module, new_module),
            (f"{package}-{folder}", f"{package}-{component}-{folder}"),
        ]
        if library and profile != "python-library":
            replacements.extend(
                [
                    (f"{package}_library", f"{package}_{library}_library"),
                    (f"{package}-library", f"{package}-{library}-library"),
                ]
            )
        for kind in ("src", "tests"):
            target = initial / kind / component
            if target.exists():
                raise ValueError(f"Path collision: {target}")
            shutil.copytree(originals / kind / folder, target)
            replace_tree(target, replacements)
            if kind == "tests":
                for test in strict_entries(target):
                    if (
                        test.parent != filesystem_path(target)
                        or not test.match("test_*.py")
                        or not stat.S_ISREG(test.lstat().st_mode)
                    ):
                        continue
                    release.rename(test, test.with_name(f"test_{component}_{test.name[5:]}"))
        if not service:
            continue
        dockerfile_name = f"Dockerfile.{service}.{component}"
        dockerfile = substitute(
            dockerfiles[profile],
            {
                "PYTHON_VERSION": versions["PythonVersion"],
                "PYTHON_PACKAGE": f"{package}_{component}",
                **python_runtime_values(component, library, service.upper()),
            },
        )
        (docker_dir / dockerfile_name).write_text(dockerfile, encoding="utf-8", newline="\n")
    distributions = {}
    for _, name in components:
        metadata = initial / "src" / name.lower() / "pyproject.toml"
        with metadata.open("rb") as stream:
            distribution = tomllib.load(stream)["project"]["name"]
        # Package indexes treat runs of hyphens, underscores and dots as equivalent.
        normalized = re.sub(r"[-_.]+", "-", distribution).lower()
        if normalized in distributions:
            raise ValueError(
                f"Python distribution name collision: {distributions[normalized]} and {name}"
                f" both select {normalized}"
            )
        distributions[normalized] = name


def render_unity(project, names, initial, scratch, versions):
    """Replace the legacy singleton with independently rendered Unity projects."""
    for suffix, label in (("", "Проекты"), ("_EN", "Projects")):
        path = initial / "docs/profiles" / f"net-unity{suffix}.md"
        text = path.read_text(encoding="utf-8")
        component = names[0] if len(names) == 1 else "<name>"
        for folder in ("src", "tests", "builds", ".tmp/unity", ".tmp/unity-build"):
            text = text.replace(f"{folder}/{project}", f"{folder}/{component}")
        if len(names) > 1:
            text += f"\n{label} — " + ", ".join(f"`src/{name}`" for name in names) + ".\n"
        path.write_text(text, encoding="utf-8", newline="\n")
    for folder in ("src", "tests"):
        placeholder = initial / folder / project
        if not placeholder.is_dir() or placeholder.is_symlink():
            raise ValueError(f"Missing Unity placeholder: {placeholder}")
        shutil.rmtree(placeholder)
    (initial / "tools/scripts/verify-unity.py").unlink()
    all_guids = set()
    for name in names:
        rendered = scratch / f"unity-{name}"
        render_profiles("net-unity", [], name, rendered, versions)
        for folder in ("src", "tests"):
            target = initial / folder / name
            if target.exists():
                raise ValueError(f"Path collision: {target}")
            shutil.copytree(rendered / folder / name, target)
        asset_root = initial / "src" / name
        guids = []
        entries = strict_entries(asset_root)
        for meta in entries:
            if not meta.is_file() or meta.suffix != ".meta":
                continue
            found = re.findall(rb"(?m)^guid: ([0-9a-f]{32})\r?$", meta.read_bytes())
            if len(found) != 1:
                raise ValueError(f"Invalid Unity metadata: {meta}")
            guids.extend(found)
        if not guids or len(set(guids)) != len(guids):
            raise ValueError("Missing or duplicate Unity asset GUIDs")
        mapping = {
            old: uuid.uuid5(
                uuid.NAMESPACE_URL, f"repo-template:{project}:{name}:{old.decode()}"
            ).hex.encode()
            for old in guids
        }
        if len(set(mapping.values())) != len(mapping) or all_guids.intersection(mapping.values()):
            raise ValueError("Unity asset GUID collision")
        all_guids.update(mapping.values())
        pattern = re.compile(b"|".join(map(re.escape, mapping)))
        for path in entries:
            if path.is_file():
                content = path.read_bytes()
                replaced = pattern.sub(
                    lambda match, mapping=mapping: mapping[match.group()], content
                )
                if replaced != content:
                    path.write_bytes(replaced)
        shutil.copy2(
            rendered / "tools/scripts/verify-unity.py",
            initial / f"tools/scripts/verify-unity-{name.lower()}.py",
        )


def component_requirements(project, components, branch):
    """Rebase profile requirements to the final paths of each named component."""
    if __package__:
        from .generate_repository import path_requirements, profile_manifests
    else:
        from generate_repository import path_requirements, profile_manifests
    source = CATALOG / "src"
    foundation = profile_manifests(source, [branch])
    effective = {row["path"]: row for row in path_requirements(foundation, {"PRJ_NAME": project})}
    first = set()
    for profile, name in components:
        values = {
            "PRJ_NAME": name if profile == "net-unity" else project,
            "APIAPP_NAME": name,
            "WORKERAPP_NAME": name,
        }
        manifest = profile_manifests(source, [profile])[-1]
        for row in path_requirements([manifest], values):
            path = row["path"]
            if branch == "python":
                folder, _, service = PYTHON_PROFILES[profile]
                component = name.lower()
                path = re.sub(rf"^(src|tests)/{folder}(?=/|$)", rf"\1/{component}", path)
                if path.startswith(f"tests/{component}/test_"):
                    path = path.replace(
                        f"tests/{component}/test_", f"tests/{component}/test_{component}_", 1
                    )
                if service and path == f"tools/docker/Dockerfile.{service}":
                    path += f".{component}"
            elif profile == "net-unity":
                if path == "tools/scripts/verify-unity.py":
                    path = f"tools/scripts/verify-unity-{name.lower()}.py"
            else:
                suffix, service = SUPPORTED[profile]
                if suffix and path.startswith(("src/", "tests/")):
                    path = path.replace(f"{project}.{suffix}", name)
                if profile in first and service and path == f"tools/docker/Dockerfile.{service}":
                    path += f".{name}"
            effective[path] = {**row, "path": path}
        first.add(profile)
    return [effective[path] for path in sorted(effective)]


def write_solution(root, project, requirements):
    """Create the solution from the final component project paths."""
    expected = template_paths.required_source_paths(requirements, DOTNET_SUFFIXES)
    resolved_root = filesystem_path(root)
    projects = {
        PurePosixPath(path.relative_to(resolved_root).as_posix())
        for folder in ("src", "tests")
        for path in strict_entries(root / folder)
        if path.is_file() and path.suffix.casefold() in DOTNET_SUFFIXES
    }
    if projects != expected:
        details = sorted(path.as_posix() for path in projects ^ expected)
        raise ValueError(
            "Named .NET project files disagree with the contract: " + ", ".join(details)
        )
    solution = ElementTree.Element("Solution")
    for path in sorted(projects):
        try:
            project_file = ElementTree.parse(root / path).getroot()
        except ElementTree.ParseError as error:
            raise ValueError(f"Invalid .NET XML in {path}: {error}") from error
        if project_file.tag.rsplit("}", 1)[-1] != "Project":
            raise ValueError(f"Expected Project in {path}")
        ElementTree.SubElement(solution, "Project", Path=path.as_posix())
    ElementTree.indent(solution, space="    ")
    output = root / f"{project}.slnx"
    output.write_text(
        ElementTree.tostring(solution, encoding="unicode") + "\n", encoding="utf-8", newline="\n"
    )


def generate(project, components, destination, versions=None):
    """Render and publish the named components without replacing a directory."""
    if not valid_name(project):
        raise ValueError("Invalid project name (NAME)")
    if not components or any(
        p not in SUPPORTED | PYTHON_PROFILES or not valid_name(n) for p, n in components
    ):
        raise ValueError("Unsupported profile or invalid component name")
    branches = {"python" if profile in PYTHON_PROFILES else "net" for profile, _ in components}
    if len(branches) != 1:
        raise ValueError("Cannot mix component branches")
    branch = next(iter(branches))
    if __package__:
        from .generate_repository import (
            require_component_dir,
            verify_rendered_tokens,
            verify_requirements,
        )
    else:
        from generate_repository import (
            require_component_dir,
            verify_rendered_tokens,
            verify_requirements,
        )
    for _, name in components:
        require_component_dir(name, branch, "COMPONENTS")
    if "net" in branches:
        template_receipt.require_net_components(name for _, name in components)
    if len({re.sub(r"_+", "_", n.casefold()) for _, n in components}) != len(components):
        raise ValueError("Component names must be unique, ignoring case")
    if any(p == "net-unity" for p, _ in components) and any(
        p != "net-unity" and n.casefold() == project.casefold() for p, n in components
    ):
        raise ValueError("A component name conflicts with the Unity placeholder project path")
    versions = versions or DEFAULT_VERSIONS
    validate_versions(versions, branches)
    destination = filesystem_path(destination)
    if destination.exists() or destination.is_symlink():
        raise ValueError("Destination must not exist")
    destination.parent.mkdir(parents=True, exist_ok=True)
    # A sibling makes the final rename stay on the same filesystem.
    with tempfile.TemporaryDirectory(prefix=".tn-", dir=destination.parent) as temp:
        scratch = Path(temp)
        if "python" in branches:
            initial = scratch / "result"
            render_python(project, components, initial, scratch, versions)
        else:
            initial = None
        if "net" in branches:
            unique = list(dict.fromkeys(p for p, _ in components))
            first = {p: next(n for profile, n in components if profile == p) for p in unique}
            if initial is None:
                initial = scratch / "result"
            render_profiles(
                unique[0],
                unique[1:],
                project,
                initial,
                versions,
                first.get("net-apiapp"),
                first.get("net-workerapp"),
                components=components,
            )
            if "net-unity" in first:
                render_unity(
                    project,
                    [n for p, n in components if p == "net-unity"],
                    initial,
                    scratch,
                    versions,
                )
            rename_dotnet(
                initial,
                {
                    f"{project}.{SUPPORTED[profile][0]}": name
                    for profile, name in first.items()
                    if SUPPORTED[profile][0]
                },
            )
            used = set()
            for profile, name in components:
                if profile == "net-unity":
                    continue
                if profile not in used:
                    used.add(profile)
                    continue
                rendered = scratch / f"net-component-{name}"
                extras = (
                    ["net-library"] if "net-library" in first and profile != "net-library" else []
                )
                render_profiles(
                    profile,
                    extras,
                    project,
                    rendered,
                    versions,
                    name if profile == "net-apiapp" else None,
                    name if profile == "net-workerapp" else None,
                )
                suffix = SUPPORTED[profile][0]
                source_name = f"{project}.{suffix}" if suffix else name
                replacements = {source_name: name} if suffix else {}
                if "net-library" in first and profile != "net-library":
                    replacements[f"{project}.Core"] = first["net-library"]
                for folder in ("src", "tests"):
                    src = rendered / folder / source_name
                    target = initial / folder / name
                    if target.exists():
                        raise ValueError(f"Path collision: {target}")
                    shutil.copytree(src, target)
                    rename_dotnet(target, replacements)
                kind = SUPPORTED[profile][1]
                if not kind:
                    continue
                dockerfile = initial / f"tools/docker/Dockerfile.{kind}"
                new_dockerfile = initial / f"tools/docker/Dockerfile.{kind}.{name}"
                text = (rendered / "tools/docker" / dockerfile.name).read_text(encoding="utf-8")
                if suffix:
                    text = text.replace(source_name, name)
                new_dockerfile.write_text(text, encoding="utf-8", newline="\n")
        generation = {
            "mode": "components",
            "name": project,
            "versions": versions,
            "components": [{"profile": p, "name": n} for p, n in components],
        }
        requirements = component_requirements(project, components, branch)
        if __package__:
            from .generate_repository import write_net_coverage_policy
        else:
            from generate_repository import write_net_coverage_policy
        if branch == "net":
            write_solution(initial, project, requirements)
        if cli_names := [name for profile, name in components if profile == "net-cliapp"]:
            write_net_coverage_policy(initial, cli_names, project)
        write_manifest(
            initial,
            metadata(
                catalog_version(CATALOG),
                generation,
                profile_ids(CATALOG, (p for p, _ in components)),
                requirements=requirements,
            ),
        )
        verify_requirements(initial, requirements)
        verify_rendered_tokens(initial)
        if destination.exists() or destination.is_symlink():
            raise FileExistsError(destination)
        publish_new(initial, destination)
