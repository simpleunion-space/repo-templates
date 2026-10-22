---
title: "Python-инструменты"
lang: ru
---

# Python-инструменты

Публичные команды запускаются из корня через `make -f make/Makefile <цель>`. Python-файлы ниже вызываются Make, Compose, CI и тестами.

## Каталог

| Путь | Назначение |
| --- | --- |
| `tools/generators/generate_repository.py` | Собирает и публикует дерево обычного или именованного проекта. |
| `tools/generators/manifest.py` | Проверяет версию и рецепт и формирует `templates.json`. |
| `tools/generators/named.py` | Собирает именованные компоненты и переносит требования на их конечные пути. |
| `tools/generators/release.py` | Воспроизводит локальный SemVer-тег его собственным генератором. |
| `tools/generators/update_repository.py` | Планирует обновление, применяет его и восстанавливает прерванные операции. |
| `tools/generators/adoption_manifest.py` | Проверяет исторические записи подключения. Для выпусков используется `templates.json`. |
| `tools/build_catalog.py` | Создаёт воспроизводимый архив, манифест и контрольные суммы. |
| `tools/scripts/build.py` | Собирает архив каталога и Jekyll-сайт. |
| `tools/scripts/verify_template.py` | Проверяет базовые требования к структуре и токены. |
| `tools/scripts/verify.py` | Проверяет обязательные файлы самого каталога после базовой проверки. |
| `tools/scripts/tests.py` | Запускает unittest, покрытие, Ruff и yamllint. |
| `tools/scripts/check_root_coverage.py` | Проверяет пороги покрытия Python-кода каталога. |
| `tools/scripts/run_compose.py` | Запускает сервисы проверки, сборки и тестов с учётом зависимостей Compose и сохраняет Markdown-отчёт. |
| `tools/scripts/release_workflow.py` | Сверяет тег и коммит CI, запускает проверки и готовит архив с контрольной суммой. |
| `tools/scripts/release_publish.py` | Загружает недостающие файлы релиза и сверяет их контрольные суммы на каждой площадке. |
| `tests/prepare_cli_offline_image.py` | Создаёт .NET-образ с Coverlet из локального пакета. |
| `tests/cli_smoke_e2e.py` | Проверяет запуск сгенерированного .NET CLI и его покрытие в Docker. |

Автоматические проверки в `tests/`:

| Файлы | Назначение |
| --- | --- |
| `test_templates.py`, `test_generator_paths.py` | Проверяют состав профилей, композицию, контракт и безопасность путей. |
| `test_contract_rename.py`, `test_base_build_ignore.py` | Проверяют имена токенов и игнорирование артефактов Git. |
| `test_make_portable.py`, `test_named_entrypoints.py` | Проверяют Make, передачу аргументов и выбор конфигурации и сервисов Compose. |
| `test_named_generator.py`, `test_named_dotnet.py`, `test_named_python.py`, `test_named_unity.py` | Проверяют именованные профили и их результаты для каждой ветки и Unity. |
| `test_versioned_update.py`, `test_adoption_manifest.py` | Проверяют SemVer-обновление и прежние записи подключения. |
| `test_build_catalog.py`, `test_root_coverage.py` | Проверяют воспроизводимость архива и пороги покрытия. |
| `test_cli_smoke_coverage.py`, `test_coverage_integration.py` | Проверяют инструментирование CLI и полноту покрытия .NET и Python. |
| `test_roadmap_contract.py`, `test_ansible_local_vm_contract.py` | Проверяют контракт Roadmap и документации Local VM. |
| `test_release_workflow.py` | Проверяет теги, повторяемость архива, конфликты и возобновление загрузки файлов релиза. |

## Сгенерированные проекты

Имена без каталога относятся к `tools/scripts/`. Дочерний профиль наследует инструменты родителя.

| Профиль | Назначение |
| --- | --- |
| `base` | `verify_template.py` проверяет локальный контракт, `verify.py` запускает проверку, `tests.py` сообщает о ненастроенных тестах, `run_compose.py` выполняет задачи с отчётом. `tools/coverage/gate.py` проверяет сводное покрытие Cobertura. `make/common.mk` вызывает Compose напрямую для `up/down` и запускает сборку при наличии её Compose-файла. |
| `net` | `verify.py` проверяет solution и конфигурацию SDK, `build.py` собирает компоненты, `tests.py` проверяет форматирование и запускает тесты. В `tools/coverage/` `run.py` собирает результаты, `gate.py` проверяет пороги, `merge.py` объединяет отчёты, `cli_smoke.py` запускает CLI под Coverlet, `cli_target.py` фиксирует запуск инструментируемого процесса. |
| `net-cliapp` | Генератор указывает путь к `.csproj` и ожидаемый вывод каждого CLI в `tools/coverage/policy.json`. Общий раннер сверяет список с `templates.json`, запускает отдельный Coverlet smoke-тест для каждого CLI и объединяет результаты с unit-тестами. |
| `net-unity` | `compose_environment.py` читает ULF на хосте, `run-unity.py` активирует и возвращает лицензию. `unity_project.py` готовит копию для `build-unity.py` и `tests-unity.py`. `verify-unity.py` проверяет каркас, `verify-unity-results.py` проверяет XML. |
| `python` | `verify.py` проверяет размещение компонентов и тестов, `build.py` собирает wheel и sdist, `tests.py` запускает Ruff и тесты, `install_runtime.py` устанавливает приложение и выбранную локальную библиотеку. В `tools/coverage/` `run.py` запускает pytest, `pytest_plugin.py` отслеживает пропуски, `gate.py` проверяет полноту и пороги покрытия. |
| `mkdocs-site` | `verify.py` проверяет каркас сайта, `build.py` собирает сайт, `tests.py` выполняет временную строгую сборку и unittest. |
| `roadmap` | `verify.py` запускает проверку Roadmap, `check-roadmap.py` проверяет ссылки и якоря, `tests.py` запускает unittest, `check_coverage.py` проверяет покрытие валидатора. |
| `ansible` | `verify.py` проверяет каркас Ansible, `tests.py` запускает unittest и `ansible-lint`. |
| `salt` | `verify.py` проверяет каркас Salt, `tests.py` запускает unittest и `salt-lint`. |
