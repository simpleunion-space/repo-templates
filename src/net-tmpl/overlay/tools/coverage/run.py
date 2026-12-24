"""Collect disjoint Coverlet reports and apply the aggregate coverage gate."""
import argparse
import fnmatch
import glob
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from merge import merge_reports
from gate import GateError, inventory, path_in_root, unity_project_paths


SETTINGS = """<?xml version="1.0" encoding="utf-8"?>
<RunSettings><DataCollectionRunSettings><DataCollectors>
<DataCollector friendlyName="XPlat Code Coverage"><Configuration>
<Format>opencover</Format><IncludeTestAssembly>false</IncludeTestAssembly>
<ExcludeByFile>**/obj/**,**/bin/**</ExcludeByFile>
</Configuration></DataCollector></DataCollectors></DataCollectionRunSettings></RunSettings>
"""


def source_files(root, patterns):
    found = set()
    unity_projects = unity_project_paths(root)
    for pattern in patterns:
        for raw in glob.glob(str(root / pattern), recursive=True):
            path = Path(raw)
            if (
                path.is_file()
                and not {"obj", "bin"}.intersection(path.relative_to(root).parts)
                and not any(path.is_relative_to(project) for project in unity_projects)
            ):
                found.add(path.relative_to(root).as_posix())
    return sorted(found)


def module_contents(directory):
    result = {}
    for dll in directory.rglob("*.dll"):
        pdb = dll.with_suffix(".pdb")
        if not pdb.is_file():
            continue
        result.setdefault(dll.stem, set()).add((dll.read_bytes(), pdb.read_bytes()))
    return result


def assert_test_results(directory, allowed_skips=()):
    results = list(directory.rglob("*.trx"))
    reports = list(directory.rglob("coverage.opencover.xml"))
    if len(results) != 1 or not reports:
        raise ValueError(f"one TRX and an OpenCover report required in {directory}")
    # VSTest can copy an attachment under the TRX In/ tree. Accept only
    # byte-identical copies, never combine distinct reports implicitly.
    if len({path.read_bytes() for path in reports}) != 1:
        raise ValueError(f"distinct reports for one test project: {directory}")
    tree = ET.parse(results[0])
    summaries = [node for node in tree.iter() if node.tag.rsplit("}", 1)[-1] == "ResultSummary"]
    if len(summaries) != 1 or summaries[0].get("outcome", "").casefold() not in {
        "", "completed", "passed",
    }:
        raise ValueError(f"unsuccessful test run summary: {results[0]}")
    counters = [node for node in summaries[0] if node.tag.rsplit("}", 1)[-1] == "Counters"]
    if len(counters) != 1 or int(counters[0].get("total", "0")) <= 0:
        raise ValueError(f"no executed tests: {results[0]}")
    total = int(counters[0].get("total", "0"))
    executed = int(counters[0].get("executed", "0"))
    not_executed = int(counters[0].get("notExecuted", "0"))
    test_results = [
        node for node in tree.iter() if node.tag.rsplit("}", 1)[-1] == "UnitTestResult"
    ]
    if len(test_results) != total:
        raise ValueError(
            f"incomplete test results: {results[0]} has {len(test_results)} results, expected {total}"
        )
    skip_outcomes = {"notexecuted", "skipped", "ignored"}
    outcomes = [node.get("outcome", "").casefold() for node in test_results]
    if invalid := set(outcomes) - {"passed", *skip_outcomes}:
        raise ValueError(f"unsuccessful test outcomes in {results[0]}: {sorted(invalid)}")
    passed = outcomes.count("passed")
    if not passed or int(counters[0].get("passed", str(passed))) != passed:
        raise ValueError(f"no consistent evidence of passing tests: {results[0]}")
    for key in ("failed", "error", "timeout", "aborted"):
        if int(counters[0].get(key, "0")):
            raise ValueError(f"unsuccessful test counters: {results[0]}")
    skipped = [
        node.get("testName", "")
        for node, outcome in zip(test_results, outcomes, strict=True)
        if outcome in skip_outcomes
    ]
    if any(not name for name in skipped):
        raise ValueError(f"skipped-test inventory is incomplete: {results[0]}")
    # Test platforms disagree on the summary `notExecuted` field: some report
    # skipped cases there, while others emit notExecuted=0 and count only actual
    # executions. The per-test TRX inventory is authoritative for skips.
    if not_executed not in {0, len(skipped)} or executed not in {total, passed}:
        raise ValueError(
            f"inconsistent test counters in {results[0]}: total={total}, "
            f"executed={executed}, notExecuted={not_executed}, skipped={len(skipped)}"
        )
    unmatched = [
        name for name in skipped
        if not any(fnmatch.fnmatchcase(name, pattern) for pattern in allowed_skips)
    ]
    if unmatched:
        raise ValueError(f"unapproved skipped tests in {results[0]}: {unmatched}")
    unused_patterns = [
        pattern for pattern in allowed_skips
        if not any(fnmatch.fnmatchcase(name, pattern) for name in skipped)
    ]
    if unused_patterns:
        raise ValueError(f"allowlisted skipped tests were not observed in {results[0]}: {unused_patterns}")
    return reports[0]


