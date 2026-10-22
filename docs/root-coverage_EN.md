---
layout: default
title: Catalog tooling coverage
lang: en
---

# Catalog tooling coverage

`make -f make/Makefile tests` measures the `repo-template` Python tools with branch-aware coverage and checks independent thresholds: at least 50% of lines and 50% of branches. A missing report, zero measured branches, or invalid counters fails the check.

The measured scope is Python files under `tools/`, including the catalog builder, generators, and first-time adoption manifest validator. Tests run through `unittest`; the resulting summary is printed by `make -f make/Makefile tests`.

Bash and PowerShell checks run as separate behavioral and static scenarios. They are not part of the Python coverage percentage and are not claimed as covered by this threshold.

`make -f make/Makefile tests` applies the minimum thresholds through the internal `check_root_coverage.py` checker.

[Русская версия](../root-coverage/)
