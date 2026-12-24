# Salt Profile


The workspace uses the shared `editorconfig.editorconfig` and `redhat.vscode-yaml` recommendations; it does not run state.apply or salt-lint automatically.
This profile creates `src/states` and `src/pillar` on the IaC base. Remove each `.gitkeep` after adding files to its directory. The `tests` command discovers Python unittest modules in nested `tests/` directories and checks `.sls` under `src/states` and `src/pillar` with salt-lint in Docker. Each discovered test module must contain at least one passing test. Modules with no collected cases or only skipped or expected-failure results fail the check. When both test files and `.sls` files are absent, it reports `SKIP`. The `build` target reports that it is inapplicable.
