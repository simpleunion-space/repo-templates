"""Compose, validate, and publish a repository for the catalog Make target."""

import argparse
import json
import os
import re
import shutil
import subprocess
import tempfile
import tomllib
from pathlib import Path, PurePosixPath

if __package__:
    from ..scripts import template_paths
    from ..scripts.verify_template import unresolved_paths
    from . import named, release
    from .manifest import (
        DEFAULT_VERSIONS,
        VERSION_FLAGS,
        catalog_version,
        metadata,
        template_receipt,
        validate_versions,
        write_manifest,
    )
else:
    import named
    import release
    from manifest import (
        DEFAULT_VERSIONS,
        VERSION_FLAGS,
        catalog_version,
        metadata,
        template_receipt,
        validate_versions,
        write_manifest,
    )
    from scripts import template_paths
    from scripts.verify_template import unresolved_paths

CATALOG = Path(__file__).resolve().parents[2]
NAME = re.compile(r"[A-Za-z][A-Za-z0-9._-]*")
CSHARP_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
CSHARP_KEYWORDS = frozenset(
    {
        "abstract",
        "as",
        "base",
        "bool",
        "break",
        "byte",
        "case",
        "catch",
        "char",
        "checked",
        "class",
        "const",
        "continue",
        "decimal",
        "default",
        "delegate",
        "do",
        "double",
        "else",
        "enum",
        "event",
        "explicit",
        "extern",
        "false",
        "finally",
        "fixed",
        "float",
        "for",
        "foreach",
        "goto",
        "if",
        "implicit",
        "in",
        "int",
        "interface",
        "internal",
        "is",
        "lock",
        "long",
        "namespace",
        "new",
        "null",
        "object",
        "operator",
        "out",
        "override",
        "params",
        "private",
        "protected",
        "public",
        "readonly",
        "ref",
        "return",
        "sbyte",
        "sealed",
        "short",
        "sizeof",
        "stackalloc",
        "static",
        "string",
        "struct",
        "switch",
        "this",
        "throw",
        "true",
        "try",
        "typeof",
        "uint",
        "ulong",
        "unchecked",
        "unsafe",
        "ushort",
        "using",
        "virtual",
        "void",
        "volatile",
        "while",
        "__arglist",
        "__makeref",
        "__reftype",
        "__refvalue",
    }
)
TOKEN = template_receipt.TOKEN_TEXT
COMPOSE_TASKS = ("verify", "build", "tests")
UNITY_CACHE_DIRECTORIES = {
    "build",
    "builds",
    "library",
    "logs",
    "memorycaptures",
    "temp",
    "usersettings",
}
TEXT_SUFFIXES = {
    "asmdef",
    "axaml",
    "cs",
    "cshtml",
    "csproj",
    "dockerignore",
    "editorconfig",
    "env",
    "gitattributes",
    "gitignore",
    "json",
    "md",
    "meta",
    "mk",
    "props",
    "py",
    "slnx",
    "toml",
    "txt",
    "unity",
    "xml",
    "yaml",
    "yml",
}


def safe_path(value):
    return template_paths.portable_path(value, allow_tokens=True)


def excluded_overlay_path(path):
    return (
        path.parts[0] == ".template"
        or template_paths.local_path(path)
        or any(part.casefold() in {"bin", "obj"} for part in path.parts)
        or (
            len(path.parts) >= 3
            and path.parts[:2] == ("src", "{{PRJ_NAME}}")
            and path.parts[2].casefold() in UNITY_CACHE_DIRECTORIES
        )
    )


