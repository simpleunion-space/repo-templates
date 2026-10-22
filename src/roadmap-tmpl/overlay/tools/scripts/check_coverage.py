"""Validate the Roadmap link checker's coverage report and both 50% thresholds."""

import argparse
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    try:
        data = json.loads(args.report.read_text(encoding="utf-8"))
        files = data["files"]
        target = "tools/scripts/check-roadmap.py"
        if set(files) != {target}:
            raise ValueError(f"expected exactly {target} in the report")
        summary = files[target]["summary"]
        for label, covered_key, total_key in (
            ("lines", "covered_lines", "num_statements"),
            ("branches", "covered_branches", "num_branches"),
        ):
            covered, total = summary[covered_key], summary[total_key]
            if (
                type(covered) is not int
                or type(total) is not int
                or total <= 0
                or not 0 <= covered <= total
            ):
                raise ValueError(f"invalid {label} counters")
            print(f"{label}: {covered}/{total} ({covered / total:.2%}); minimum 50%")
            if covered * 2 < total:
                raise ValueError(f"{label} coverage below 50%")
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise SystemExit(f"Coverage gate failed: {error}") from error


if __name__ == "__main__":
    main()
