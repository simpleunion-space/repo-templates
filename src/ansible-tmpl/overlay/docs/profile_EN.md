# Ansible Profile


The workspace recommends `redhat.ansible` in addition to the shared recommendations; this does not run a playbook or ansible-lint automatically.
This profile creates `src/playbooks`, `src/roles`, and `src/inventories` on the IaC base. Remove each `.gitkeep` after adding files to its directory. The `docs/` directory is required. The `tests` command discovers Python unittest modules in nested `tests/` directories and checks YAML with a pinned `ansible-lint --offline` in Docker. Each discovered test module must contain at least one passing test. Modules with no collected cases or only skipped or expected-failure results fail the check. When both test files and YAML are absent, it reports `SKIP`. The `build` target reports that it is inapplicable.

See the [Local VM contract](local-vm-contract_EN.md).
