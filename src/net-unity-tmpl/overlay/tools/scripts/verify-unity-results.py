"""Fail closed unless Unity emitted a complete, successful NUnit test run."""

import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def verify(path):
    try:
        root = ET.parse(path).getroot()
        counts = {
            name: int(root.attrib[name])
            for name in ("total", "passed", "failed", "skipped", "inconclusive")
        }
    except (OSError, ET.ParseError, KeyError, ValueError) as error:
        raise ValueError(f"Invalid or missing Unity test results: {error}") from error
    cases = root.findall(".//test-case")
    if (
        root.tag != "test-run"
        or root.get("result") != "Passed"
        or counts["total"] <= 0
        or counts["passed"] != counts["total"]
        or any(counts[name] != 0 for name in ("failed", "skipped", "inconclusive"))
        or len(cases) != counts["total"]
        or any(case.get("result") != "Passed" for case in cases)
    ):
        raise ValueError("Unity test run is incomplete or not fully successful")
    print(f"Unity tests passed: {counts['passed']}")


if __name__ == "__main__":
    try:
        verify(Path(sys.argv[1]))
    except (IndexError, ValueError) as error:
        print(error, file=sys.stderr)
        sys.exit(1)
