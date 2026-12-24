---
title: "Python tools"
lang: en
---

# Python tools

Run public commands with `make -f make/Makefile <target>` from the repository root. Make, Compose, and tests invoke the Python tools.

## Catalog

| Path | Purpose |
| --- | --- |
| `tools/generators/generate_all.py` | Stages all 22 projects and replaces `builds/projects/` when generation succeeds. |
| `tools/generators/profile_sets.py` | Shares the profile combinations and generation arguments between `generate-all` and `tests FULL=1`. |
| `tools/generators/generate_repository.py` | Composes, checks, and publishes generated repositories. |
| `tools/generators/manifest.py` | Validates the version and recipe and writes `templates.json`. |
| `tools/generators/named.py` | Composes named components and maps checks to their final paths. |
| `tools/generators/release.py` | Replays a local SemVer tag using the generator from that tag. |
| `tools/generators/update_repository.py` | Plans and applies a release update and recovers interrupted operations. |
| `tools/build_catalog.py` | Creates the deterministic archive of Git-tracked files and the catalog version manifest. |
| `tools/scripts/build.py` | Selects archive inputs on the host and builds the catalog archive and Jekyll site in Compose. |
| `tools/scripts/build_output.py` | Publishes staged build outputs and recovers after an interruption. Used by the catalog and its profiles. |
| `tools/scripts/layout.py` | Manages temporary directories and locks under `builds/tmp/`, writes the latest command report and checks migration to `builds/legacy/`. |
| `tools/scripts/template_paths.py` | Checks portable paths and excludes local files. Handles long Windows paths. |
| `tools/scripts/template_receipt.py` | Validates and normalizes the project's templates.json, including records from older releases. |
| `tools/scripts/verify_template.py` | Checks base layout rules and unresolved tokens. |
| `tools/scripts/verify.py` | Checks catalog files after base verification. |
| `tools/scripts/tests.py` | Runs unittest, coverage, Ruff, and yamllint. |
| `tools/checks/profile_matrix.py` | Runs the full local profile matrix and writes a summary report. |
| `tools/checks/check_progress.py` | Validates reports and exit codes for the current run across 15 stages and all 22 projects. |
| `tools/checks/ci_checks.py` | Runs the additional local component, native portability, and runtime checks before release. |
| `tools/checks/check_root_coverage.py` | Checks Python coverage thresholds for the catalog. |
| `tools/scripts/run_compose.py` | Runs Compose and profile-specific host tasks and writes a shared Markdown report. |
| `tools/release/release_workflow.py` | Prepares TAR.GZ and ZIP, checks the reports, replaces the release bundle on success and coordinates publication. |
| `tools/release/release_publish.py` | Inspects both hosts before mutation, uploads missing archives, verifies attachments, and resumes publication. |
| `tools/release/release_config.py` | Validates Git remotes, resolves HTTPS URLs for tag reads, and reads REST API tokens. |
| `tools/release/release_pages.py` | Validates the required bilingual pages, links, anchors, assets, and changelog versions during release preparation. |
| `tools/release/release_verify.py` | Compares published archives on both platforms and checks the sites against a temporary Jekyll build from the tag. |
| `tools/scripts/build_inputs.py` | Copies regular inputs to staging while excluding local state and secrets. |
| `tests/prepare_cli_offline_image.py` | Builds a .NET image with Coverlet from a local package. |
| `tests/cli_smoke_e2e.py` | Exercises the generated .NET CLI and its coverage in Docker. |

Automated checks under `tests/`:

| Files | Purpose |
| --- | --- |
| `test_generate_all.py` | Checks the 22 projects, replacement of the full set, failure handling and migration of earlier results. |
| `test_templates.py`, `test_generator_paths.py` | Cover layouts, combinations, the contract, and safe paths. |
| `test_contract_rename.py`, `test_base_build_ignore.py` | Cover token names and Git ignore rules for generated outputs. |
| `test_make_portable.py`, `test_named_entrypoints.py` | Cover Make, argument handling, and the choice of Compose files and services. |
| `test_named_generator.py`, `test_named_dotnet.py`, `test_named_python.py`, `test_named_unity.py` | Cover named generation generally and for .NET, Python, and Unity. |
| `test_versioned_update.py` | Covers SemVer updates and recovery after interruptions. |
| `test_build_catalog.py`, `test_root_coverage.py` | Cover reproducible archives and coverage thresholds. |
| `test_cli_smoke_coverage.py`, `test_coverage_integration.py` | Cover CLI instrumentation and complete .NET and Python coverage. |
| `test_roadmap_contract.py`, `test_ansible_local_vm_contract.py` | Cover Roadmap and Local VM documentation contracts. |
| `test_release_workflow.py` | Covers tags, TAR.GZ and ZIP equivalence, preparation retries, conflicts and interrupted uploads. |
| `test_release_pages.py` | Tests the locally built site's inventory, languages, and changelog versions using fixtures. |
| `test_release_verification.py` | Tests archive comparison and isolated rendering of tagged documentation, including verification without a local bundle. |

## Generated repositories

Names without a directory are relative to `tools/scripts/`. Child profiles inherit the tools of their parent.

| Profile | Purpose |
| --- | --- |
| `base` | `verify_template.py` and `template_receipt.py` check the local contract. `verify.py` runs the check. `tests.py` and `run_unit_tests.py` find nested unittest modules; each discovered module must contain a passed test, and a scaffold with no test files is marked `SKIP`. `run_compose.py` runs tasks and writes reports. `build_inputs.py` filters build inputs. `tools/coverage/gate.py` checks aggregate Cobertura coverage. `make/common.mk` calls Compose directly for `up/down`. |
| `net` | `verify.py` checks solution and SDK configuration, `build.py` builds components, and `tests.py` checks formatting and runs tests. Under `tools/coverage/`, `run.py` collects results, `gate.py` checks thresholds, `merge.py` combines reports, `cli_smoke.py` runs the CLI under Coverlet, and `cli_target.py` records and starts the instrumented process. |
| `net-cliapp` | The generator writes the `.csproj` path and expected output for each CLI to `tools/coverage/policy.json`. The shared runner checks that list against `templates.json`, runs a separate Coverlet smoke test for each CLI, and merges the results with the unit-test coverage. |
| `net-unity` | `native_tasks.py` runs Unity CLI on a temporary copy prepared by `unity_project.py`. `unity_credentials.py` reads keys from a local file. `verify-unity.py` checks the layout, and `verify-unity-results.py` checks the XML. |
| `python` | `verify.py` checks components, test directories, and metadata through `package_metadata.py`. `build.py` builds wheels and sdists, `tests.py` runs Ruff, checks source coverage, and tests individual package installation in isolated environments, and `install_runtime.py` installs the app and its selected local library. Under `tools/coverage/`, `run.py` runs pytest, `pytest_plugin.py` records skipped tests, and `gate.py` checks completeness and thresholds. |
| `mkdocs-site` | `verify.py` checks the site layout, `build.py` builds the site, and `tests.py` runs a temporary strict build and unittest. |
| `roadmap` | `verify.py` runs Roadmap checks, `check-roadmap.py` checks links and anchors, `tests.py` runs unittest, and `check_coverage.py` checks validator coverage. |
| `ansible` | `verify.py` checks Ansible layout and `tests.py` runs unittest and `ansible-lint`. |
| `salt` | `verify.py` checks Salt layout and `tests.py` runs unittest and `salt-lint` on `src/states` and `src/pillar`. |
