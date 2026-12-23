# Code Style

Formatting is defined by `.editorconfig` and `.gitattributes`. Use UTF-8, LF, a final newline, and space indentation.

Catalog and template tools use Python and Compose. Public Make commands behave consistently on Windows, Linux, and macOS.

For .NET, Python, and Unity, maintain a matching `tests/<component>` for every `src/<component>`. IaC, Ansible, and Salt place tests directly in `tests/`. Add `builds/<component>/<config>` only when a profile manifest declares it required or it is an actual build result.

Name regular YAML configuration with the `.yaml` extension. Exceptions are GitHub Issue Forms, which use GitHub's required `.yml` extension, and Jekyll's `docs/_config.yml`. Keep the PR checklist bilingual Markdown. These files are not part of templates.
