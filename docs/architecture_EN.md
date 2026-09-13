# Catalog Architecture

Templates are stored in `src`. Profiles inherit through `base → net → net-cliapp|net-workerapp|net-webapp|net-desktopapp` and `base → iac-base → ansible|salt`; `python` and `unity` inherit directly from `base`. A child profile's overlay, fragments, and removals are applied after its parent.

Every generated repository contains `{{PROJECT_NAME}}.code-workspace` at its root. Base supplies common recommendations and derived-path exclusions, while a profile adds only stack-specific extensions. The .NET solution `{{PROJECT_NAME}}.slnx` is at the root and its projects point to `src/` and `tests/`.

PowerShell is used on Windows and Bash on Linux and macOS; both generators are in `make`. Each first composes, transforms, and validates the tree in a private temporary directory, then publishes it once to an empty destination without renaming or overwriting public files. Schema v2 manifests contain `pathRequirements`: `src`, `make`, `tests`, and `tools` are required, while `docs`, `build`, and `tools/docker/compose.yaml` are optional. Files inherit the status of their nearest marked directory, and an exact file rule can override it. .NET, Python, and Unity have matching src/tests components; IaC, Ansible, and Salt retain an empty `tests/.gitkeep`. `build/<component>` is required only for .NET, Python, and Unity. This rule applies to generated repositories: the catalog itself has one `tests/test_templates.py` file that validates every profile and does not mirror `src`. `verify` checks the template contract, `build` builds the project, and `tests` runs project tests and linters. The containerized Python test compares both generator outputs, including a host bind mount. Root `.github` is a separate GitHub integration for this catalog and is never copied by generators into generated repositories.

Only `net-workerapp` and `net-webapp` intentionally create a Compose runtime. Worker runs without ports and is healthy while its main process is live; WebApp publishes `/health` on `${SERVER_PORT:-8080}`. CLI, library, Avalonia, Python, Unity, and IaC do not receive a placeholder runtime Compose file.

## Extending verify/build/tests in a profile

`base-template` provides technology-neutral placeholders:
`tools/scripts/verify.sh` fully delegates to the shared
`verify-template.sh` (profiles never override it -- it is the same file
for everyone and checks only the universal base contract: required
paths, no unresolved `{{ }}` tokens, clean git-diff whitespace), while
`build.sh`/`tests.sh` are no-op placeholders ("This profile has no
build step." / "...no project test suite.").

A profile **fully replaces** `tools/scripts/{verify,build,tests}.sh`
with its own overlay version (and optionally `tools/docker/*.yaml` if
the stack needs a different image) -- this is a plain file overwrite,
not code inheritance. The one hard rule: a profile's own `verify.sh`
must call `sh tools/scripts/verify-template.sh` first, before adding
any stack-specific checks of its own.

A fully worked-out inheritance chain -- `base → net → net-cliapp`:
- `net-template` replaces all three scripts with .NET versions (`dotnet
  restore`/`build`/`test`/`format`), and adds `Directory.Build.props`,
  `Directory.Packages.props`, `global.json`, its own `.slnx`, and the
  shared `{{PROJECT_NAME}}.Core` component.
- `net-cliapp-template` (a child profile of `net`) leaves
  `tools/docker/*.yaml` alone -- it uses the files inherited from `net`
  -- but again replaces `verify.sh`/`build.sh`/`tests.sh`: they now also
  check/build the new `{{PROJECT_NAME}}.CliApp` component, and
  `tests.sh` additionally smoke-runs the built app (`dotnet run ... |
  grep -Fx "{{PROJECT_NAME}}"`).

The remaining profiles (`net-workerapp`, `net-webapp`, `net-desktopapp`, `python`,
`unity`, `iac-base`, `ansible`, `salt`) follow the same pattern --
overlay replaces all three scripts, `verify.sh` calls
`verify-template.sh` first -- this is not spelled out per profile here
since the rule is identical for all of them.

The generator produces a repository from only one profile at a time.
Combining two sibling profiles in one repository (for example
`net-desktopapp` and `net-cliapp` in a shared `.slnx` solution with
shared `Core`/`Adapters` projects) is a supported but fully manual pattern:
both profiles' overlays are carried into the repository by hand (the second
one merged by hand into the existing `.slnx`, `Directory.Packages.props`,
and `tools/scripts/*`), and no generator or catalog test verifies such a
repository automatically when the source profiles change. Maintain a
`.template-sync.json` file in such a repository (see AGENTS_EN.md) and
manually re-check the merge after any change to `net-template`,
`net-desktopapp-template`, or `net-cliapp-template`.
