---
title: Hosting setup
lang: en
---

# Hosting setup

The site is built from `docs/` in the `repo-template` catalog. The settings below apply to the catalog repository.

| Platform | Feature and bug | Merge request |
| --- | --- | --- |
| GitHub | Select **Feature request** or **Bug report** when opening an issue. | GitHub fills in `.github/PULL_REQUEST_TEMPLATE.md`. |
| GitLab | Select `Feature` or `Bug` when creating an issue. | GitLab fills in `Default.md` from `.gitlab/merge_request_templates/` on the default branch. [GitLab templates](https://docs.gitlab.com/user/project/description_templates/) |
| GitVerse | Open the Markdown template from the root README and copy it into the description. | Copy the shared checklist linked in the README. |
| GitFlic | Open the Markdown template from the root README and copy it into the description. | In the merge request settings, paste `.gitlab/merge_request_templates/Default.md` into the **Description template** field and save. [Merge request settings](https://docs.gitflic.ru/latest/project/merge_settings/) |

## Publishing the documentation

- **GitHub.** Select **Settings → Pages → GitHub Actions**. The Pages workflow builds `docs/` on updates to the default branch or on manual dispatch. [GitHub publishing and releases](../github_EN/)
- **GitLab.** Enable CI/CD and give the project access to a Docker runner. On updates to the default branch, the `deploy-pages` job builds `docs/` and publishes `builds/site/release`. The site URL is available under **Deploy → Pages**. [GitLab Pages](https://docs.gitlab.com/user/project/pages/)
- **GitVerse.** Use a regular public repository with CI/CD enabled. In **Settings → Pages**, enable Pages, select **Branch**, and choose the default branch and `/docs`. GitVerse builds and publishes the site after saving and on subsequent updates to the selected branch. [GitVerse Pages quick start](https://gitverse.ru/docs/pages/quick-start/)

After publishing, open the URL shown in the platform settings, switch languages, and visit the architecture page. The site uses relative links so it works at both a domain root and a project prefix.

Publishing the catalog archive uses a separate tag-triggered configuration. [Catalog releases](../releases_EN/)
