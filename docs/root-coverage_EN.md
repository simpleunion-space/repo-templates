---
layout: default
title: Catalog tooling coverage
lang: en
---

# Catalog tooling coverage

`make -f make/Makefile tests` measures the `repo-template` Python tools with branch-aware coverage and checks independent thresholds: at least 50% of lines and 50% of branches. A missing report, zero measured branches, or invalid counters fails the check.

The measured scope covers Python files under `tools/`, including the catalog builder, generator, and updater. Tests run through `unittest`. The summary appears in the output of `make -f make/Makefile tests`.

`make -f make/Makefile tests` applies the minimum thresholds through the internal `check_root_coverage.py` checker. The summary is part of `reports/tests.md`. Technical data is stored in `reports/logs/coverage.json`.

Release preparation requires a passing test report with numeric line and branch coverage. The successful run records the reports in `builds/release/checks.json`, including the counts of completed and passed Unity Editor tests for `net-unity` and `net-all`. For `tests FULL=1`, the generated projects retain the NUnit XML files.

[Русская версия](root-coverage.md)