def profile_manifests(source, selected):
    base = json.loads((source / "base-tmpl/.template/template.json").read_text(encoding="utf-8"))
    if base.get("schemaVersion") != 2 or base.get("id") != "base":
        raise ValueError("Invalid base template manifest or schema")
    if len(set(selected)) != len(selected):
        raise ValueError("The same profile cannot be selected more than once")
    if "base" in selected:
        if selected != ["base"]:
            raise ValueError("The base profile cannot be combined with another profile")
        return [base]

    manifests = {"base": base}

    def read(profile):
        if profile not in manifests:
            if not re.fullmatch(r"[a-z][a-z0-9-]*", profile):
                raise ValueError(f"Unsupported profile: {profile}")
            path = source / f"{profile}-tmpl/.template/profile.json"
            if not path.is_file():
                raise ValueError(f"Unsupported profile: {profile}")
            manifest = json.loads(path.read_text(encoding="utf-8"))
            if (
                manifest.get("id") != profile
                or manifest.get("schemaVersion") != 2
                or manifest.get("requiredBaseSchemaVersion") != 2
            ):
                raise ValueError(f"Invalid manifest or schema for {profile}")
            manifests[profile] = manifest
        return manifests[profile]

    chains = []
    for profile in selected:
        chain = []
        while profile != "base":
            if profile in chain:
                raise ValueError(f"Profile inheritance cycle detected at: {profile}")
            manifest = read(profile)
            parent = manifest.get("parentProfile")
            if (
                not isinstance(parent, str)
                or manifest.get("requiredParentSchemaVersion") != read(parent)["schemaVersion"]
            ):
                raise ValueError(f"Profile {profile} requires an unsupported parent schema")
            chain.append(profile)
            profile = parent
        chains.append(chain[::-1])

    if len(chains) > 1:
        groups = {manifests[profile].get("compositionGroup") for profile in selected}
        if (
            len(groups) != 1
            or not groups <= {"net-components", "python-components"}
            or len({chain[0] for chain in chains}) != 1
        ):
            raise ValueError(
                "Selected profiles are incompatible; .NET and Python profiles cannot be mixed"
            )
        leaves = [
            profile for profile in selected if not any(profile in chain[:-1] for chain in chains)
        ]
        occupied = {}
        ignores = {
            safe_path(value).as_posix().casefold()
            for profile in selected
            for value in manifests[profile].get("compositionIgnorePaths", [])
        }
        for profile in leaves:
            overlay = source / f"{profile}-tmpl/overlay"
            if not overlay.is_dir():
                continue
            for item in named.strict_entries(overlay, excluded=excluded_overlay_path):
                if item.is_file():
                    target = item.relative_to(named.filesystem_path(overlay)).as_posix().casefold()
                    if target in occupied and not any(
                        target == key or target.startswith(key + "/") for key in ignores
                    ):
                        raise ValueError(
                            f"Combined profile overlays conflict at: {target} ({occupied[target]}, {profile})"
                        )
                    occupied[target] = profile

    depth = {profile: index for chain in chains for index, profile in enumerate(chain)}
    return [
        base,
        *(
            manifests[profile]
            for profile in sorted(
                depth,
                key=lambda item: (depth[item], manifests[item].get("compositionOrder", 1000), item),
            )
        ),
    ]


def substitute(text, values):
    return TOKEN.sub(lambda match: values.get(match[0][2:-2], match[0]), text)


def path_requirements(manifests, values):
    effective = {}
    for manifest in manifests:
        for removal in manifest.get("removePaths", []):
            excluded = safe_path(substitute(removal, values)).as_posix()
            effective = {
                path: rule
                for path, rule in effective.items()
                if path != excluded and not path.startswith(excluded + "/")
            }
        requirements = manifest.get("pathRequirements")
        if not isinstance(requirements, list):
            raise TypeError(f"Missing pathRequirements in {manifest['id']}")
        for requirement in requirements:
            original = safe_path(requirement["path"]).as_posix()
            path = safe_path(substitute(original, values)).as_posix()
            kind, status = requirement["kind"], requirement["status"]
            if (
                TOKEN.search(path)
                or kind not in {"file", "directory"}
                or status not in {"required", "optional"}
            ):
                raise ValueError(f"Invalid path requirement: {requirement!r}")
            effective[path] = {"path": path, "kind": kind, "status": status}
    return [effective[path] for path in sorted(effective)]


def verify_requirements(root, requirements, *, prune=False):
    required = [entry["path"] for entry in requirements if entry["status"] == "required"]
    for entry in requirements:
        relative = entry["path"]
        path = root / safe_path(relative)
        if entry["status"] == "optional" and not path.exists():
            continue
        present = path.is_dir() if entry["kind"] == "directory" else path.is_file()
        if not present:
            raise ValueError(f"Expected {entry['kind']} at {relative}")
        if (
            prune
            and entry["status"] == "optional"
            and path.is_dir()
            and not (
                any(item.startswith(relative + "/") for item in required)
                or any(item.is_file() and item.name != ".gitkeep" for item in path.rglob("*"))
            )
        ):
            shutil.rmtree(path)


