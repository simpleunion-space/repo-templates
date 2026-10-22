# Профиль Salt


Workspace использует общие рекомендации `editorconfig.editorconfig` и `redhat.vscode-yaml`; он не запускает state.apply или salt-lint автоматически.
Профиль создаёт `src/states` и `src/pillar` поверх IaC-базы. В `tests/` можно добавлять Python unit-тесты: команда `tests` запускает `unittest discover`, если тестовые файлы присутствуют, затем salt-lint в Docker. `build` не создаётся, поскольку Salt не имеет сборки. Проверка не запускает state.apply или внешние операции.
