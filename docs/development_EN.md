---
title: "Development"
lang: en
---

# Development

| Action | Command | Side effects |
| --- | --- | --- |
| Inspect all 22 projects | `make -f make/Makefile generate-all` | Sources in `builds/projects/`. Requires only Make and Python. |
| Verify | `make -f make/Makefile verify` | Docker image/cache; base preflight and static catalog checks |
| Tests | `make -f make/Makefile tests` | Docker image/cache; generator tests, linters, and coverage gate |
| All profiles | `make -f make/Makefile tests FULL=1` | Catalog tests, generated projects, builds, and a report |
| Build Debug | `make -f make/Makefile build` | Docker image/cache; writes `builds/{catalog,site}/` |
| Build Release | `make -f make/Makefile build CONFIG=Release` | Docker image/cache; writes `builds/{catalog,site}/` |
| Prepare release | `make -f make/Makefile release-prepare` | Full local checks, TAR.GZ, ZIP and check reports in `builds/release/` |
| Check or prepare a tagged release | `make -f make/Makefile release-prepare TAG=vX.Y.Z` | Validate the bundle for that tag or start a full run if absent |
| Check publication | `make -f make/Makefile release-publish TAG=vX.Y.Z CHECK=1` | Checks tags, releases, and attachments over HTTPS without writes |
| Publish release | `make -f make/Makefile release-publish TAG=vX.Y.Z` | Publishes two reviewed archives on two platforms |
| Verify publication | `make -f make/Makefile release-verify TAG=vX.Y.Z` | Compare downloaded archives and check both sites against a Jekyll build in Docker |
| Workspace | `make -f make/Makefile up` | Starts the local workspace; `ENV=local_docker` rebuilds it |

On Windows, Linux, and macOS, use `make -f make/Makefile <target>`. Catalog-only targets are `layout-migrate`, `generate`, `generate-all`, `update-plan`, `update-apply`, `update-recover`, `release-prepare`, `release-publish`, and `release-verify`. Make invokes Python and Docker Compose. Use `PYTHON` to choose the interpreter.

`generate-all` and `tests FULL=1` share the profile selection, names and default versions. View `templates.json` in any of the 22 directories under `builds/projects/`. Generation alone only requires Make and Python. Each successful run replaces **all 22 projects**, including local edits. Keep your work outside `builds/projects/`. If generation fails, the previous set stays available.

The root `reports/` keeps one Markdown file per command, even after failure. Use `verify.md`, `tests.md`, `build.md` and `full.md` for checks. Release commands update `release-prepare.md`, `release-publish.md` and `release-verify.md` independently. `reports/logs/` holds logs and coverage data. The catalog uses `builds/tmp/` for temporary files and removes each run’s temporary directory on completion.

Before upgrading to 1.1.3, stop active tasks and run `make -f make/Makefile layout-migrate`. The first command that writes results also checks the layout. Earlier results go to `builds/legacy/`, with the entire `builds/.work/` directory moved to `builds/legacy/work/`. If migration stops, resolve the reported conflict and rerun the command. The root `.tmp/` directory is reserved for the assistant and stays in place.

`verify` checks the base layout with `verify_template.py`, then checks catalog files. `tests` covers `pathRequirements`, profile layouts, updates, and portability using unittest and linters. Windows bind-mount tests use separate temporary directories. The generator validates the staged tree before publishing. [Python tools](tools_EN.md)

`verify` builds its verification images by default. For offline verification, prepare the task and dependency images in advance and set `VERIFY_BUILD=0`.

### Full local run

Save the Unity keys and publication API tokens in `.env` at the catalog root. The existing `.gitignore` and `.dockerignore` rules cover this file. It stays outside the replaceable project set.

Use Make for container tasks. It disables automatic dotenv loading in Compose.
All standard catalog mounts at `/workspace`, including the interactive workspace,
cover the root `.env` with the read-only `.dockerignore` file.
Nested files and `.env.example` remain visible. Keep this in mind when configuring
custom Compose files and storing secrets.

For direct Docker Compose diagnostics, set `COMPOSE_DISABLE_ENV_FILE=1`,
unset `COMPOSE_ENV_FILES` and set `TEMPLATE_DOTENV_MASK=.env` if the file exists.
Otherwise set `TEMPLATE_DOTENV_MASK=.dockerignore` to bind the
placeholder to itself without creating a host `.env`.

```dotenv
UNITY_SERVICE_ACCOUNT_ID=key_id
UNITY_SERVICE_ACCOUNT_SECRET=key_secret
GITHUB_API_TOKEN=github_token
GITVERSE_API_TOKEN=gitverse_token
```

Run `make -f make/Makefile tests FULL=1`. The two Unity keys are sufficient for this run. To select a different file, set `UNITY_ENV_FILE="path to .env"`. Relative paths are resolved from the catalog root. Release preparation also uses the shared file from the original catalog.

