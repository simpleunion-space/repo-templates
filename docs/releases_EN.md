---
title: Catalog releases
lang: en
---

# Catalog releases

GitHub, GitLab, and GitVerse build a release from the commit referenced by one annotated tag. Each platform publishes the Git snapshot as `repo-templates-v{SemVer}.tar.gz` with a checksum file. A `+` in build metadata becomes `_` in the archive filename. The tag and release title retain the original SemVer.

The checksum file is named `SHA256SUMS` on GitHub and GitLab and `SHA256SUMS.txt` on GitVerse, whose API requires a file extension. The file contents are identical on all three platforms. [GitVerse attachment naming rules](https://gitverse.ru/docs/developers/public-api/releases/api-post-releases-assets)

## Platform setup

| Platform | Release prerequisites |
| --- | --- |
| GitHub | Enable Actions. The job runs Make and Docker Compose, publishes assets from a draft, and generates a provenance attestation. [Verify the attestation](../github_EN/) |
| GitLab | Enable CI/CD, a Docker runner, and the Package Registry. The job uploads files to the Generic Package Registry and publishes links to them in the release. Both operations use `CI_JOB_TOKEN`. [Generic Package Registry](https://docs.gitlab.com/user/packages/generic_packages/) |
| GitVerse | Enable CI/CD in a regular repository and set `.gitverse/workflows/` as the preferred workflow path. Add a `REPO_RELEASE_TOKEN` secret containing a token with repository write access. The job passes it to the script as `GITVERSE_API_TOKEN` and uses the `ubuntu-latest` cloud runner. [CI/CD settings](https://gitverse.ru/docs/cicd/faq/) · [Release token](https://gitverse.ru/docs/cicd/manuals/release-action/) |

## First and subsequent releases

1. Deliver the commit containing the release configuration and the matching `VERSION` to GitHub, GitLab, and GitVerse.
2. From the catalog root, create one annotated tag. Use `v1.0.0` for the first release and replace `COMMIT_SHA` with the commit hash. Push only that tag to each remote.

   ```shell
   git tag -a v1.0.0 COMMIT_SHA -m "repo-template 1.0.0"
   git push github refs/tags/v1.0.0
   git push gitlab refs/tags/v1.0.0
   git push gitverse refs/tags/v1.0.0
   ```

3. On each platform, confirm the tag points to the same commit, CI passed, and both assets are available. Download the assets to the same directory and run `sha256sum -c SHA256SUMS` (use `sha256sum -c SHA256SUMS.txt` on GitVerse). The SHA-256 value must agree across all three platforms.

If an upload is interrupted, retry the job for the same tag. CI checks existing files and uploads missing ones. A conflicting tag or checksum stops the job. GitHub and GitVerse publish the draft after verifying both assets. GitLab creates the release after verifying the files in its registry.
