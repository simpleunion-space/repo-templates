---
title: "Updating from local releases"
lang: en
---

# Updating from local releases

The updater uses Python 3.12, Git, and local SemVer tags in the `repo-template` catalog. It runs the Python generator from the selected release. Run these commands from the catalog root.

```sh
make -f make/Makefile update-plan PROJECT=/path/to/project TO=1.1.2
make -f make/Makefile update-apply PROJECT=/path/to/project PLAN=/path/to/plan.json
make -f make/Makefile update-recover PROJECT=/path/to/project
```

Set `PYTHON` to choose the interpreter.

The plan reads `templates.json` and replays the old and target releases from local `v<version>` tags. Use a trusted catalog with immutable tags because the updater executes the tagged generators. If you previewed a template from the working tree, adopt a tagged release before using the updater.

Local tags can reproduce `v1.0.0`–`v1.0.2` and `v1.0.4`–`v1.0.6`. The historical `v1.0.3` tag contains `VERSION=1.0.2`, so the updater rejects it. For a project from that snapshot, use `v1.0.2` as the baseline and check the structure before [adopting the release](template-adoption_EN.md). Version `v1.1.0` and later also require a local tag and a matching `VERSION`.

Starting with `1.1.0`, `generation` stores the options that apply to the selected profiles. For example, `base` records the generation mode, name, and selected profiles. The `1.1.0` updater reads older schema-v1 receipts and lists the discarded options in the plan. `update-apply` updates the receipt alongside the managed files. Use the `1.1.0` updater or later with the compact receipt.

The effective SDK, Python, Unity and component name settings come from the original `templates.json`. A catalog update retains those settings. If a target release no longer supports a previously accepted value, plan a separate project migration and adopt a compatible baseline first.

The plan writes `plan.json` to `.tmp/template-update/<run>/` and a Markdown report to `reports/template-update/<run>/report.md`. The JSON records the versions, the operations, and the affected files' contents before and after the update. Keep this file local. Run `update-plan` again for plans in the previous format.

`managedPaths` limits which files the updater can write. Entries are relative to the repository root, are case-insensitively unique, and address regular files or their future locations. Local settings, secrets, and generated output directories are excluded. Prepare any path required by the target release outside that list beforehand. Apply requires a clean working tree, rebuilds the plan under a lock, and compares the operations and file contents with the saved plan. When they match, it updates the template versions and `contract.pathRequirements` along with the files. The resulting changes stay in your working tree for review. Use a local filesystem and stop other processes that modify the project tree.

Git must ignore the project's `.tmp/` and `reports/` output paths. The `/.tmp/` and `/reports/` rules in the root `.gitignore` usually suffice. The updater checks the actual output paths before planning or applying changes. It exits before creating any files or reports if an ignore rule is missing.

A case-only file rename uses a temporary path in the same directory. The plan reports any conflicting names. Case-only directory renames require a manual migration.

After an interruption, run `update-recover`. A journal in the Git directory stores old and new file contents, POSIX permissions, started operations, and the filesystem identities of temporary files and directories. Rollback affects started actions and removes confirmed temporary files and empty directories. Unconfirmed temporary files, including those from previous updater versions, remain available for manual review. Recovery stops if it encounters an unrecorded file change, preserving that edit. An unfinished operation blocks another apply. The updater lock prevents concurrent runs. Symlinks and junctions in affected paths are rejected. If recovery completes and the report cannot be written, the console gives the result. Recovery covers an interrupted process. Network filesystems and power-loss durability have not been verified.