The run validates the keys, runs the standard tests, then runs `verify`, `build`, and `tests` for all 20 profiles, `net-all`, and `python-all`. Unity CLI builds and runs EditMode tests with a licensed Editor on the host. The host task receives the path to the shared file. Compose receives an environment with the keys and path removed. Make disables automatic `.env` loading by Compose in the catalog.

Each normal full check regenerates all 22 projects first. Build artifacts, task reports and logs stay with each project. `reports/full.md` lists stage outcomes, expected skips and links to the logs. A subsequent `generate-all` marks this summary as historical and removes stale links. Use plain `tests` for catalog checks without the Editor. Check `reports/logs/catalog-tests.log` for catalog tests, `reports/logs/<profile>-generate.log` for generation and `builds/projects/<profile>/reports/logs/` for each project’s tasks.

Local release preparation also runs named .NET and Python runtime smoke checks, Python 3.13, MkDocs, Ansible/Salt, Roadmap, wheel, Chromium, and native portability checks on the host OS. Other native operating systems are reported as SKIP with a reason. Containerized tasks run in local Docker. `TEMPLATE_TASK_TIMEOUT` sets the timeout for individual tasks in seconds. `TEMPLATE_RELEASE_TIMEOUT` sets the timeout for long release checks.

Use SemVer for the catalog version, applied template versions, and release tags. For external tools and direct dependencies, use provider versions or supported version ranges. Docker images use numeric tags or explicit `:latest`. External references use version labels, including the native formats for SDKs, Unity Editor, and system packages. Keep system package versions in sync with the base image distribution and verify installation on a fresh image. Static tests inspect package metadata, generated configurations, Docker COPY/ADD/RUN, and literal Python installation commands, including simple string variables. External curl, wget, and git clone requests must include version references. Static checks do not execute arbitrary interpreter expressions.

`build` defaults to Debug. `CONFIG=Release` selects Release. Both configurations use the same paths. Only a successful build replaces the archive, version manifest and site together. The prepared release is independent.

## Build outputs

- In `builds/catalog/`, the local snapshot contains `repo-templates-catalog.tar.gz` and `repo-templates-catalog-manifest.json`. The manifest records the catalog and profile versions. Git on the host selects files using `git ls-files --cached`. The build reads the current file contents from disk, skips deleted files, and includes new files after `git add`. Local data and credentials are excluded. A Git working tree is required for the build.
- In `builds/site/`, Jekyll builds the documentation from `docs/` for local review. GitHub Pages and GitVerse Pages build and deploy the site from `master:/docs`.
- GitHub and GitVerse publish locally prepared archives named `repo-templates-v<SemVer>.tar.gz` and `repo-templates-v<SemVer>.zip`, with `+` replaced by `_`. Format 4 (`tools/docker/release-archive.version`) checks the complete TAR.GZ tree against the release source and normalizes metadata and permissions: `0644` for regular files and `0755` for directories and executables. The ZIP is created from this archive with the same root directory, paths, permissions, and file contents. Both contain the matching `VERSION`. Earlier releases retain support for their historical TAR.GZ formats.

## Preparing and publishing a release {#release-publishing}

Run `release-prepare` with Python 3.11 or later on the host. To choose another interpreter, set `PYTHON` to its executable path. Docker builds and installs the catalog wheel with Python 3.12.

1. Commit the source changes, the new `VERSION`, and both CHANGELOG files. Run `make -f make/Makefile release-prepare` from a clean working tree. This tests the committed snapshot and builds both archives before you create the tag. Preparation checks the site in the temporary checkout.
2. Check for `PASS` in `reports/release-prepare.md` and review `builds/release/`. It contains TAR.GZ, ZIP, `summary.md` with the results, `preparation.json` with the tag and run ID, and `checks.json` with evidence for that run. Preserve all five files until publication. Each successful preparation replaces the entire previous bundle.
3. Once preparation succeeds, manually create a tag matching `VERSION` (an annotated tag is recommended) on the prepared commit and push source and tag to GitHub and GitVerse.
4. Configure the two publication API tokens in the shared root `.env` described above or set `PUBLISH_ENV_FILE` to select another file. Process environment values take precedence.

GitHub requires Contents: write access, GitVerse requires repository write access. Tokens are used for the release REST APIs. Pages write access is unnecessary.

5. Run `make -f make/Makefile release-publish TAG=vX.Y.Z CHECK=1` to check access, tags, and existing attachments. Then run `make -f make/Makefile release-publish TAG=vX.Y.Z`. The command compares both archives with the contents of the local and remote tagged versions. Both platforms are checked before the first write. It adds only missing attachments to drafts and existing mutable releases. An existing archive with identical bytes is skipped. Conflicting or unverifiable attachments stop publication. Drafts on both platforms are verified before publishing. The report records each platform and attachment status. Retry a partial release with the same tag. Publication tokens stay on the host.

