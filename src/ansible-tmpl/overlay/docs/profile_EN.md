# Ansible Profile


The workspace recommends `redhat.ansible` in addition to the shared recommendations; this does not run a playbook or ansible-lint automatically.
This profile creates `src/playbooks`, `src/roles`, and `src/inventories` on the IaC base. Add Python unit tests under `tests/`. The `tests` command runs `unittest discover` when test files exist, then runs a pinned ansible-lint version in Docker. The `build` target reports that it is inapplicable. The manifest declares the required paths. Checks are limited to local tests and linting.

See the [Local VM contract](local-vm-contract_EN.md).