def copy_overlay(source, destination, excludes=()):
    origins = named.strict_entries(source, excluded=excluded_overlay_path)
    source = named.filesystem_path(source)
    seen = set()
    for origin in sorted(origins, key=lambda item: (len(item.parts), item)):
        relative = origin.relative_to(source)
        path = safe_path(relative.as_posix()).as_posix()
        if any(path == key or path.startswith(key + "/") for key in excludes):
            continue
        normalized = path.casefold()
        if normalized in seen:
            raise ValueError(f"Template path collision: {path}")
        seen.add(normalized)
        target = destination / relative
        if origin.is_dir():
            target.mkdir(exist_ok=True)
        else:
            shutil.copyfile(origin, target)


def compose_fragments(source, destination, manifests, values, components):
    profiles = {manifest["id"]: manifest for manifest in manifests}
    selected = components if components is not None else [(profile, None) for profile in profiles]
    services = {task: {} for task in (*COMPOSE_TASKS, "runtime")}
    runtime_kinds = set()
    docker = destination / "tools/docker"

    def add_service(task, service, file, parameters):
        if not re.fullmatch(r"[a-z][a-z0-9_-]*", service) or service in {task, *services[task]}:
            raise ValueError(f"Invalid or duplicate Compose service name: {service}")
        text = file.read_text(encoding="utf-8").strip("\n")
        services[task][service] = substitute(
            text, {**values, **parameters, "COMPOSE_SERVICE_NAME": service}
        )

    for profile, component in selected:
        manifest = profiles[profile]
        folder = source / f"{profile}-tmpl"
        if runtime := manifest.get("composeService"):
            kind = runtime["name"]
            first = kind not in runtime_kinds
            runtime_kinds.add(kind)
            suffix = ""
            if component is not None and (profile.startswith("python-") or not first):
                suffix = component.lower() if profile.startswith("python-") else component
            port = runtime.get("port") if first else None
            add_service(
                "runtime",
                f"{kind}-{suffix.lower()}" if suffix else kind,
                folder / safe_path(runtime["file"]),
                {
                    "COMPOSE_DOCKERFILE": f"Dockerfile.{kind}.{suffix}"
                    if suffix
                    else f"Dockerfile.{kind}",
                    "COMPOSE_PORTS": f"    ports:\n      - {json.dumps(port)}\n" if port else "",
                },
            )
        for task, fragment in manifest.get("composeTaskServiceFragments", {}).items():
            if task not in COMPOSE_TASKS:
                raise ValueError(f"Unsupported Compose task in {profile}: {task}")
            stem = f"{task}-{manifest['composeTaskServiceName']}"
            service = f"{stem}-{component.lower()}" if component is not None else stem
            add_service(
                task,
                service,
                folder / safe_path(fragment),
                {
                    "PRJ_NAME": component or values["PRJ_NAME"],
                    "COMPOSE_TASK_SCRIPT": f"{service}.py",
                },
            )

    marker = "# {{COMPOSE_PROFILE_SERVICES}}"
    for task in COMPOSE_TASKS:
        path = docker / f"{task}.yaml"
        if not path.is_file():
            continue
        content = path.read_text(encoding="utf-8")
        if content.count(marker) != 1:
            if services[task]:
                raise ValueError(f"Missing or duplicate Compose service slot in {path}")
            continue
        content = content.replace(marker, "\n".join(services[task].values()))
        path.write_text(content.rstrip("\n") + "\n", encoding="utf-8", newline="\n")
    if services["runtime"]:
        with (docker / "compose.yaml").open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(f"name: {values['PROJECT_SLUG']}\nservices:\n")
            stream.write("\n".join(services["runtime"].values()) + "\n")


def python_install_args(component, library):
    args = ["python", "/workspace/install_runtime.py", f"src/{component}"]
    if library:
        args.append(f"src/{library}")
    return json.dumps(args)


def python_runtime_values(component, library, service):
    sources = (component, library) if library else (component,)
    return {
        f"PYTHON_RUNTIME_{service}_COPY": "\n".join(
            f"COPY src/{source} /workspace/src/{source}" for source in sources
        ),
        f"PYTHON_INSTALL_{service}_ARGS": python_install_args(component, library),
    }


