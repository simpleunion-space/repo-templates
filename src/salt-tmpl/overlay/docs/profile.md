# Профиль Salt


Workspace использует общие рекомендации `editorconfig.editorconfig` и `redhat.vscode-yaml`; он не запускает state.apply или salt-lint автоматически.
Профиль создаёт `src/states` и `src/pillar` поверх IaC-базы. Удалите `.gitkeep` из каталогов, когда добавите в них файлы. Команда `tests` находит Python unittest во вложенных каталогах `tests/` и проверяет `.sls` из `src/states` и `src/pillar` через salt-lint в Docker. Пустая коллекция из существующих тестовых файлов и коллекция из одних пропусков приводят к ошибке. Если нет ни тестовых файлов, ни `.sls`, отчёт показывает `SKIP`. Цель `build` сообщает о неприменимости.
