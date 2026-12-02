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
| Workspace | `make -f make/Makefile up` | Starts the local workspace; `ENV=local_docker` rebuilds it |

On Windows, Linux, and macOS, use `make -f make/Makefile <target>`. Catalog-only targets are `generate`, `update-plan`, `update-apply`, and `update-recover`. Make invokes Python and Docker Compose. Use `PYTHON` to choose the interpreter.

`verify` checks the base layout with `verify_template.py`, then checks catalog files. `tests` covers `pathRequirements`, profile layouts, updates, and portability using unittest and linters. Windows bind-mount tests use separate temporary directories. The generator validates the staged tree before publishing. [Python tools](../tools_EN/)

`verify` builds its verification images by default. For offline verification, prepare the task and dependency images in advance and set `VERIFY_BUILD=0`.

### Full local run

Save the keys in `.tmp/unity/.env` once. The existing `.gitignore` and `.dockerignore` rules cover this path.

```dotenv
UNITY_SERVICE_ACCOUNT_ID=key_id
UNITY_SERVICE_ACCOUNT_SECRET=key_secret
```

Run `make -f make/Makefile tests FULL=1`. To select a different file, set `UNITY_ENV_FILE="path to .env"`. Relative paths are resolved from the catalog root. A path outside the catalog persists when you manually clear `.tmp`.

The run validates the keys, runs the standard tests, then runs `verify`, `build`, and `tests` for all 20 profiles, `net-all`, and `python-all`. Unity CLI builds and runs EditMode tests with a licensed Editor on the host. The host task receives the path to the shared file. Compose receives an environment with the keys and path removed.

Projects and logs stay in `.tmp/profile-matrix/<run>/`. The summary is saved to `reports/profile-matrix/<run>/report.md`. The standard `tests` command runs catalog checks without the Editor.

GitHub CI runs profile runtime checks through Docker Compose. GitVerse-hosted CI runs catalog checks without a Docker daemon. [GitVerse cloud runners](https://gitverse.ru/docs/cicd/docs/runners/cloud-hosted/)

Use major tags such as `@v6` for external actions. Use numeric tags or an explicit `:latest` for Docker images. Use a version or a range supported by the package manager for direct packages and tools. Keep system package versions in sync with the base image distribution and verify installation on a fresh image.

`build` writes Debug outputs to `builds/{catalog,site}/debug` by default. `CONFIG=Release` selects `builds/{catalog,site}/release`. Each run replaces the outputs for the selected configuration.

## Build outputs

- In `builds/catalog/<config>/`, the local snapshot uses `tools/catalog-files.txt` and contains `repo-templates-catalog.tar.gz` and `repo-templates-catalog-manifest.json`. The manifest records the catalog and profile versions. The local build reads the files directly.
- In `builds/site/<config>/`, Jekyll builds the documentation from `docs/`. GitHub Pages and GitVerse Pages publish documentation from the same sources.
- GitHub and GitVerse publish an archive of the SemVer tag with the matching `VERSION`. The file is named `repo-templates-v<SemVer>.tar.gz`, with `+` replaced by `_`. Snapshots containing `tools/docker/release-archive.version` validate the inventory and use normalized tar metadata. Snapshots without that file retain the original archive format.

## Release publishing and recovery {#release-publishing}

The owner creates a `v<SemVer>` tag matching `VERSION` and pushes it to both platforms. In the GitVerse repository settings, set `REPO_RELEASE_TOKEN` to an API token with repository write access. [GitVerse secrets](https://gitverse.ru/docs/cicd/docs/secrets-and-variables/) · [GitVerse release API](https://gitverse.ru/docs/developers/public-api/releases/api-post-releases)

To run `Release` manually on GitVerse, select `master` and enter an existing tag. `check` verifies repository and release access through the API. `publish` builds the archive, publishes or resumes publication, and then compares the attachments. `compare` checks both published archives byte for byte without building or publishing them.

The comparison waits for both archives within a bounded interval. If either platform finishes later, run `compare` again. If the files differ, check the selected tag and build inputs on both platforms. An existing attachment with different contents blocks a repeated publication.

## Pages setup {#pages-setup}

On GitHub, open **Settings → Pages** and select **Deploy from a branch**, `master`, and `/docs`. On GitVerse, enable Pages in **Settings → Pages**, then select **Branch**, `master`, and `/docs` as the source. Enable CI/CD in the GitVerse repository. [GitHub Pages from a branch](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site#publishing-from-a-branch) · [GitVerse Pages setup](https://gitverse.ru/docs/pages/quick-start/)

## Root base-tmpl contract

The catalog uses the base path contract and adds `build.yaml` for builds and a local workspace in `compose.yaml`. Generated projects require `verify.yaml` and `tests.yaml`. Profiles with builds supply `build.yaml`. The .NET and Python API, Web, and Worker profiles and the MkDocs profile supply `compose.yaml` to run their services. The catalog contains `src/*-tmpl`, generator tests, extended Docker tooling, Jekyll documentation, and the GitHub and GitVerse publishing files.