def token_values(destination, manifests, project, versions, api_name, worker_name):
    profiles = {manifest["id"] for manifest in manifests}
    slug = re.sub(r"[^a-z0-9]+", "-", project.lower()).strip("-")
    package = slug.replace("-", "_")
    library = "library" if "python-library" in profiles else None
    library_requirement = ""
    if library:
        with (destination / "src/library/pyproject.toml").open("rb") as stream:
            library_version = tomllib.load(stream)["project"]["version"]
        library_requirement = f'    "{package}-library=={library_version}",\n'
    values = {
        "PRJ_NAME": project,
        "PROJECT_SLUG": slug,
        "PYTHON_PACKAGE": package,
        "APIAPP_NAME": api_name,
        "WORKERAPP_NAME": worker_name,
        "DOTNET_SDK_VERSION": versions["DotnetSdkVersion"],
        "TARGET_FRAMEWORK": versions["TargetFramework"],
        "DOTNET_RUNTIME_VERSION": versions["TargetFramework"].removeprefix("net"),
        "PYTHON_VERSION": versions["PythonVersion"],
        "PYTHON_RUFF_TARGET": "py" + "".join(versions["PythonVersion"].split(".")[:2]),
        "UNITY_VERSION": versions["UnityVersion"],
        "CORE_PROJECT_REFERENCE": f'<ProjectReference Include="../{project}.Core/{project}.Core.csproj" />'
        if "net-library" in profiles
        else "",
        "PROJECT_IDENTITY_EXPRESSION": f"global::{project}.Core.TemplateMarker.ProjectName"
        if "net-library" in profiles
        else f'"{project}"',
        "PYTHON_LIBRARY_IMPORT": f"\nfrom {package}_library import project_name\n"
        if "python-library" in profiles
        else "",
        "PYTHON_LIBRARY_DEPENDENCY": library_requirement,
        "PYTHON_PROJECT_NAME_EXPRESSION": "project_name()"
        if "python-library" in profiles
        else f'"{project}"',
    }
    for service, component in (("API", "apiapp"), ("WEB", "webapp"), ("WORKER", "workerapp")):
        values.update(python_runtime_values(component, library, service))
    packages = {}
    for manifest in manifests:
        for name, version in manifest.get("packageVersions", {}).items():
            if not re.fullmatch(r"[A-Za-z0-9_.-]+", name) or not re.fullmatch(
                r"[A-Za-z0-9.+_-]+", str(version)
            ):
                raise ValueError(f"Invalid central package version: {name} {version}")
            entry = packages.setdefault(name.casefold(), (name, str(version)))
            if entry[1] != str(version):
                raise ValueError(f"Conflicting package version for {name}: {entry[1]} vs {version}")
    values["CENTRAL_PACKAGE_VERSIONS"] = "\n".join(
        f'    <PackageVersion Include="{name}" Version="{version}" />'
        for _, (name, version) in sorted(packages.items())
    )
    paths = sorted(
        substitute(path.relative_to(destination).as_posix(), values)
        for parent in ("src", "tests")
        for path in (destination / parent).rglob("*.csproj")
    )
    values["SOLUTION_PROJECTS"] = "\n".join(f'    <Project Path="{path}" />' for path in paths)
    return values


def expand_tree(destination, values):
    paths = named.strict_entries(destination)
    root = named.filesystem_path(destination)
    seen = set()
    for path in paths:
        result = safe_path(substitute(path.relative_to(root).as_posix(), values)).as_posix()
        if TOKEN.search(result) or result.casefold() in seen:
            raise ValueError(f"Unresolved token or colliding path: {result}")
        seen.add(result.casefold())
    for path in sorted(paths, key=lambda item: len(item.parts), reverse=True):
        if path.is_file() and (
            path.suffix[1:] in TEXT_SUFFIXES
            or path.name.lstrip(".") in TEXT_SUFFIXES
            or path.name == ".env.example"
            or path.name == "Makefile"
            or path.name.startswith("Dockerfile")
        ):
            content = substitute(path.read_text(encoding="utf-8"), values)
            if TOKEN.search(content):
                raise ValueError(f"Unresolved template tokens found in {path}")
            path.write_text(content, encoding="utf-8", newline="\n")
        name = substitute(path.name, values)
        if name != path.name:
            release.rename(path, path.with_name(name))


def verify_rendered_tokens(root):
    """Apply the autonomous token check to staged content before publication."""
    if unresolved := unresolved_paths(named.filesystem_path(root), catalog=False):
        raise ValueError("Unresolved template tokens found:\n" + "\n".join(unresolved))


def require_csharp_name(name, label):
    if any(
        not CSHARP_IDENTIFIER.fullmatch(part) or part in CSHARP_KEYWORDS for part in name.split(".")
    ):
        raise ValueError(f"{label} must use valid C# namespace segments: {name}")


def require_component_dir(name, branch, label):
    ignored = {"bin", "obj"} if branch == "net" else {"dist"}
    if name.casefold() in ignored or template_paths.local_path(PurePosixPath(name)):
        raise ValueError(f"{label} names an ignored {branch} output directory: {name}")


