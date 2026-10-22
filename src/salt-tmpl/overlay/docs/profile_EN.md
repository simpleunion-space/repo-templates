# Salt Profile


The workspace uses the shared `editorconfig.editorconfig` and `redhat.vscode-yaml` recommendations; it does not run state.apply or salt-lint automatically.
This profile creates `src/states` and `src/pillar` on the IaC base. Add Python unit tests under `tests/`; the `tests` command runs `unittest discover` when test files are present, then salt-lint in Docker. `build` is absent because Salt has no build. Checks do not run state.apply or external operations.
