---
title: "Development"
lang: en
---

# Development

| Action | Command | Side effects |
| --- | --- | --- |
| Verify | `make -f make/Makefile verify` | Docker image/cache; base preflight and static catalog checks |
| Tests | `make -f make/Makefile tests` | Docker image/cache; generator tests, linters, and coverage gate |
| All profiles | `make -f make/Makefile tests FULL=1` | Catalog tests, generated projects, builds, and a report |
| Build Debug | `make -f make/Makefile build` | Docker image/cache; writes `builds/{catalog,site}/debug` |
| Build Release | `make -f make/Makefile build CONFIG=Release` | Docker image/cache; writes `builds/{catalog,site}/release` |
| Prepare release | `make -f make/Makefile release-prepare` | Full local checks, TAR.GZ, ZIP and prebuilt site in `builds/publication/release/` |
| Supplement a prepared release | `make -f make/Makefile release-prepare TAG=vX.Y.Z` | Prepares the missing ZIP from the reviewed TAR.GZ |
| Check publication | `make -f make/Makefile release-publish TAG=vX.Y.Z CHECK=1` | Checks tags, releases, and attachments over HTTPS without writes |
| Publish release | `make -f make/Makefile release-publish TAG=vX.Y.Z` | Publishes two reviewed archives on two platforms |
| Workspace | `make -f make/Makefile up` | Starts the local workspace; `ENV=local_docker` rebuilds it |

On Windows, Linux, and macOS, use `make -f make/Makefile <target>`. Catalog-only targets are `generate`, `update-plan`, `update-apply`, `update-recover`, `release-prepare`, and `release-publish`. Make invokes Python and Docker Compose. Use `PYTHON` to choose the interpreter.

`verify` checks the base layout with `verify_template.py`, then checks catalog files. `tests` covers `pathRequirements`, profile layouts, updates, and portability using unittest and linters. Windows bind-mount tests use separate temporary directories. The generator validates the staged tree before publishing. [Python tools](tools_EN.md)

`verify` builds its verification images by default. For offline verification, prepare the task and dependency images in advance and set `VERIFY_BUILD=0`.

### Full local run

Save the Unity keys and publication API tokens in `.env` at the catalog root. The existing `.gitignore` and `.dockerignore` rules cover this file. It persists when you clear `.tmp`.

```dotenv
UNITY_SERVICE_ACCOUNT_ID=key_id
UNITY_SERVICE_ACCOUNT_SECRET=key_secret
GITHUB_API_TOKEN=github_token
GITVERSE_API_TOKEN=gitverse_token
```

Run `make -f make/Makefile tests FULL=1`. The two Unity keys are sufficient for this run. To select a different file, set `UNITY_ENV_FILE="path to .env"`. Relative paths are resolved from the catalog root. Release preparation also uses the shared file from the original catalog.

The run validates the keys, runs the standard tests, then runs `verify`, `build`, and `tests` for all 20 profiles, `net-all`, and `python-all`. Unity CLI builds and runs EditMode tests with a licensed Editor on the host. The host task receives the path to the shared file. Compose receives an environment with the keys and path removed. Make disables automatic `.env` loading by Compose in the catalog.

Projects and logs stay in `.tmp/profile-matrix/<run>/`. The summary is saved to `reports/profile-matrix/<run>/report.md`. The standard `tests` command runs catalog checks without the Editor.

Local release preparation also runs named .NET and Python runtime smoke checks, Python 3.13, MkDocs, Ansible/Salt, Roadmap, wheel, Chromium, and native portability checks on the host OS. Other native operating systems are reported as SKIP with a reason. Containerized tasks run in local Docker. `TEMPLATE_TASK_TIMEOUT` sets the timeout for individual tasks in seconds. `TEMPLATE_RELEASE_TIMEOUT` sets the timeout for long release checks.

Use SemVer for the catalog version, applied template versions, and release tags. For external tools and direct dependencies, use provider versions or supported version ranges. Docker images use numeric tags or explicit `:latest`. External references use version labels, including the native formats for SDKs, Unity Editor, and system packages. Keep system package versions in sync with the base image distribution and verify installation on a fresh image.

`build` writes Debug outputs to `builds/{catalog,site}/debug` by default. `CONFIG=Release` selects `builds/{catalog,site}/release`. Each run replaces the outputs for the selected configuration.

## Build outputs