def write_net_coverage_policy(destination, names, expected, *, include_axaml=False):
    path = destination / "tools/coverage/policy.json"
    policy = json.loads(path.read_text(encoding="utf-8"))
    if include_axaml:
        policy["include"].append("src/**/*.axaml")
    policy["cli_smoke"] = [
        {"project": f"src/{name}/{name}.csproj", "expected": expected} for name in names
    ]
    path.write_text(json.dumps(policy, indent=2) + "\n", encoding="utf-8", newline="\n")


def build_tree(
    catalog,
    profiles,
    project,
    destination,
    versions,
    api_name=None,
    worker_name=None,
    *,
    components=None,
):
    if not NAME.fullmatch(project):
        raise ValueError(f"Invalid project name (NAME): {project}")
    api_name = api_name or f"{project}.Api"
    worker_name = worker_name or f"{project}.WorkerApp"
    for label, name in (("APIAPP_NAME", api_name), ("WORKERAPP_NAME", worker_name)):
        if not NAME.fullmatch(name):
            raise ValueError(f"Invalid component name ({label}): {name}")
    source = catalog / "src"
    manifests = profile_manifests(source, list(profiles))
    profile_ids = {manifest["id"] for manifest in manifests}
    validate_versions(versions, profile_ids)
    if "net" in profile_ids:
        require_csharp_name(project, "NAME")
    if "net-apiapp" in profile_ids:
        require_csharp_name(api_name, "APIAPP_NAME")
        require_component_dir(api_name, "net", "APIAPP_NAME")
    if "net-workerapp" in profile_ids:
        require_csharp_name(worker_name, "WORKERAPP_NAME")
        require_component_dir(worker_name, "net", "WORKERAPP_NAME")
    if "net-unity" in profile_ids and not components:
        require_component_dir(project, "net", "NAME")
    destination.mkdir()
    copy_overlay(source / "base-tmpl", destination)
    selected = [entry for entry in manifests if entry["id"] in profiles]
    composition = {
        (entry.get("compositionOverlay"), tuple(entry.get("compositionIgnorePaths", ())))
        for entry in selected
    }
    if len(profiles) > 1 and len(composition) > 1:
        raise ValueError("Composed profile metadata differs")
    overlay, excluded = next(iter(composition)) if len(profiles) > 1 else (None, ())
    for manifest in manifests[1:]:
        profile = manifest["id"]
        profile_dir = source / f"{profile}-tmpl"
        if (profile_dir / "overlay").is_dir():
            copy_overlay(profile_dir / "overlay", destination, excluded if overlay else ())
        for fragment in manifest.get("fragments", []):
            fragment_content = (profile_dir / safe_path(fragment["source"])).read_text(
                encoding="utf-8"
            )
            target_name = fragment["target"]
            unity_ignore = profile == "net-unity" and target_name in {".gitignore", ".dockerignore"}
            if unity_ignore and components:
                fragment_content = "\n".join(
                    substitute(fragment_content, {"PRJ_NAME": name}).rstrip("\n")
                    for kind, name in components
                    if kind == profile
                )
            target = destination / safe_path(target_name)
            with target.open("r+", encoding="utf-8", newline="\n") as stream:
                stream.seek(0, os.SEEK_END)
                stream.write(
                    f"\n# Profile overlay: {profile}\n{fragment_content.rstrip(chr(10))}\n"
                )
        for value in manifest.get("removePaths", []):
            path = destination / safe_path(value)
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)
    if overlay:
        copy_overlay(source / safe_path(overlay), destination)
    values = token_values(destination, manifests, project, versions, api_name, worker_name)
    for manifest in manifests:
        tokens = manifest.get("requiredTokens")
        if not isinstance(tokens, list) or any(
            not isinstance(token, str)
            or token not in template_receipt.TOKEN_NAMES
            or token not in values
            for token in tokens
        ):
            raise ValueError(f"Unknown or unavailable requiredTokens in {manifest['id']}")
    compose_fragments(source, destination, manifests, values, components)
    requirements = path_requirements(manifests, values)
    expand_tree(destination, values)
    if profile_ids & {"net-cliapp", "net-desktopapp"}:
        cli_names = [f"{project}.CliApp"] if "net-cliapp" in profile_ids else []
        write_net_coverage_policy(
            destination, cli_names, project, include_axaml="net-desktopapp" in profile_ids
        )
    generation = {
        "mode": "profiles",
        "name": project,
        "profiles": list(profiles),
        "apiappName": api_name,
        "workerappName": worker_name,
        "versions": versions,
    }
    receipt = metadata(
        catalog_version(catalog),
        generation,
        [entry["id"] for entry in manifests],
        requirements=requirements,
    )
    write_manifest(destination, receipt)
    verify_requirements(destination, requirements, prune=True)
    verify_rendered_tokens(destination)
    return receipt


