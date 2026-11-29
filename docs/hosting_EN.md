---
title: Hosting setup
lang: en
---

# Hosting setup

The site is built from `docs/` in the `repo-template` catalog. The settings below apply to the catalog repository.

| Platform | Feature and bug | Merge request |
| --- | --- | --- |
| GitHub | Select **Feature request** or **Bug report** when opening an issue. | GitHub fills in `.github/PULL_REQUEST_TEMPLATE.md`. |
| GitVerse | Open the Markdown template from the root README and copy it into the description. | Copy the shared checklist linked in the README. |
| GitFlic | Open the Markdown template from the root README and copy it into the description. | In the merge request settings, paste the shared checklist from `.github/PULL_REQUEST_TEMPLATE.md` into the **Description template** field and save. [Merge request settings](https://docs.gitflic.ru/latest/project/merge_settings/) |

## Publishing the documentation

- **GitHub.** In **Settings → Pages**, select **Deploy from a branch**, the `master` branch, and the `/docs` folder. The built-in GitHub Pages pipeline publishes the site when `master` changes. [GitHub publishing and releases](../github_EN/)
- **GitVerse.** Use a regular public repository with CI/CD enabled. In **Settings → Pages**, enable Pages, select **Branch**, and choose the default branch and `/docs`. GitVerse builds and publishes the site after saving and on subsequent updates to the selected branch. [GitVerse Pages quick start](https://gitverse.ru/docs/pages/quick-start/)

After publishing, open the URL shown in the platform settings, switch languages, and visit the architecture page. The site uses relative links so it works at both a domain root and a project prefix.

Publishing the catalog archive uses a separate tag-triggered configuration. [Catalog releases](../releases_EN/)
