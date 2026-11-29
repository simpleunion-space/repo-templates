---
title: Catalog releases
lang: en
---

# Catalog releases

GitHub and GitVerse build a release from the commit referenced by one annotated tag. Each platform publishes the Git snapshot as `repo-templates-v{SemVer}.tar.gz` with a checksum file. A `+` in build metadata becomes `_` in the archive filename. The tag and release title retain the original SemVer.

The checksum file is named `SHA256SUMS` on GitHub and `SHA256SUMS.txt` on GitVerse, whose API requires a file extension. The file contents are identical on both platforms. [GitVerse attachment naming rules](https://gitverse.ru/docs/developers/public-api/releases/api-post-releases-assets)

## Platform setup

| Platform | Release prerequisites |
| --- | --- |
| GitHub | Enable Actions. The job runs Make and Docker Compose, publishes assets from a draft, and generates a provenance attestation. [Verify the attestation](../github_EN/) |
| GitVerse | Enable CI/CD in a regular repository and set `.gitverse/workflows/` as the preferred workflow path. Set the `REPO_RELEASE_TOKEN` secret to a user token with read and write access to this repository. CI passes it to the script as `GITVERSE_API_TOKEN`. [CI/CD settings](https://gitverse.ru/docs/cicd/faq/) · [Release token](https://gitverse.ru/docs/cicd/manuals/release-action/) |

## Release procedure

1. Add an entry for the version to `CHANGELOG.md` and `CHANGELOG_EN.md`. Use only the version number in the heading. Sync the text with the [Russian](../changelog/) and [English](../changelog_EN/) site pages. Deliver the commit containing these changes, the release configuration, and the matching `VERSION` to GitHub and GitVerse.
2. Check the version in the commit you intend to tag. Replace `COMMIT_SHA` with its full hash.

   ```shell
   git show COMMIT_SHA:VERSION
   ```

   Create the tag only when the committed version matches the intended release version. For `v1.0.5`, expect `1.0.5`.

3. Create one annotated tag. Replace `X.Y.Z` with the verified version and `COMMIT_SHA` with the same full hash. Push that tag to both remotes.

   ```shell
   git tag -a vX.Y.Z COMMIT_SHA -m "repo-template X.Y.Z"
   git push github refs/tags/vX.Y.Z
   git push gitverse refs/tags/vX.Y.Z
   ```

4. On each platform, confirm the tag points to the same commit, CI passed, and both assets are available. Download the assets to the same directory and run `sha256sum -c SHA256SUMS` (use `sha256sum -c SHA256SUMS.txt` on GitVerse). The SHA-256 value must agree across both platforms.

If an upload is interrupted, retry the job for the same tag. CI checks existing files and uploads missing ones. A conflicting tag or checksum stops the job. GitHub and GitVerse publish the draft after verifying both assets.

## Publishing an existing tag on GitVerse

Deliver the updated configuration to `master` on GitVerse, then open **CI/CD → Release** and select that branch for a manual run. For the pushed `v1.0.5` tag, enter `tag=v1.0.5`. Use the command below to get the full hash of the tagged commit for the `commit` field. [Manual GitVerse workflows](https://gitverse.ru/docs/cicd/docs/triggers/#workflow_dispatch)

```shell
git rev-parse 'v1.0.5^{commit}'
```

1. Run in `check` mode. It verifies the annotated tag in `origin` and reads the release by tag. A missing release for a verified tag allows publication to proceed.
2. Run in `publish` mode using the same `tag` and `commit`. GitVerse runs the checks and build in a separate checkout of the tagged commit and publishes using the tooling from `master`. Compare both assets with the GitHub release.

If GitVerse returns `REPO_NOT_FOUND`, save the request path, HTTP status, and API code from the log for GitVerse support. [Get a release by tag](https://gitverse.ru/docs/developers/public-api/releases/api-get-releases-tags)