For an existing tag, run `make -f make/Makefile release-prepare TAG=vX.Y.Z`. If `builds/release/` holds that tag’s bundle, the command validates the reports and both archives against the tag without rerunning the tests. If the bundle is missing, preparation runs all checks in a fresh checkout of the tag. A damaged or incomplete bundle blocks publication. Save it separately, clear `builds/release/` and rerun preparation with `TAG`.

A full run requires compatible tooling in the tagged tree. Before the matrix starts, preparation checks for changelogs, Unity credentials support, Docker configuration and matrix receipts. Tags through `v1.0.4` lack changelogs. `v1.0.5` and `v1.0.6` lack the Unity credentials module. `v1.1.0` lacks `release-checks.yaml`. Keep the reviewed materials and reports for older releases. The updater can replay the previous profiles independently of these bundles.

If preparation fails, check the stage and diagnostic in `reports/release-prepare.md`. Fix the cause and rerun the same preparation command. The new run starts from scratch, including all 22 projects and Unity. The temporary checkout under `builds/tmp/` is removed on exit. The previous successful bundle remains in `builds/release/`.

If the process stopped while replacing the bundle, keep the recovery files in `builds/tmp/`. Run `release-prepare` again so it can finish installing the verified bundle or restore the previous one. If it reports a conflict, preserve both sets of files and resolve the conflict before retrying. Each new preparation collects fresh check results.

Preparation validates evidence for 15 mandatory stages. Only inapplicable tasks may be skipped. The report in `reports/` always describes the latest attempt, while `builds/release/summary.md` refers to the successful run that produced the archives. There is only one local copy of this bundle.

Host tools, VERSION and CHANGELOG, the Git tree, Unity credentials, and native portability are checked before the expensive matrix. Release acceptance uses fresh representative Docker builds, including runtime images. `VERIFY_BUILD=0` remains available for regular offline verification.

After publication, run `make -f make/Makefile release-verify TAG=vX.Y.Z`. It downloads the two archives from each platform, compares their contents with the tag and compares the bytes across platforms. When Pages matches the tag version, Docker Compose renders the tagged `docs/` once with Jekyll under `builds/tmp/`. It compares the full page text on both bilingual sites against that build, even if the local release bundle is absent. `builds/site/` stays intact. Pages deploy independently. For a newer Pages version, the command checks structure and links and reports `SKIP` for comparison against the older tag. Repeat verification later if a site is still being updated.

### Applicable checks

| Project | Expected results |
| --- | --- |
| `base`, `iac-base`, `ansible`, `salt` | `verify` passes. On an empty scaffold `build` returns SKIP with exit code 2 and `tests` returns SKIP with exit code 0. Additional checks exercise populated Ansible and Salt fixtures. |
| `net`, `python` | With no components, `build` and `tests` return SKIP with exit code 0. |
| `roadmap` | `verify` and `tests` pass. `build` returns SKIP with exit code 2. |
| Remaining profiles and both complete sets | All three tasks require PASS and exit code 0. Both `net-unity` and `net-all` require a Player and a successful, nonempty Unity EditMode report. |

Native checks cover the Windows, Linux or macOS host running Make. Docker Desktop on Windows exercises Linux containers separately. Make disables the automatic loading of the root `.env` for container checks and mounts a read-only copy of `.dockerignore` over the file. Unity credentials are used by host tasks. For direct Compose diagnostics without an `.env`, set `COMPOSE_DISABLE_ENV_FILE=1` and `TEMPLATE_DOTENV_MASK=.dockerignore`.

## Pages setup {#pages-setup}

Both sites use built-in Pages deployment when changes are pushed to `master`. On GitHub choose **Settings → Pages → Deploy from a branch → master → /docs**. On GitVerse choose **Settings → Pages → Branch → master → /docs**. Keep GitVerse CI/CD enabled for built-in Pages deployment. For local review, run `make -f make/Makefile build CONFIG=Release` and serve `builds/site/` over a local web server. Release publishing and Pages deployment operate independently. [GitHub Pages](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site) · [GitVerse Pages](https://gitverse.ru/docs/pages/docs/from-branch/)

## Root base-tmpl contract

The catalog uses the base path contract and adds `build.yaml` for builds and a local workspace in `compose.yaml`. Generated projects require `verify.yaml` and `tests.yaml`. Profiles with builds supply `build.yaml`. The .NET and Python API, Web, and Worker profiles and the MkDocs profile supply `compose.yaml` to run their services. The catalog contains `src/*-tmpl`, generator tests, extended Docker tooling, Jekyll documentation, and local publication tools for GitHub and GitVerse.
