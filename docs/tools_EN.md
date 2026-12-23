---
title: "Python tools"
lang: en
---

# Python tools

Run public commands with `make -f make/Makefile <target>` from the repository root. Make, Compose, and tests invoke the Python tools.

## Catalog

| Path | Purpose |
| --- | --- |
| `tools/generators/generate_repository.py` | Composes, checks, and publishes generated repositories. |
| `tools/generators/manifest.py` | Validates the version and recipe and writes `templates.json`. |
| `tools/generators/named.py` | Composes named components and maps checks to their final paths. |
| `tools/generators/release.py` | Replays a local SemVer tag using the generator from that tag. |
| `tools/generators/update_repository.py` | Plans and applies a release update and recovers interrupted operations. |
| `tools/build_catalog.py` | Creates the deterministic archive of Git-tracked files and the catalog version manifest. |
| `tools/scripts/build.py` | Selects archive inputs on the host and builds the catalog archive and Jekyll site in Compose. |
| `tools/scripts/build_output.py` | Publishes staged build outputs and recovers after an interruption. Used by the catalog and its profiles. |
| `tools/scripts/verify_template.py` | Checks base layout rules and unresolved tokens. |
| `tools/scripts/verify.py` | Checks catalog files after base verification. |
| `tools/scripts/tests.py` | Runs unittest, coverage, Ruff, and yamllint. |
| `tools/scripts/profile_matrix.py` | Runs the full local profile matrix and writes a summary report. |
| `tools/scripts/ci_checks.py` | Runs the additional local component, native portability, and runtime checks before release. |
| `tools/scripts/check_root_coverage.py` | Checks Python coverage thresholds for the catalog. |
| `tools/scripts/run_compose.py` | Runs Compose and profile-specific host tasks and writes a shared Markdown report. |
| `tools/scripts/release_workflow.py` | Prepares and stores reviewed TAR.GZ and ZIP sets, recovers interrupted preparation, and coordinates publication. |
| `tools/scripts/release_publish.py` | Inspects both hosts before mutation, uploads missing archives, verifies attachments, and resumes publication. |
| `tools/scripts/release_config.py` | Validates Git remotes, resolves HTTPS URLs for tag reads, and reads REST API tokens. |
| `tools/scripts/release_pages.py` | Validates the required bilingual pages, links, anchors, assets, and changelog versions during release preparation. |
| `tests/prepare_cli_offline_image.py` | Builds a .NET image with Coverlet from a local package. |
| `tests/cli_smoke_e2e.py` | Exercises the generated .NET CLI and its coverage in Docker. |

Automated checks under `tests/`:

| Files | Purpose |
| --- | --- |
| `test_templates.py`, `test_generator_paths.py` | Cover layouts, combinations, the contract, and safe paths. |
| `test_contract_rename.py`, `test_base_build_ignore.py` | Cover token names and Git ignore rules for generated outputs. |
| `test_make_portable.py`, `test_named_entrypoints.py` | Cover Make, argument handling, and the choice of Compose files and services. |
| `test_named_generator.py`, `test_named_dotnet.py`, `test_named_python.py`, `test_named_unity.py` | Cover named generation generally and for .NET, Python, and Unity. |
| `test_versioned_update.py` | Covers SemVer updates and recovery after interruptions. |
| `test_build_catalog.py`, `test_root_coverage.py` | Cover reproducible archives and coverage thresholds. |
| `test_cli_smoke_coverage.py`, `test_coverage_integration.py` | Cover CLI instrumentation and complete .NET and Python coverage. |
| `test_roadmap_contract.py`, `test_ansible_local_vm_contract.py` | Cover Roadmap and Local VM documentation contracts. |
| `test_release_workflow.py` | Covers tags, ZIP and TAR.GZ equivalence, supplementing prepared releases, conflicts, and interrupted uploads. |
| `test_release_pages.py` | Tests the locally built site's inventory, languages, and changelog versions using fixtures. |

## Generated repositories

Names without a directory are relative to `tools/scripts/`. Child profiles inherit the tools of their parent.

| Profile | Purpose |
| --- | --- |
| `base` | `verify_template.py` and `template_receipt.py` check the local contract. `verify.py` runs the check. `tests.py` and `run_unit_tests.py` find nested unittest modules and mark an empty run as `SKIP`. `run_compose.py` runs tasks and writes reports. `tools/coverage/gate.py` checks aggregate Cobertura coverage. `make/common.mk` calls Compose directly for `up/down`. |
| `net` | `verify.py` checks solution and SDK configuration, `build.py` builds components, and `tests.py` checks formatting and runs tests. Under `tools/coverage/`, `run.py` collects results, `gate.py` checks thresholds, `merge.py` combines reports, `cli_smoke.py` runs the CLI under Coverlet, and `cli_target.py` records and starts the instrumented process. |
| `net-cliapp` | The generator writes the `.csproj` path and expected output for each CLI to `tools/coverage/policy.json`. The shared runner checks that list against `templates.json`, runs a separate Coverlet smoke test for each CLI, and merges the results with the unit-test coverage. |
| `net-unity` | `native_tasks.py` runs Unity CLI on a temporary copy prepared by `unity_project.py`. `unity_credentials.py` reads keys from a local file. `verify-unity.py` checks the layout, and `verify-unity-results.py` checks the XML. |
| `python` | `verify.py` checks components and test directories, `build.py` builds wheels and sdists, `tests.py` runs Ruff, tests source coverage, and installs and tests the built wheel and sdist in isolated environments, and `install_runtime.py` installs the app and its selected local library. Under `tools/coverage/`, `run.py` runs pytest, `pytest_plugin.py` records skipped tests, and `gate.py` checks completeness and thresholds. |
| `mkdocs-site` | `verify.py` checks the site layout, `build.py` builds the site, and `tests.py` runs a temporary strict build and unittest. |
| `roadmap` | `verify.py` runs Roadmap checks, `check-roadmap.py` checks links and anchors, `tests.py` runs unittest, and `check_coverage.py` checks validator coverage. |
| `ansible` | `verify.py` checks Ansible layout and `tests.py` runs unittest and `ansible-lint`. |
| `salt` | `verify.py` checks Salt layout and `tests.py` runs unittest and `salt-lint` on `src/states` and `src/pillar`. |
