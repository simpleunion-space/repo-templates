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
| Prepare release | `make -f make/Makefile release-prepare` | Full local checks, archive and prebuilt site in `builds/publication/release/` |
| Publish release | `make -f make/Makefile release-publish TAG=vX.Y.Z` | Publishes reviewed artifacts |
| Workspace | `make -f make/Makefile up` | Starts the local workspace; `ENV=local_docker` rebuilds it |

On Windows, Linux, and macOS, use `make -f make/Makefile <target>`. Catalog-only targets are `generate`, `update-plan`, `update-apply`, `update-recover`, `release-prepare`, and `release-publish`. Make invokes Python and Docker Compose. Use `PYTHON` to choose the interpreter.

`verify` checks the base layout with `verify_template.py`, then checks catalog files. `tests` covers `pathRequirements`, profile layouts, updates, and portability using unittest and linters. Windows bind-mount tests use separate temporary directories. The generator validates the staged tree before publishing. [Python tools](../tools_EN/)

`verify` builds its verification images by default. For offline verification, prepare the task and dependency images in advance and set `VERIFY_BUILD=0`.

### Full local run

Save the Unity keys and publication API tokens in `.env` at the catalog root. The existing `.gitignore` and `.dockerignore` rules cover this file. It persists when you clear `.tmp`.

```dotenv
UNITY_SERVICE_ACCOUNT_ID=key_id
UNITY_SERVICE_ACCOUNT_SECRET=key_secret
GITHUB_API_TOKEN=github_token
GITVERSE_API_TOKEN=gitverse_token
GITFLIC_API_TOKEN=gitflic_token
```

Run `make -f make/Makefile tests FULL=1`. The two Unity keys are sufficient for this run. To select a different file, set `UNITY_ENV_FILE="path to .env"`. Relative paths are resolved from the catalog root. Release preparation also uses the shared file from the original catalog.

The run validates the keys, runs the standard tests, then runs `verify`, `build`, and `tests` for all 20 profiles, `net-all`, and `python-all`. Unity CLI builds and runs EditMode tests with a licensed Editor on the host. The host task receives the path to the shared file. Compose receives an environment with the keys and path removed. Make disables automatic `.env` loading by Compose in the catalog.

Projects and logs stay in `.tmp/profile-matrix/<run>/`. The summary is saved to `reports/profile-matrix/<run>/report.md`. The standard `tests` command runs catalog checks without the Editor.

Local release preparation also runs named .NET and Python runtime smoke checks, Python 3.13, MkDocs, Ansible/Salt, Roadmap, wheel, Chromium, and native portability checks on the host OS. Other native operating systems are reported as SKIP with a reason. Containerized tasks run in local Docker.

Use numeric tags or an explicit `:latest` for Docker images. Use a version or a range supported by the package manager for direct packages and tools. Keep system package versions in sync with the base image distribution and verify installation on a fresh image.

`build` writes Debug outputs to `builds/{catalog,site}/debug` by default. `CONFIG=Release` selects `builds/{catalog,site}/release`. Each run replaces the outputs for the selected configuration.

## Build outputs

- In `builds/catalog/<config>/`, the local snapshot contains `repo-templates-catalog.tar.gz` and `repo-templates-catalog-manifest.json`. The manifest records the catalog and profile versions. Git on the host selects files using `git ls-files --cached`. The build reads the current file contents from disk, skips deleted files, and includes new files after `git add`. Local data and credentials are excluded. A Git working tree is required for the build.
- In `builds/site/<config>/`, Jekyll builds the documentation from `docs/`. GitHub Pages and GitVerse Pages receive the locally built static site from the `gh-pages` branch.
- GitHub, GitVerse, and GitFlic publish a locally prepared archive of the committed version with the matching `VERSION`. The file is named `repo-templates-v<SemVer>.tar.gz`, with `+` replaced by `_`. Format 3 (`tools/docker/release-archive.version`) checks the file set against the version's Git tree and normalizes tar metadata. Earlier releases retain support for their historical formats.

## Release publishing and recovery {#release-publishing}

1. Commit the source changes, the new `VERSION`, and both CHANGELOG files. Run `make -f make/Makefile release-prepare` from a clean working tree. This tests the committed snapshot and builds the archive and site before a tag is created.
2. Review the materials in `builds/publication/release/v<SemVer>/` and the report in `reports/publication/<run>/report.md`. Keep the working copy and check evidence in `.tmp/publication/<run>/` until publication finishes.
3. Once preparation succeeds, manually create an annotated tag matching `VERSION` on the prepared commit and push source and tag to GitHub, GitVerse, and GitFlic.
4. Configure the three publication API tokens in the shared root `.env` described above or set `PUBLISH_ENV_FILE` to select another file. Process environment values take precedence.

GitHub requires Contents: write access, GitVerse requires repository write access. For GitFlic, check project read and write permissions and release access. [GitFlic API](https://docs.gitflic.ru/latest/api/release/) · [GitFlic access tokens](https://docs.gitflic.ru/latest/api/access-token/)

5. Run `make -f make/Makefile release-publish TAG=vX.Y.Z`. It compares the contents of the local and remote tags with the reviewed artifacts, performs read-only API preflight, publishes the same archive on all three platforms, then pushes and checks both sites. On retry it checks existing attachments and uploads missing files. If reviewed artifacts changed, prepare again. Publication tokens stay on the host.

## Pages setup {#pages-setup}

The static site is built locally with `/repo-templates` as its base path. Publication creates or updates the separate `gh-pages` branch with generated HTML, assets, and `.nojekyll`. On GitHub choose **Settings → Pages → Deploy from a branch → gh-pages → / (root)**. On GitVerse choose **Settings → Pages → Branch → gh-pages → root**. Keep GitVerse CI/CD enabled for built-in Pages deployment. The branch appears on the first publication run. After selecting the new source, retry publication if the site verification is pending. [GitHub Pages](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site) · [GitVerse Pages](https://gitverse.ru/docs/pages/faq/)

## Root base-tmpl contract

The catalog uses the base path contract and adds `build.yaml` for builds and a local workspace in `compose.yaml`. Generated projects require `verify.yaml` and `tests.yaml`. Profiles with builds supply `build.yaml`. The .NET and Python API, Web, and Worker profiles and the MkDocs profile supply `compose.yaml` to run their services. The catalog contains `src/*-tmpl`, generator tests, extended Docker tooling, Jekyll documentation, and local publication tools for GitHub, GitVerse, and GitFlic.