def evaluate_test_project(project, configuration, platform):
    """Evaluate MSBuild imports and conditional test metadata in the selected configuration."""
    result = subprocess.run(
        [
            "dotnet", "msbuild", str(project), "-nologo", f"-p:Configuration={configuration}",
            f"-p:Platform={platform}", "-getProperty:IsTestProject", "-getItem:PackageReference",
        ],
        capture_output=True, text=True, encoding="utf-8", check=True,
    )
    try:
        evaluated = json.loads(result.stdout)
        is_test = evaluated["Properties"]["IsTestProject"].strip().casefold()
        packages = evaluated["Items"]["PackageReference"]
        if is_test not in {"", "true", "false"}:
            raise ValueError(f"Invalid evaluated IsTestProject property: {is_test!r}")
        return is_test == "true" or (is_test != "false" and any(
            package["Identity"].casefold() == "microsoft.net.test.sdk" for package in packages
        ))
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        raise ValueError(f"cannot evaluate test project metadata for {project}: {error}") from error


def discover_test_projects(root, solution_projects, selected=None, configuration="Debug"):
    """Identify VSTest projects, including metadata inherited from MSBuild imports."""
    declared = {root / project for project in solution_projects if project.parts[0] == "tests"}
    project_types = {".csproj", ".fsproj", ".vbproj"}
    projects = []
    for project in sorted(
        declared | {
            path for path in (root / "tests").rglob("*.*proj")
            if path.suffix.casefold() in project_types and path.is_file()
            and not ({"obj", "bin"} & set(path.relative_to(root).parts))
        }
    ):
        settings = (selected or {}).get(project, (configuration, "AnyCPU"))
        if evaluate_test_project(project, *settings):
            relative = project.relative_to(root).as_posix()
            if project not in declared:
                raise ValueError(f"Test project is missing from the solution: {relative}")
            if project.suffix.casefold() != ".csproj":
                raise ValueError(f"Unsupported test project for C# coverage: {relative}")
            projects.append(project)
    return projects


def cli_projects(root):
    receipt = json.loads((root / "templates.json").read_text(encoding="utf-8"))
    if not isinstance(receipt, dict) or receipt.get("schemaVersion") != 1:
        raise ValueError("invalid templates.json schema for CLI smoke")
    generation = receipt.get("generation")
    templates = receipt.get("templates")
    if (not isinstance(generation, dict) or not isinstance(templates, list)
            or not all(isinstance(item, dict) for item in templates)):
        raise ValueError("missing CLI selection in templates.json")
    expected = generation.get("name")
    if not isinstance(expected, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]*", expected):
        raise ValueError("invalid project name in templates.json")
    if generation.get("mode") == "profiles":
        profiles = generation.get("profiles")
        if not isinstance(profiles, list) or profiles.count("net-cliapp") > 1:
            raise ValueError("invalid profile selection in templates.json")
        names = [f"{expected}.CliApp"] if "net-cliapp" in profiles else []
    elif generation.get("mode") == "components":
        components = generation.get("components")
        if not isinstance(components, list) or not all(isinstance(item, dict) for item in components):
            raise ValueError("invalid component selection in templates.json")
        names = [item.get("name") for item in components if item.get("profile") == "net-cliapp"]
        if any(
            not isinstance(name, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name)
            for name in names
        ):
            raise ValueError("invalid CLI component name in templates.json")
    else:
        raise ValueError("invalid generation mode in templates.json")
    if (len({name.casefold() for name in names}) != len(names)
            or bool(names) != any(item.get("profile") == "net-cliapp" for item in templates)):
        raise ValueError("inconsistent CLI selection in templates.json")
    projects = []
    for name in names:
        project = root / "src" / name / f"{name}.csproj"
        if not project.is_file() or project.resolve(strict=True) != project:
            raise ValueError(f"required CLI project is missing or redirected: {project}")
        projects.append(project)
    return projects


