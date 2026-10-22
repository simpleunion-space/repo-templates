#!/usr/bin/env python3
"""Fail-closed aggregate line and branch gate for disjoint Cobertura reports."""
import argparse
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import glob
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET


class GateError(Exception):
    pass


@dataclass(frozen=True)
class Counts:
    lines_hit: int = 0
    lines: int = 0
    branches_hit: int = 0
    branches: int = 0

    def __add__(self, other):
        return Counts(self.lines_hit + other.lines_hit, self.lines + other.lines,
                      self.branches_hit + other.branches_hit, self.branches + other.branches)


def path_in_root(root, name):
    if not isinstance(name, str) or not name or "\\" in name:
        raise GateError(f"invalid project-relative path: {name!r}")
    path = Path(name)
    if path.is_absolute() or re.match(r"^[A-Za-z]:", name) or ".." in path.parts:
        raise GateError(f"invalid project-relative path: {name!r}")
    resolved = (root / path).resolve()
    if not resolved.is_relative_to(root):
        raise GateError(f"path escapes project root: {name}")
    return resolved.relative_to(root).as_posix()


def threshold(value, name):
    if isinstance(value, bool):
        raise GateError(f"{name} must be between 50 and 100")
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise GateError(f"{name} must be between 50 and 100") from None
    if not number.is_finite() or not Decimal(50) <= number <= Decimal(100):
        raise GateError(f"{name} must be between 50 and 100")
    return number


def inventory(root, config):
    patterns = config.get("include")
    exclusions = config.get("exclude", [])
    if not isinstance(patterns, list) or not patterns or not isinstance(exclusions, list):
        raise GateError("include must be a nonempty list; exclude must be a list")
    found = set()
    for pattern in patterns:
        path_in_root(root, pattern)
        matches = [Path(p) for p in glob.glob(str(root / pattern), recursive=True)]
        files = [p for p in matches if p.is_file()]
        if not files:
            raise GateError(f"include matches no files: {pattern}")
        for file in files:
            found.add(path_in_root(root, file.relative_to(root).as_posix()))
    excluded = set()
    for entry in exclusions:
        if not isinstance(entry, dict) or set(entry) != {"path", "reason"}:
            raise GateError("each exclusion must contain only path and reason")
        reason = entry["reason"]
        if not isinstance(reason, str) or not reason.strip():
            raise GateError("each exclusion requires a nonempty reason")
        name = path_in_root(root, entry["path"])
        if name not in found or name in excluded:
            raise GateError(f"excluded file is absent from include or duplicated: {name}")
        excluded.add(name)
    result = found - excluded
    if not result:
        raise GateError("no measurable source files remain")
    return result


def parse_report(root, report, source_prefix=""):
    name = path_in_root(root, report)
    if source_prefix:
        source_prefix = path_in_root(root, source_prefix)
    try:
        data = (root / name).read_bytes()
        if len(data) > 64 * 1024 * 1024:
            raise GateError(f"Cobertura report exceeds 64 MiB: {name}")
        document = data.decode("utf-8-sig")
        if "<!DOCTYPE" in document.upper() or "<!ENTITY" in document.upper():
            raise GateError(f"DTD/entity declarations are forbidden: {name}")
        tree = ET.fromstring(document)
    except (OSError, ET.ParseError, UnicodeError) as exc:
        raise GateError(f"cannot read Cobertura report {name}: {exc}") from exc
    if tree.tag != "coverage":
        raise GateError(f"not a Cobertura report: {name}")
    result = {}
    for element in tree.findall("./packages/package/classes/class"):
        raw_name = element.get("filename")
        # Validate before joining so an absolute report path cannot override the prefix.
        path_in_root(root, raw_name)
        filename = path_in_root(root, f"{source_prefix}/{raw_name}" if source_prefix else raw_name)
        if filename in result:
            raise GateError(f"duplicate file in report {name}: {filename}; merge at the collector")
        lines = element.findall("./lines/line")
        seen = set()
        count = Counts()
        for line in lines:
            try:
                number = int(line.attrib["number"])
                hits = int(line.attrib["hits"])
                if number <= 0 or hits < 0 or number in seen:
                    raise ValueError()
                seen.add(number)
                flag = line.get("branch", "false").lower()
                if flag not in ("true", "false"):
                    raise ValueError()
                hit_branches = total_branches = 0
                if flag == "true":
                    value = line.get("condition-coverage", "")
                    match = re.fullmatch(r"\s*\d+(?:\.\d+)?%\s*\(\s*(\d+)\s*/\s*(\d+)\s*\)\s*", value)
                    if not match:
                        raise ValueError()
                    hit_branches, total_branches = map(int, match.groups())
                    if total_branches <= 0 or hit_branches > total_branches or (hits == 0 and hit_branches > 0):
                        raise ValueError()
                count += Counts(int(hits > 0), 1, hit_branches, total_branches)
            except (KeyError, ValueError):
                raise GateError(f"invalid or ambiguous line/branch data in {name}: {filename}") from None
        result[filename] = count
    if not result:
        raise GateError(f"report has no class coverage: {name}")
    return result


