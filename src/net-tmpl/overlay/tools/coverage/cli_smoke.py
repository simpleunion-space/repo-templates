"""Run the built CLI under Coverlet; reject missing or incomplete evidence."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def module_fingerprints(directory):
    result = {}
    for dll in directory.glob("*.dll"):
        pdb = dll.with_suffix(".pdb")
        if pdb.is_file():
            result[dll.stem] = [digest(dll), digest(pdb)]
    return result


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
    candidates = sorted((project.parent / "bin" / "Debug").rglob(name + ".dll"))
    candidates = [path for path in candidates if path.with_suffix(".pdb").is_file()
                  and path.with_suffix(".runtimeconfig.json").is_file()
                  and path.with_suffix(".deps.json").is_file()]
    if len(candidates) != 1:
        raise ValueError(f"expected exactly one built CLI DLL/PDB/runtime: {candidates}")
    source = candidates[0].resolve(strict=True)
    if not source.is_relative_to(root):
        raise ValueError("CLI build is outside the project")
    baseline = {"dll": digest(source), "pdb": digest(source.with_suffix(".pdb")),
                "runtimeconfig": digest(source.with_suffix(".runtimeconfig.json")),
                "deps": digest(source.with_suffix(".deps.json"))}
    modules_before = module_fingerprints(source.parent)
    runtime = stage / "runtime"
    shutil.copytree(source.parent, runtime)
    target = runtime / source.name
    if digest(target) != baseline["dll"] or digest(target.with_suffix(".pdb")) != baseline["pdb"]:
        raise ValueError("copied CLI DLL/PDB differs from the build")
    if (digest(target.with_suffix(".runtimeconfig.json")) != baseline["runtimeconfig"]
            or digest(target.with_suffix(".deps.json")) != baseline["deps"]):
        raise ValueError("copied CLI runtime configuration differs from the build")
    if module_fingerprints(runtime) != modules_before:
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
    if (digest(source) != baseline["dll"] or digest(source.with_suffix(".pdb")) != baseline["pdb"]
            or digest(target) != baseline["dll"] or digest(target.with_suffix(".pdb")) != baseline["pdb"]):
        raise ValueError("CLI DLL/PDB changed or Coverlet did not restore them")
    if module_fingerprints(source.parent) != modules_before or module_fingerprints(runtime) != modules_before:
        raise ValueError("CLI runtime DLL/PDB changed during the smoke test")
    for suffix, key in ((".runtimeconfig.json", "runtimeconfig"), (".deps.json", "deps")):
        if digest(source.with_suffix(suffix)) != baseline[key] or digest(target.with_suffix(suffix)) != baseline[key]:
            raise ValueError("CLI runtime configuration changed during the smoke test")
    receipt = {"project": project.relative_to(root).as_posix(), "module": name,
               "dll_sha256": baseline["dll"], "pdb_sha256": baseline["pdb"],
               "runtimeconfig_sha256": baseline["runtimeconfig"], "deps_sha256": baseline["deps"],
               "target_pid": marker["pid"], "report_sha256": digest(report), "expected": args.expected,
               "modules": {module: modules_before[module] for module in names}}
    (stage / "receipt.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, ValueError, ET.ParseError, subprocess.TimeoutExpired) as exc:
        print(f"CLI smoke coverage failed: {exc}", file=sys.stderr)
        sys.exit(1)
