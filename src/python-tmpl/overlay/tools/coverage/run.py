"""Run pytest with branch coverage and fail closed on incomplete collection."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from gate import GateError, inventory, path_in_root


def run(args, env):
    print("+", " ".join(args), flush=True)
    subprocess.run(args, check=True, env=env)


def filter_reports(root, xml, evidence, excluded, destination):
    """Keep raw reports and write filtered copies only for reviewed exclusions."""
    tree = ET.parse(xml)
    for group in tree.findall("./packages/package/classes"):
        for item in list(group):
            name = path_in_root(root, "src/" + item.get("filename", ""))
            if name in excluded:
                group.remove(item)
    filtered_xml = destination / "filtered.xml"
    tree.write(filtered_xml, encoding="utf-8", xml_declaration=True)
    data = json.loads(evidence.read_text(encoding="utf-8"))
    data["files"] = {key: value for key, value in data["files"].items()
                     if path_in_root(root, key.replace("\\", "/")) not in excluded}
    filtered_json = destination / "filtered.json"
    filtered_json.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return filtered_xml, filtered_json


def main():
    root = Path.cwd().resolve()
    policy = json.loads((root / "tools/coverage/policy.json").read_text(encoding="utf-8"))
    if not isinstance(policy, dict) or set(policy) - {"include", "exclude", "line_min", "branch_min"}:
        raise ValueError("invalid coverage policy")
    if policy.get("include") != ["src/**/*.py"]:
        raise ValueError("Python inventory must include all src/**/*.py files")
    inventory(root, policy)
    excluded = {path_in_root(root, entry["path"]) for entry in policy.get("exclude", [])}
    scratch = root / ".tmp"
    scratch.mkdir(exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix="coverage-python-", dir=scratch))
    env = os.environ.copy()
    env["COVERAGE_FILE"] = str(run_dir / ".coverage")
    env["COVERAGE_RCFILE"] = str(root / "tools/coverage/.coveragerc")
    python = sys.executable
    run([python, "-m", "coverage", "run", "-m", "pytest", "-p", "no:cacheprovider",
         "-p", "tools.coverage.pytest_plugin", "--basetemp", str(run_dir / "pytest"), "tests"], env)
    run([python, "-m", "coverage", "combine", str(run_dir)], env)
    xml = run_dir / "coverage.xml"
    evidence = run_dir / "coverage.json"
    run([python, "-m", "coverage", "xml", "-o", str(xml)], env)
    run([python, "-m", "coverage", "json", "-o", str(evidence)], env)
    if excluded:
        xml, evidence = filter_reports(root, xml, evidence, excluded, run_dir)
    policy["reports"] = [{"path": xml.relative_to(root).as_posix(), "source_prefix": "src"}]
    policy["branch_evidence"] = evidence.relative_to(root).as_posix()
    config = run_dir / "gate.json"
    config.write_text(json.dumps(policy, ensure_ascii=False), encoding="utf-8")
    print(f"Coverage evidence: {run_dir}", flush=True)
    run([python, "tools/coverage/gate.py", "--config", config.relative_to(root).as_posix()], env)


if __name__ == "__main__":
    try:
        main()
    except (GateError, OSError, ValueError, ET.ParseError, subprocess.CalledProcessError) as exc:
        print(f"coverage collection failed: {exc}", file=sys.stderr)
        sys.exit(1)
