---
title: "GitHub: catalog publication"
lang: en
---

# GitHub: catalog publication

The GitHub configuration belongs only to the `repo-template` root. Generators do not copy `.github` into repositories they create.

Regular GitHub YAML files use the `.yaml` extension. GitHub Issue Forms are an
exception because GitHub requires `.yml`; the Jekyll configuration likewise
keeps its documented `docs/_config.yml` name.

## Pages

In **Settings → Pages → Build and deployment → Source**, select **Deploy from a branch**. Choose the `master` branch and the `/docs` folder, then click **Save**. GitHub Pages builds and publishes the site when `master` changes. [Configure branch publishing](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site#publishing-from-a-branch)

## Release

Pushing an annotated SemVer `vX.Y.Z` tag, including prerelease and build metadata, runs catalog Compose checks. The workflow generates a provenance attestation and publishes the GitHub Release after uploading `repo-templates-vX.Y.Z.tar.gz` and `SHA256SUMS`. Use the command below to verify the downloaded archive.

```powershell
gh attestation verify repo-templates-vX.Y.Z.tar.gz --repo simpleunion-space/repo-templates --signer-workflow simpleunion-space/repo-templates/.github/workflows/release.yaml
```

A rerun uploads missing files to the draft or verifies the published files. [Catalog releases](../releases_EN/)

## Pull request

`.github/PULL_REQUEST_TEMPLATE.md` is the single bilingual manual checklist. It requires local Compose checks and documentation updates, but creates no required GitHub checks.

## Issues

Only two bilingual forms are available: **Bug report** for a reproducible
problem and **Feature request** for a scoped proposal. Blank Issues are
disabled. The forms do not assign labels or assignees, add an Issue to a
Project, or start a workflow.

The area field accepts a path, skill, template, profile, generator, or
documentation page. Do not include secrets, personal data, private paths, or
private logs.