def options_from_make():
    env = os.environ
    options = [
        "--name",
        env.get("TEMPLATE_NAMED_PROJECT", ""),
        "--destination",
        env.get("TEMPLATE_NAMED_DESTINATION", ""),
    ]
    for flag, suffix in zip(
        VERSION_FLAGS.values(),
        ("DOTNET_SDK", "TARGET_FRAMEWORK", "PYTHON_VERSION", "UNITY_VERSION"),
        strict=True,
    ):
        value = env.get(f"TEMPLATE_NAMED_{suffix}")
        if value:
            options.extend((f"--{flag}", value))
    for flag, key in [
        ("catalog-version", "TEMPLATE_CATALOG_VERSION"),
        ("apiapp-name", "TEMPLATE_APIAPP_NAME"),
        ("workerapp-name", "TEMPLATE_WORKERAPP_NAME"),
    ]:
        if env.get(key):
            options.extend((f"--{flag}", env[key]))
    profile = env.get("TEMPLATE_NAMED_PROFILE", "base")
    extra = env.get("TEMPLATE_NAMED_WITH_PROFILES", "")
    components = env.get("TEMPLATE_NAMED_COMPONENTS", "")
    if components:
        if profile != "base" or extra:
            raise ValueError("COMPONENTS excludes PROFILE and WITH_PROFILES")
        for component in components.split(","):
            options.extend(("--component", component))
    else:
        options.extend(("--profile", profile))
        if extra:
            for item in extra.split(","):
                options.extend(("--with-profile", item))
    return options


def main(argv=None):
    import sys

    argv = sys.argv[1:] if argv is None else argv
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", required=True)
    parser.add_argument("--destination", required=True)
    parser.add_argument("--profile")
    parser.add_argument("--with-profile", action="append", default=[])
    parser.add_argument("--component", action="append", default=[])
    parser.add_argument("--apiapp-name")
    parser.add_argument("--workerapp-name")
    parser.add_argument("--catalog-version")
    for key, flag in VERSION_FLAGS.items():
        parser.add_argument(f"--{flag}", dest=key)
    try:
        argv = options_from_make() if argv == ["--from-make"] else argv
        args = parser.parse_args(argv)
        if not args.name or not args.destination:
            raise ValueError("NAME and DESTINATION are required")
        destination = Path(args.destination).absolute()
        overrides = {
            key: getattr(args, key) for key in VERSION_FLAGS if getattr(args, key) is not None
        }
        versions = DEFAULT_VERSIONS | overrides
        if args.component and (
            args.profile or args.with_profile or args.apiapp_name or args.workerapp_name
        ):
            raise ValueError(
                "Named components cannot be combined with profiles or component name overrides"
            )
        components = [tuple(item.split("=", 1)) for item in args.component]
        if any(len(item) != 2 for item in components):
            raise ValueError("Components must have the form PROFILE=NAME")
        if args.catalog_version:
            arguments = ["--name", args.name]
            for key, value in overrides.items():
                arguments.extend((f"--{VERSION_FLAGS[key]}", value))
            for flag, value in (
                ("profile", args.profile),
                ("apiapp-name", args.apiapp_name),
                ("workerapp-name", args.workerapp_name),
            ):
                if value is not None:
                    arguments.extend((f"--{flag}", value))
            for flag, group in (("with-profile", args.with_profile), ("component", args.component)):
                for value in group:
                    arguments.extend((f"--{flag}", value))
            release.generate(args.catalog_version, destination, arguments, named=bool(components))
        elif components:
            named.generate(args.name, components, destination, versions=versions)
        else:
            release.assert_empty(destination)
            destination.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(
                prefix=".template-generate-", dir=destination.parent
            ) as temp:
                staged = Path(temp) / "result"
                build_tree(
                    CATALOG,
                    [args.profile or "base", *args.with_profile],
                    args.name,
                    staged,
                    versions,
                    args.apiapp_name,
                    args.workerapp_name,
                )
                release.publish(staged, destination)
        print(f"Created repository at {destination}")
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as error:
        parser.exit(2, f"{error}\n")


if __name__ == "__main__":
    main()