def evaluate(root, config):
    if not isinstance(config, dict):
        raise GateError("configuration must be an object")
    unknown = set(config) - {"include", "exclude", "reports", "line_min", "branch_min", "branch_evidence"}
    if unknown:
        raise GateError(f"unknown configuration fields: {', '.join(sorted(unknown))}")
    line_min = threshold(config.get("line_min", 50), "line_min")
    branch_min = threshold(config.get("branch_min", 50), "branch_min")
    expected = inventory(root, config)
    reports = config.get("reports")
    if not isinstance(reports, list) or not reports:
        raise GateError("reports must be a nonempty list")
    files = {}
    seen_reports = set()
    for report in reports:
        if isinstance(report, str):
            report, prefix = report, ""
        elif isinstance(report, dict) and set(report) == {"path", "source_prefix"}:
            report, prefix = report["path"], report["source_prefix"]
            if not isinstance(prefix, str):
                raise GateError("source_prefix must be a string")
        else:
            raise GateError("each report must be a path or contain path and source_prefix")
        canonical = path_in_root(root, report)
        if canonical in seen_reports:
            raise GateError(f"duplicate report: {canonical}")
        seen_reports.add(canonical)
        data = parse_report(root, canonical, prefix)
        overlap = set(files) & set(data)
        if overlap:
            raise GateError(f"source files appear in multiple reports: {', '.join(sorted(overlap))}; merge at the collector")
        files.update(data)
    missing, extra = expected - files.keys(), files.keys() - expected
    if missing or extra:
        raise GateError(f"coverage scope differs from inventory; missing={sorted(missing)}, extra={sorted(extra)}")
    total = Counts()
    for count in files.values():
        total += count
    evidence_path = config.get("branch_evidence")
    if not isinstance(evidence_path, str):
        raise GateError("branch measurement evidence is required")
    try:
        evidence = json.loads((root / path_in_root(root, evidence_path)).read_text(encoding="utf-8"))
        if evidence.get("meta", {}).get("branch_coverage") is not True:
            raise GateError("collector did not confirm branch measurement")
        summaries = evidence.get("files")
        if not isinstance(summaries, dict):
            raise GateError("collector evidence has no file summaries")
        by_file = {}
        for raw_name, entry in summaries.items():
            name = path_in_root(root, raw_name.replace("\\", "/"))
            if name in by_file or not isinstance(entry, dict) or not isinstance(entry.get("summary"), dict):
                raise GateError(f"invalid collector file summary: {name}")
            by_file[name] = entry
        if set(by_file) != set(files):
            raise GateError("collector JSON and XML source inventories differ")
        for name, counts in files.items():
            entry = by_file[name]
            summary = entry["summary"]
            if not isinstance(entry.get("excluded_lines"), list) or entry["excluded_lines"]:
                raise GateError(f"collector excluded source lines: {name}; justify exclusions explicitly")
            observed = (summary.get("covered_lines"), summary.get("num_statements"),
                        summary.get("covered_branches"), summary.get("num_branches"))
            if observed != (counts.lines_hit, counts.lines, counts.branches_hit, counts.branches):
                raise GateError(f"collector JSON and XML counts differ: {name}")
    except (OSError, ValueError, TypeError) as exc:
        raise GateError(f"invalid branch measurement evidence: {exc}") from exc
    passed = ((total.lines == 0 or Decimal(100) * total.lines_hit >= line_min * total.lines) and
              (total.branches == 0 or Decimal(100) * total.branches_hit >= branch_min * total.branches))
    return files, total, line_min, branch_min, passed


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--config", required=True, help="JSON configuration, relative to project root")
    args = parser.parse_args(argv)
    try:
        root = args.root.resolve(strict=True)
        config_path = path_in_root(root, args.config)
        config = json.loads((root / config_path).read_text(encoding="utf-8"))
        files, total, line_min, branch_min, passed = evaluate(root, config)
        for name, count in sorted(files.items()):
            print(f"{name}: lines {count.lines_hit}/{count.lines}, branches {count.branches_hit}/{count.branches}")
        branch_summary = (f"{total.branches_hit}/{total.branches} ({100 * total.branches_hit / total.branches:.2f}%, minimum {branch_min}%)"
                          if total.branches else "0/0 (N/A: collector confirmed no measurable branches)")
        line_summary = (f"{total.lines_hit}/{total.lines} ({100 * total.lines_hit / total.lines:.2f}%, minimum {line_min}%)"
                        if total.lines else "0/0 (N/A: collector found no measurable lines)")
        print(f"TOTAL: lines {line_summary}, branches {branch_summary}")
        print("PASS" if passed else "FAIL: coverage below threshold")
        return 0 if passed else 1
    except (GateError, OSError, ValueError, TypeError) as exc:
        print(f"coverage gate error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