- In `builds/catalog/<config>/`, the local snapshot contains `repo-templates-catalog.tar.gz` and `repo-templates-catalog-manifest.json`. The manifest records the catalog and profile versions. Git on the host selects files using `git ls-files --cached`. The build reads the current file contents from disk, skips deleted files, and includes new files after `git add`. Local data and credentials are excluded. A Git working tree is required for the build.
- In `builds/site/<config>/`, Jekyll builds the documentation from `docs/` for local review. GitHub Pages and GitVerse Pages build and deploy the site from `master:/docs`.
- GitHub and GitVerse publish locally prepared archives named `repo-templates-v<SemVer>.tar.gz` and `repo-templates-v<SemVer>.zip`, with `+` replaced by `_`. Format 4 (`tools/docker/release-archive.version`) checks the complete TAR.GZ tree against the release source and normalizes metadata and permissions: `0644` for regular files and `0755` for directories and executables. The ZIP is created from this archive with the same root directory, paths, permissions, and file contents. Both contain the matching `VERSION`. Earlier releases retain support for their historical TAR.GZ formats.

## Release publishing and recovery {#release-publishing}

1. Commit the source changes, the new `VERSION`, and both CHANGELOG files. Run `make -f make/Makefile release-prepare` from a clean working tree. This tests the committed snapshot and builds both archives and the site before a tag is created.
2. Review the materials in `builds/publication/release/v<SemVer>/` and the report in `reports/publication/<run>/report.md`. The reviewed reference archives stay in `builds/publication/reviewed/v<SemVer>/<run>/` and the check reports in `reports/publication/<run>/checks/`. Working copies use `.tmp/publication/`. With the new preparation record, `.tmp` may be cleared after preparation. Keep `builds/publication/` and `reports/publication/`.
3. Once preparation succeeds, manually create a tag matching `VERSION` (an annotated tag is recommended) on the prepared commit and push source and tag to GitHub and GitVerse.
4. Configure the two publication API tokens in the shared root `.env` described above or set `PUBLISH_ENV_FILE` to select another file. Process environment values take precedence.

GitHub requires Contents: write access, GitVerse requires repository write access. Tokens are used for the release REST APIs. Pages write access is unnecessary.

5. Run `make -f make/Makefile release-publish TAG=vX.Y.Z CHECK=1` to check access, tags, and existing attachments. Then run `make -f make/Makefile release-publish TAG=vX.Y.Z`. The command compares both archives with the contents of the local and remote tagged versions. Both platforms are checked before the first write. It adds only missing attachments to drafts and existing mutable releases. An existing archive with identical bytes is skipped. Conflicting or unverifiable attachments stop publication. Drafts on both platforms are verified before publishing. The report records each platform and attachment status. Retry a partial release with the same tag. Publication tokens stay on the host. The site in the bundle is for local review.

Use `release-prepare TAG=vX.Y.Z` for an existing local tag to verify or supplement the reviewed bundle. Ordinary preparation of a new release requires an unused release version and a clean source snapshot. Remote releases are checked independently of previous local files.

For an already prepared and tagged release that contains only TAR.GZ, run `make -f make/Makefile release-prepare TAG=vX.Y.Z`. It validates the successful preparation and archive against the tag, adds the ZIP, and preserves the existing TAR.GZ byte for byte. The full checks for that snapshot do not need to be repeated. After reviewing the ZIP, retry `release-publish` with the same tag.

## Pages setup {#pages-setup}

Both sites use built-in Pages deployment when changes are pushed to `master`. On GitHub choose **Settings → Pages → Deploy from a branch → master → /docs**. On GitVerse choose **Settings → Pages → Branch → master → /docs**. Keep GitVerse CI/CD enabled for built-in Pages deployment. `release-prepare` builds the site with `/repo-templates` as its base path for local review. Release publishing and Pages deployment operate independently. [GitHub Pages](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site) · [GitVerse Pages](https://gitverse.ru/docs/pages/docs/from-branch/)

## Root base-tmpl contract

The catalog uses the base path contract and adds `build.yaml` for builds and a local workspace in `compose.yaml`. Generated projects require `verify.yaml` and `tests.yaml`. Profiles with builds supply `build.yaml`. The .NET and Python API, Web, and Worker profiles and the MkDocs profile supply `compose.yaml` to run their services. The catalog contains `src/*-tmpl`, generator tests, extended Docker tooling, Jekyll documentation, and local publication tools for GitHub and GitVerse.
