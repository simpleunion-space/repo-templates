# Salt Profile


The workspace uses the shared `editorconfig.editorconfig` and `redhat.vscode-yaml` recommendations; it does not run state.apply or salt-lint automatically.
This profile creates `src/states` and `src/pillar` on the IaC base; `tests` deliberately contains only `.gitkeep`. `build` is absent because Salt has no build. `verify` checks the template contract, while `tests` runs salt-lint in Docker and does not run state.apply or external operations.
