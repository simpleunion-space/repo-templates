#!/usr/bin/env python3
"""Enforce separate line and branch coverage for repo-template Python tooling."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def _count(totals: dict[str, Any], key: str) -> int:
    value = totals.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"coverage JSON has an invalid {key}")
    return value


def coverage_percentages(report: dict[str, Any]) -> tuple[float, float]:
    totals = report.get("totals")
    if not isinstance(totals, dict):
        raise TypeError("coverage JSON is missing totals")

    covered_lines = _count(totals, "covered_lines")
    total_lines = _count(totals, "num_statements")
    covered_branches = _count(totals, "covered_branches")
    total_branches = _count(totals, "num_branches")
    if total_lines == 0:
        raise ValueError("coverage JSON contains no measurable source lines")
    if total_branches == 0:
        raise ValueError("coverage JSON contains no branch coverage evidence")
    if covered_lines > total_lines or covered_branches > total_branches:
        raise ValueError("coverage JSON contains inconsistent covered counts")

    return (100 * covered_lines / total_lines, 100 * covered_branches / total_branches)


def check_coverage(report: dict[str, Any], min_lines: float, min_branches: float) -> str:
    if not 0 <= min_lines <= 100 or not 0 <= min_branches <= 100:
        raise ValueError("coverage thresholds must be between 0 and 100")
    line_percent, branch_percent = coverage_percentages(report)
    summary = (
        f"repo-template Python coverage: lines {line_percent:.2f}%, branches {branch_percent:.2f}%"
    )
    if line_percent < min_lines or branch_percent < min_branches:
        raise ValueError(
            f"{summary}; required lines {min_lines:.2f}% and branches {min_branches:.2f}%"
        )
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--min-lines", type=float, default=50)
    parser.add_argument("--min-branches", type=float, default=50)
    args = parser.parse_args(argv)
    try:
        report = json.loads(args.report.read_text(encoding="utf-8"))
        if not isinstance(report, dict):
            raise TypeError("coverage JSON root must be an object")
        print(check_coverage(report, args.min_lines, args.min_branches))
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError, ValueError) as exc:
        print(f"Coverage gate failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
