---
title: Changelog
lang: en
---
# Changelog

## 1.1.3

- The catalog keeps the last successful build in `builds/catalog/` and `builds/site/`, all 22 replaceable projects in `builds/projects/`, and one reviewed bundle in `builds/release/`. Each command refreshes its Markdown summary in `reports/`. Previous local results move to `builds/legacy/`.
- Added `generate-all` to preview all 22 projects without builds or tests. Catalog checks and release tools now live in `tools/checks/` and `tools/release/`.
- Catalog commands use `builds/tmp/` for temporary data. After a failure, preparation starts from the beginning. The previous successful release stays available while a new bundle is being checked.
- TAR.GZ and ZIP archives and their check evidence live directly in `builds/release/`. Archive contents are compared with the tagged sources before upload. The latest attempt is summarized in `reports/release-prepare.md`.
- Build outputs and all 22 projects are visible in VS Code. Local previews use `builds/site/`. The `release-verify` command builds documentation from the tag to check Pages.
- The updater handles deep Windows paths, sharing violations, case changes, and recovery after interruption. It retains the journal if a local file conflicts.
- Publication preserves verified attachments, and `release-verify` compares the published archives and documentation sites on both platforms.
- Improved local configuration isolation, profile dependency and test checks, archive permission checks, and verification of published releases and sites.
- Added detailed coverage reports and regressions for preparation, recovery, and historical upgrades.

## 1.1.2

- Release preparation protects reviewed materials and keeps them under `builds/publication/` independently of `.tmp`. TAR.GZ and ZIP contain the same tree with normalized permissions.
- `release-publish` checks both platforms before uploading. `CHECK=1` runs read-only diagnostics. Retries add missing archives and compare existing published ones. Releases are published to GitHub and GitVerse.
- Generation, autonomous verification, and updates use consistent local-file rules, profile parameters, and operation recovery. Historical release support is preserved.
- Refined profile matrix status handling and .NET, Python package, Unity, and Compose dependency checks. Expanded dependency-version and profile-tool checks.
- Updated instructions and links on the bilingual documentation site.

## 1.1.1

- Run all release checks and preparation locally before creating the tag.
- Publish the reviewed archive locally to GitHub, GitVerse, and GitFlic and the prebuilt static site to GitHub Pages and GitVerse Pages.
- Remove catalog cloud CI/CD workflows. Repeating publication resumes a partial release.
- Store Unity keys and publication API tokens in a shared root `.env` that persists when clearing `.tmp`.
- Build the local archive automatically from Git-tracked files using their current working-tree contents.

## 1.1.0

- Compact template records keep settings for the selected profiles. The updater migrates existing records and preserves their managed file scope.
- Fixed Unity and .NET composition, named Python components and package dependencies, and build and verification behavior across the catalog.
- Improved catalog archive safety, release checks, and documentation.
- Removed the separate release and hosting setup guides.
- Dependencies and releases use version references. The local manifest records profile versions, releases publish the archive, and the updater checks file contents before applying changes.
- Unity CLI builds and tests Unity on the host with an activated Editor license and a service account for Unity Cloud access.
- Added recovery for interrupted builds, CI startup checks for containerized profiles, and byte-for-byte comparison of public archives after publication.
- Pinned system dependencies and adopted major tags for Actions. Fixed update rollback, offline Compose verification, and validation of .NET and Unity outputs and release archives.

## 1.0.6

- Added light, dark, and system themes to the documentation site. The browser remembers your choice.
- Moved the release, hosting, and GitHub guides out of the documentation site.

## 1.0.5

- Added Russian and English changelogs and improved navigation on GitHub Pages and GitVerse Pages.
- Removed the duplicate GitHub Pages workflow. Built-in publishing uses the `/docs` folder of `master`.
- Fixed the GitVerse attachment download `Accept` header for SHA-256 verification.

## 1.0.4

- GitVerse looks up releases by the exact tag. A manual run from `master` can check or publish an existing tag with a specified commit.
- Added a check of the committed `VERSION` to the release instructions. The `v1.0.3` release stopped because the tagged commit contained version `1.0.2`.

## 1.0.2

- GitHub publishing uses the draft ID and upload URL returned by the API. A retry verifies existing assets and uploads missing files.
- Added a GitVerse release API access check before the build.

## 1.0.1

- Release validation fetches the exact annotated tag object from `origin`.
- Fixed Ruff errors when running tests on Linux. Removed the GitLab integration.

## 1.0.0

- The catalog includes .NET, Python, IaC, MkDocs, and Roadmap profiles. Make commands share Python tooling.
- The generator stores applied profiles and the local verification contract in `templates.json`. The updater replays releases from SemVer tags.
- Added bilingual Jekyll documentation, contribution templates, and catalog release automation.