# IaC Base Profile

The profile creates `src/modules` and `src/environments` for the IaC tool you choose. `verify` performs an offline template-contract check. `tests` runs any added Python unittest modules or reports a skip when `tests/` contains no test files. The `build` target reports that it is inapplicable.

Before the first apply operation, document the selected tool, its validate and plan commands, secret source, state boundaries, and safe rollback order. Apply must not be the default action and is not added to the Makefile.

The workspace uses the shared `editorconfig.editorconfig` and `redhat.vscode-yaml` recommendations; it does not select an IaC tool or run apply.