def configured_cli_projects(root, policy):
    projects = cli_projects(root)
    entries = policy.get("cli_smoke", [])
    if not isinstance(entries, list):
        raise ValueError("cli_smoke in coverage policy must be a list")
    configured = {}
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {"project", "expected"}:
            raise ValueError("each cli_smoke entry requires project and expected")
        path, expected = entry["project"], entry["expected"]
        if (not isinstance(path, str) or path in configured or not isinstance(expected, str)
                or not expected.strip() or "\r" in expected or "\n" in expected):
            raise ValueError(f"invalid or duplicate cli_smoke entry: {entry!r}")
        configured[path] = expected
    required = {project.relative_to(root).as_posix() for project in projects}
    if set(configured) != required:
        raise ValueError(
            "CLI smoke policy differs from templates.json; "
            f"missing={sorted(required - set(configured))}, extra={sorted(set(configured) - required)}"
        )
    return [(project, configured[project.relative_to(root).as_posix()]) for project in projects]


def collect_cli_smoke(root, run_dir, identities, projects, outputs=None):
    smoke = root / "tools/coverage/cli_smoke.py"
    if projects and not smoke.is_file():
        raise ValueError("required CLI smoke collector is missing")
    outputs = outputs or {}
    return [
        collect_cli_project(
            root, run_dir / f"smoke-cli-{index}", identities, smoke, project, expected,
            outputs.get(project) or project.parent / "bin" / "Debug",
        )
        for index, (project, expected) in enumerate(projects)
    ]


def collect_cli_project(root, stage, identities, smoke, project, expected, output):
    before = module_contents(output)
    stage.mkdir()
    env = os.environ.copy()
    env["TEMPLATE_CLI_STAGE"] = str(stage)
    env["TEMPLATE_CLI_OUTPUT"] = str(output)
    subprocess.run(
        [sys.executable, str(smoke), "--project", project.relative_to(root).as_posix(),
         "--expected", expected], cwd=root, env=env, check=True,
    )
    receipt = json.loads((stage / "receipt.json").read_text(encoding="utf-8"))
    report = stage / "coverage.opencover.xml"
    if (receipt.get("project") != project.relative_to(root).as_posix()
            or receipt.get("module") != project.stem or receipt.get("expected") != expected
            or report.read_bytes() != (stage / "verified.opencover.xml").read_bytes()
            or expected not in (stage / "stdout.log").read_text(encoding="utf-8").splitlines()):
        raise ValueError("CLI smoke receipt, output or coverage report is inconsistent")
    target = stage / "runtime" / (project.stem + ".dll")
    marker = json.loads((stage / "target.json").read_text(encoding="utf-8"))
    if (marker.get("assembly") != str(target) or marker.get("pid") != receipt.get("target_pid")
            or not isinstance(marker.get("pid"), int) or marker["pid"] <= 1):
        raise ValueError("CLI smoke process marker is inconsistent")
    built = list(output.rglob(project.stem + ".dll"))
    if len(built) != 1:
        raise ValueError("CLI build output is ambiguous")
    for suffix in (".runtimeconfig.json", ".deps.json"):
        if built[0].with_suffix(suffix).read_bytes() != target.with_suffix(suffix).read_bytes():
            raise ValueError("CLI smoke runtime configuration does not match the build")
    after = module_contents(output)
    modules = receipt.get("modules")
    names = [item.findtext("ModuleName") for item in ET.parse(report).getroot().findall("./Modules/Module")]
    if modules != names or project.stem not in names:
        raise ValueError("CLI smoke module evidence is incomplete")
    for name in names:
        if len(before.get(name, set())) != 1 or before[name] != after.get(name):
            raise ValueError(f"CLI smoke DLL/PDB does not match test build: {name}")
        runtime_module = (target.parent / f"{name}.dll", target.parent / f"{name}.pdb")
        if tuple(path.read_bytes() for path in runtime_module) not in before[name]:
            raise ValueError(f"CLI smoke DLL/PDB does not match test build: {name}")
        identities[(str(report), name)] = next(iter(before[name]))
    return report


