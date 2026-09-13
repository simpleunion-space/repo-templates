# Development

| Action | Command | Side effects |
| --- | --- | --- |
| Test | `docker compose -f tools/docker/tests.yaml run --rm tests` | Local Docker image/cache; generator unittests and catalog linters |
| Verify | `docker compose -f tools/docker/verify.yaml run --rm verify` | Local Docker image/cache; base preflight and static catalog contract |
| Build | `docker compose -f tools/docker/build.yaml run --rm build` | Local Docker image/cache; replaces only `build/catalog` and `build/site` |
| Workspace | `docker compose -f tools/docker/compose.yaml up -d workspace` | Local workspace container |

On Windows, Linux, and macOS, run checks only with the Docker Compose commands above. The same Compose commands are available through `make -f make/Makefile <target>` as a Linux/macOS convenience facade; `tools/scripts/*.sh` are invoked by containers and are not a public launch method. Validation does not run git init, deploy, apply, migrations, or contact infrastructure. Docker may download the test environment image on its first run.

`verify` first runs `verify-template.sh` for the base contract, template tokens, and whitespace Git diff, then checks root-only catalog material. `tests` generates all eleven profiles in temporary directories, validates schema v2 `pathRequirements`, runs unittests and linters, and does not touch saved user `.tmp` directories. The Windows bind-mount regression writes both generators' diagnostic output to separate unique directories under ignored `.cache/template-bind-mount`; the container's `/tmp` remains the reference filesystem. Generators always compose in a private temporary directory and publish to the requested destination only after validation succeeds.

Without reading Git state, `build` produces a deterministic archive, manifest, and `SHA256SUMS` in `build/catalog`, and a Jekyll site in `build/site`. The manifest contains the artifact type, schema version, and content hashes of the catalog and its eleven profiles, but no tag, commit, or timestamp. Build replaces only those two output directories; GitHub Release uses a separate tag/commit-pinned archive.

## catalog vs. site

`build/catalog` is a deterministic, machine-readable snapshot of the
templates themselves: an archive, `manifest.json`, and `SHA256SUMS`.
It's built by `tools/build_catalog.py`; the version rebuilt from a
tag-pinned commit gets attached to a GitHub Release and is consumed
programmatically -- for example, the `create-repository` skill in
AiSkills clones this repository specifically for content that mirrors
this catalog.

`build/site` is an ordinary human-readable documentation website, built
by Jekyll from `docs/` and published to GitHub Pages. It's for people
to read, not for programmatic consumption.

Both are built by the same `build` command for local convenience, but
they are independent artifacts with different consumers and different
publishing channels (Release vs. Pages).

## Root base-template contract

The `repo-template` root satisfies every mandatory `base-template` path: `src`, `make`, `tests`, `tools`, shared root documents, the Makefile, scripts, and three required Compose files. Its fourth `compose.yaml` is a root-only local workspace, while generated repositories add a Compose runtime only through the Worker and Web profiles. Unlike a generated base repository, it contains `src/*-template`, catalog unittests, generators in `make/`, and root-only `.github`. Catalog tests verify these differences; `build/catalog` and `build/site` are ignored local artifacts. The expanded Docker toolchain, `.yamllint`, and GitHub Pages/Release/Issue/PR with Jekyll documentation are also root-only and never enter generated repositories.
## Catalog GitHub integration

The `.github` configuration exists only at the `repo-template` root: it is not copied into `src/*-template` and is never created by the generators. `Documentation Pages` builds and deploys `docs/` from `master` or by manual dispatch; pull requests have no automatic workflow. Pull requests use a bilingual manual checklist without required GitHub checks.

The repository owner selects `GitHub Actions` as the GitHub Pages publishing source once. Pushing a complete SemVer `vX.Y.Z` tag, including prerelease and build metadata, runs Compose checks, creates or resumes a draft GitHub Release with a `repo-templates-<tag>.tar.gz` archive, and creates a provenance attestation; a published release is never changed. There is no NuGet, PyPI, deploy, apply, or other external publication. See [github_EN.md](github_EN.md) for details.
