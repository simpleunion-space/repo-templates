"""Run the built CLI under Coverlet; reject missing or incomplete evidence."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET


def module_contents(directory):
    result = {}
    for dll in directory.glob("*.dll"):
        pdb = dll.with_suffix(".pdb")
        if pdb.is_file():
            result[dll.stem] = (dll.read_bytes(), pdb.read_bytes())
    return result


def runtime_settings(dll):
    return tuple(dll.with_suffix(suffix).read_bytes() for suffix in (".runtimeconfig.json", ".deps.json"))


def checked_path(root, text):
    path = (root / text).resolve(strict=True)
    if not path.is_relative_to(root):
        raise ValueError(f"path outside project: {text}")
    return path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True)
    parser.add_argument("--expected", required=True)
    args = parser.parse_args()
    root = Path.cwd().resolve()
    if not args.expected or "\n" in args.expected or "\r" in args.expected:
        raise ValueError("invalid expected smoke output")
    stage = checked_path(root, os.environ.get("TEMPLATE_CLI_STAGE", ""))
    if not stage.is_relative_to(root / ".tmp") or any(stage.iterdir()):
        raise ValueError("CLI stage must be a new empty directory under .tmp")
    project = checked_path(root, args.project)
    if (not project.is_file() or project.suffix != ".csproj"
            or len(project.relative_to(root).parts) != 3 or project.parent.parent != root / "src"
            or project.stem != project.parent.name):
        raise ValueError("unexpected CLI project")
    name = project.stem
    output = checked_path(root, os.environ.get("TEMPLATE_CLI_OUTPUT") or project.parent / "bin" / "Debug")
    candidates = sorted(output.rglob(name + ".dll"))
    candidates = [path for path in candidates if path.with_suffix(".pdb").is_file()
                  and path.with_suffix(".runtimeconfig.json").is_file()
                  and path.with_suffix(".deps.json").is_file()]
    if len(candidates) != 1:
        raise ValueError(f"expected exactly one built CLI DLL/PDB/runtime: {candidates}")
    source = candidates[0].resolve(strict=True)
    if not source.is_relative_to(root):
        raise ValueError("CLI build is outside the project")
    settings_before = runtime_settings(source)
    modules_before = module_contents(source.parent)
    runtime = stage / "runtime"
    shutil.copytree(source.parent, runtime)
    target = runtime / source.name
    if runtime_settings(target) != settings_before:
        raise ValueError("copied CLI runtime configuration differs from the build")
    if module_contents(runtime) != modules_before:
        raise ValueError("copied runtime modules differ from the build")
    coverlet = os.environ.get("TEMPLATE_COVERLET", "/opt/coverage-tools/coverlet")
    if not Path(coverlet).is_file() or not os.access(coverlet, os.X_OK):
        raise ValueError(f"Coverlet Console is unavailable: {coverlet}")
    dotnet = shutil.which("dotnet")
    if not dotnet:
        raise ValueError("dotnet is unavailable")
    report = stage / "coverage.opencover.xml"
    env = os.environ.copy()
    env.update(TEMPLATE_CLI_STAGE=str(stage), TEMPLATE_CLI_DLL=str(target),
               TEMPLATE_CLI_DOTNET=str(Path(dotnet).resolve()), DOTNET_ROLL_FORWARD="Major")
    command = [coverlet, str(target), "--target", sys.executable, "--targetargs",
               "tools/coverage/cli_target.py", "--format", "opencover", "--output", str(report),
               "--include-test-assembly"]
    print("+", " ".join(command), flush=True)
    result = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=120)
    (stage / "stdout.log").write_text(result.stdout, encoding="utf-8")
    (stage / "stderr.log").write_text(result.stderr, encoding="utf-8")
    print(result.stdout, end="", flush=True)
    print(result.stderr, end="", file=sys.stderr, flush=True)
    if result.returncode != 0 or args.expected not in result.stdout.splitlines():
        raise ValueError(f"instrumented CLI failed or output did not match (exit {result.returncode})")
    marker = json.loads((stage / "target.json").read_text(encoding="utf-8"))
    if (not isinstance(marker.get("pid"), int) or marker["pid"] <= 1 or marker.get("assembly") != str(target)
            or marker.get("dotnet") != str(Path(dotnet).resolve())):
        raise ValueError("instrumented CLI launch was not confirmed")
    if not report.is_file() or not report.stat().st_size or ET.parse(report).getroot().tag != "CoverageSession":
        raise ValueError("CLI coverage report is missing or invalid")
    report_modules = ET.parse(report).getroot().findall("./Modules/Module")
    names = [element.findtext("ModuleName") for element in report_modules]
    if (name not in names or len(set(names)) != len(names)
            or any(module not in modules_before for module in names)):
        raise ValueError("CLI coverage modules do not match the copied DLL/PDB set")
    own_module = report_modules[names.index(name)]
    if not any(int(point.get("vc", "0")) > 0 for point in own_module.iter("SequencePoint")):
        raise ValueError("CLI coverage report has no visited CLI sequence points")
    if module_contents(source.parent) != modules_before or module_contents(runtime) != modules_before:
        raise ValueError("CLI runtime DLL/PDB changed during the smoke test")
    if runtime_settings(source) != settings_before or runtime_settings(target) != settings_before:
        raise ValueError("CLI runtime configuration changed during the smoke test")
    shutil.copyfile(report, stage / "verified.opencover.xml")
    receipt = {"project": project.relative_to(root).as_posix(), "module": name,
               "target_pid": marker["pid"], "expected": args.expected, "modules": names}
    (stage / "receipt.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, ValueError, ET.ParseError, subprocess.TimeoutExpired) as exc:
        print(f"CLI smoke coverage failed: {exc}", file=sys.stderr)
        sys.exit(1)