def main(solution):
    sys.path.append(str(Path(__file__).resolve().parents[1] / "scripts"))
    from dotnet_solution import project_output, solution_configurations, solution_projects

    root = Path.cwd().resolve()
    configuration = os.environ.get("CONFIG", "Debug")
    if configuration not in {"Debug", "Release"}:
        raise ValueError(f"Unsupported build configuration: {configuration}")
    policy = json.loads((root / "tools/coverage/policy.json").read_text(encoding="utf-8"))
    if not isinstance(policy, dict) or set(policy) - {
        "include", "exclude", "line_min", "branch_min", "allow_skipped_tests", "cli_smoke"
    }:
        raise ValueError("invalid coverage policy")
    cli = configured_cli_projects(root, policy)
    solution_members = solution_projects(solution)
    declared = {root / project for project in solution_members}
    absent = [project.relative_to(root) for project, _ in cli if project not in declared]
    if absent:
        paths = ", ".join(path.as_posix() for path in absent)
        raise ValueError(f"CLI smoke projects are missing from the solution: {paths}")
    selected = {
        root / path: settings
        for path, settings in solution_configurations(solution, solution_members, configuration).items()
    }
    disabled_cli = [project.relative_to(root) for project, _ in cli if project not in selected]
    if disabled_cli:
        paths = ", ".join(path.as_posix() for path in disabled_cli)
        raise ValueError(f"Required CLI smoke projects are disabled in {configuration}: {paths}")
    if solution_members and not selected:
        paths = ", ".join(project.as_posix() for project in solution_members)
        raise ValueError(f"No .NET projects are enabled in {configuration}: {paths}")
    if selected:
        # Test SDK imports are available only after restore. Evaluate the same
        # configuration and platform that the solution uses for each project.
        subprocess.run(["dotnet", "restore", solution, f"-p:Configuration={configuration}"], check=True)
    projects = discover_test_projects(root, solution_members, selected, configuration)
    if not projects:
        if solution_members or source_files(root, ["src/**/*.cs"]):
            raise ValueError(".NET sources exist but no test projects were selected.")
        print("Coverage N/A: the .NET foundation has no .NET sources.")
        return 77
    active_tests = [project for project in projects if project in selected]
    if not active_tests:
        raise ValueError(f"No test projects are enabled in the {configuration} solution configuration.")
    for project, (project_configuration, platform) in selected.items():
        # dotnet format has no --configuration option. MSBuild receives these
        # properties from the process environment when evaluating a project.
        subprocess.run(
            ["dotnet", "format", str(project), "--verify-no-changes", "--no-restore"],
            env={**os.environ, "Configuration": project_configuration, "Platform": platform},
            check=True,
        )
    subprocess.run(
        ["dotnet", "build", solution, "--no-restore", "--configuration", configuration],
        check=True,
    )
    includes = policy.get("include")
    if (
        not isinstance(includes, list)
        or not includes
        or "src/**/*.cs" not in includes
        or len(includes) != len(set(includes))
        or any(not isinstance(pattern, str) or not pattern.startswith("src/**/")
               or Path(pattern).suffix not in {".cs", ".razor", ".cshtml", ".axaml"}
               for pattern in includes)
    ):
        raise ValueError(".NET inventory must include src/**/*.cs and may include Razor or AXAML source globs")
    for pattern in includes:
        path_in_root(root, pattern)
    inventory(root, policy)
    excluded = {path_in_root(root, entry["path"]) for entry in policy.get("exclude", [])}
    sources = source_files(root, includes)
    if not sources:
        raise ValueError("coverage requires sources and test projects")
    project_names = {project.relative_to(root).as_posix() for project in projects}
    allow_skips = {}
    exceptions = policy.get("allow_skipped_tests", [])
    if not isinstance(exceptions, list):
        raise ValueError("allow_skipped_tests must be a list")
    for exception in exceptions:
        if not isinstance(exception, dict) or set(exception) != {"project", "tests", "reason"}:
            raise ValueError("each allow_skipped_tests entry requires project, tests and reason")
        project = path_in_root(root, exception["project"])
        patterns = exception["tests"]
        reason = exception["reason"]
        if (
            project not in project_names
            or not isinstance(patterns, list)
            or not patterns
            or any(not isinstance(pattern, str) or not pattern for pattern in patterns)
            or len(patterns) != len(set(patterns))
            or not isinstance(reason, str)
            or not reason.strip()
            or project in allow_skips
        ):
            raise ValueError(f"invalid or duplicate skipped-test exception: {project}")
        allow_skips[project] = patterns
    scratch = root / ".tmp"
    scratch.mkdir(exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix="coverage-net-", dir=scratch))
    settings = run_dir / "collector.runsettings"
    settings.write_text(SETTINGS, encoding="utf-8")
    reports = []
    identities = {}
    for index, project in enumerate(active_tests):
        output = run_dir / f"test-{index}"
        output.mkdir()
        project_configuration, platform = selected[project]
        binaries = project_output(project, project_configuration, platform)
        before = module_contents(binaries)
        command = ["dotnet", "test", str(project), "--no-build", "--no-restore", "--collect", "XPlat Code Coverage",
                   "--configuration", project_configuration, f"-p:Platform={platform}",
                   "--settings", str(settings), "--results-directory", str(output), "--logger", "trx"]
        print("+", " ".join(command), flush=True)
        subprocess.run(command, check=True)
        report = assert_test_results(
            output,
            allow_skips.get(project.relative_to(root).as_posix(), ()),
        )
        after = module_contents(binaries)
        module_names = [item.findtext("ModuleName") for item in ET.parse(report).getroot().findall("./Modules/Module")]
        for name in module_names:
            if not name or len(before.get(name, set())) != 1 or before.get(name) != after.get(name):
                raise ValueError(f"cannot establish stable DLL/PDB identity for {name} in {project}")
            identities[(str(report), name)] = next(iter(before[name]))
        reports.append(report)
    cli_outputs = {project: project_output(project, *selected[project]) for project, _ in cli}
    reports.extend(collect_cli_smoke(root, run_dir, identities, cli, cli_outputs))
    merged = run_dir / "merged.cobertura.xml"
    merge_reports(reports, sources, merged, identities)
    if excluded:
        tree = ET.parse(merged)
        for group in tree.findall("./packages/package/classes"):
            for item in list(group):
                if path_in_root(root, item.get("filename")) in excluded:
                    group.remove(item)
        filtered = run_dir / "filtered.cobertura.xml"
        tree.write(filtered, encoding="utf-8", xml_declaration=True)
        merged = filtered
    gate_policy = dict(policy)
    gate_policy.pop("allow_skipped_tests", None)
    gate_policy.pop("cli_smoke", None)
    gate_policy["reports"] = [merged.relative_to(root).as_posix()]
    config = run_dir / "gate.json"
    config.write_text(json.dumps(gate_policy, ensure_ascii=False), encoding="utf-8")
    print(f"Coverage evidence: {run_dir}", flush=True)
    subprocess.run([sys.executable, "tools/coverage/gate.py", "--config", config.relative_to(root).as_posix()], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--solution", required=True, help="Restore, format and build this solution before collecting coverage")
    try:
        sys.exit(main(parser.parse_args().solution))
    except (GateError, OSError, ValueError, ET.ParseError, subprocess.CalledProcessError) as exc:
        print(f"coverage collection failed: {exc}", file=sys.stderr)
        sys.exit(1)
