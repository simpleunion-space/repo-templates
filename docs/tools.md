---
title: "Python-инструменты"
lang: ru
---

# Python-инструменты

Публичные команды запускаются из корня через `make -f make/Makefile <цель>`. Python-файлы ниже вызываются Make, Compose и тестами.

## Каталог

| Путь | Назначение |
| --- | --- |
| `tools/generators/generate_all.py` | Генерирует все 22 проекта во временной папке и заменяет `builds/projects/` после успешной генерации. |
| `tools/generators/profile_sets.py` | Задаёт общие наборы профилей и параметры генерации для `generate-all` и `tests FULL=1`. |
| `tools/generators/generate_repository.py` | Собирает и публикует дерево обычного или именованного проекта. |
| `tools/generators/manifest.py` | Проверяет версию и рецепт и формирует `templates.json`. |
| `tools/generators/named.py` | Собирает именованные компоненты и переносит требования на их конечные пути. |
| `tools/generators/release.py` | Воспроизводит локальный SemVer-тег его собственным генератором. |
| `tools/generators/update_repository.py` | Планирует обновление, применяет его и восстанавливает прерванные операции. |
| `tools/build_catalog.py` | Создаёт воспроизводимый архив отслеживаемых Git файлов и манифест версий каталога. |
| `tools/scripts/build.py` | Определяет состав архива на хосте, запускает сборку архива каталога и Jekyll-сайта в Compose. |
| `tools/scripts/build_output.py` | Публикует подготовленные результаты сборки и восстанавливает их после прерывания. Используется в каталоге и профилях. |
| `tools/scripts/layout.py` | Управляет временными папками и блокировками в `builds/tmp/`, пишет последний отчёт команды и проверяет перенос в `builds/legacy/`. |
| `tools/scripts/template_paths.py` | Проверяет переносимость путей, исключает локальные файлы и обрабатывает длинные пути Windows. |
| `tools/scripts/template_receipt.py` | Проверяет и нормализует templates.json проекта, включая записи прежних выпусков. |
| `tools/scripts/verify_template.py` | Проверяет базовые требования к структуре и токены. |
| `tools/scripts/verify.py` | Проверяет обязательные файлы самого каталога после базовой проверки. |
| `tools/scripts/tests.py` | Запускает unittest, покрытие, Ruff и yamllint. |
| `tools/checks/profile_matrix.py` | Запускает полный локальный прогон профилей и собирает сводный отчёт. |
| `tools/checks/check_progress.py` | Сверяет отчёты и коды возврата текущего прогона для 15 этапов и всех 22 проектов. |
| `tools/checks/ci_checks.py` | Выполняет дополнительные локальные проверки компонентов, нативной переносимости и runtime перед выпуском. |
| `tools/checks/check_root_coverage.py` | Проверяет пороги покрытия Python-кода каталога. |
| `tools/scripts/run_compose.py` | Запускает задачи Compose и профильные задачи хоста, сохраняет общий Markdown-отчёт. |
| `tools/release/release_workflow.py` | Готовит TAR.GZ и ZIP, сверяет отчёты, заменяет комплект после успешной проверки и координирует публикацию. |
| `tools/release/release_publish.py` | Проверяет обе площадки до первой записи, загружает недостающие архивы, сверяет вложения и возобновляет публикацию. |
| `tools/release/release_config.py` | Проверяет Git remotes, формирует HTTPS-адреса для чтения тегов и читает токены REST API. |
| `tools/release/release_pages.py` | Проверяет обязательные двуязычные страницы, ссылки, якоря, ресурсы и версии CHANGELOG при подготовке выпуска. |
| `tools/release/release_verify.py` | Сверяет опубликованные архивы обеих площадок и проверяет сайты по временной сборке Jekyll из тега. |
| `tools/scripts/build_inputs.py` | Копирует обычные входные файлы в staging, исключая локальное состояние и секреты. |
| `tests/prepare_cli_offline_image.py` | Создаёт .NET-образ с Coverlet из локального пакета. |
| `tests/cli_smoke_e2e.py` | Проверяет запуск сгенерированного .NET CLI и его покрытие в Docker. |

Автоматические проверки в `tests/`:

| Файлы | Назначение |
| --- | --- |
| `test_generate_all.py` | Проверяет состав 22 проектов, замену набора, обработку сбоя и перенос прежних результатов. |
| `test_templates.py`, `test_generator_paths.py` | Проверяют состав профилей, композицию, контракт и безопасность путей. |
| `test_contract_rename.py`, `test_base_build_ignore.py` | Проверяют имена токенов и игнорирование артефактов Git. |
| `test_make_portable.py`, `test_named_entrypoints.py` | Проверяют Make, передачу аргументов и выбор конфигурации и сервисов Compose. |
| `test_named_generator.py`, `test_named_dotnet.py`, `test_named_python.py`, `test_named_unity.py` | Проверяют именованные профили и их результаты для каждой ветки и Unity. |
| `test_versioned_update.py` | Проверяет SemVer-обновление и восстановление после прерываний. |
| `test_build_catalog.py`, `test_root_coverage.py` | Проверяют воспроизводимость архива и пороги покрытия. |
| `test_cli_smoke_coverage.py`, `test_coverage_integration.py` | Проверяют инструментирование CLI и полноту покрытия .NET и Python. |
| `test_roadmap_contract.py`, `test_ansible_local_vm_contract.py` | Проверяют контракт Roadmap и документации Local VM. |
| `test_release_workflow.py` | Проверяет теги, соответствие ZIP и TAR.GZ, повтор подготовки, конфликты и восстановление после обрыва загрузки. |
| `test_release_pages.py` | Проверяет состав локально собранного сайта, языки и версии CHANGELOG на фикстурах. |
| `test_release_verification.py` | Проверяет сверку архивов и изолированную сборку документации из тега, включая проверку без локального комплекта. |

## Сгенерированные проекты

Имена без каталога относятся к `tools/scripts/`. Дочерний профиль наследует инструменты родителя.

| Профиль | Назначение |
| --- | --- |
| `base` | `verify_template.py` и `template_receipt.py` проверяют локальный контракт. `verify.py` запускает проверку. `tests.py` и `run_unit_tests.py` ищут unittest во вложенных каталогах; каждый найденный модуль должен содержать пройденный тест, каркас без тестовых файлов даёт `SKIP`. `run_compose.py` выполняет задачи с отчётом. `build_inputs.py` фильтрует входы сборок. `tools/coverage/gate.py` проверяет сводное покрытие Cobertura. `make/common.mk` вызывает Compose напрямую для `up/down`. |
| `net` | `verify.py` проверяет solution и конфигурацию SDK, `build.py` собирает компоненты, `tests.py` проверяет форматирование и запускает тесты. В `tools/coverage/` `run.py` собирает результаты, `gate.py` проверяет пороги, `merge.py` объединяет отчёты, `cli_smoke.py` запускает CLI под Coverlet, `cli_target.py` фиксирует запуск инструментируемого процесса. |
| `net-cliapp` | Генератор указывает путь к `.csproj` и ожидаемый вывод каждого CLI в `tools/coverage/policy.json`. Общий раннер сверяет список с `templates.json`, запускает отдельный Coverlet smoke-тест для каждого CLI и объединяет результаты с unit-тестами. |
| `net-unity` | `native_tasks.py` запускает Unity CLI на временной копии, которую подготавливает `unity_project.py`. `unity_credentials.py` читает ключи из локального файла. `verify-unity.py` проверяет каркас, `verify-unity-results.py` проверяет XML. |
| `python` | `verify.py` проверяет компоненты, тесты и метаданные с помощью `package_metadata.py`. `build.py` собирает wheel и sdist, `tests.py` запускает Ruff, покрытие и отдельные проверки установки пакетов, `install_runtime.py` устанавливает приложение и выбранную локальную библиотеку. В `tools/coverage/` `run.py` запускает pytest, `pytest_plugin.py` отслеживает пропуски, `gate.py` проверяет полноту и пороги покрытия. |
| `mkdocs-site` | `verify.py` проверяет каркас сайта, `build.py` собирает сайт, `tests.py` выполняет временную строгую сборку и unittest. |
| `roadmap` | `verify.py` запускает проверку Roadmap, `check-roadmap.py` проверяет ссылки и якоря, `tests.py` запускает unittest, `check_coverage.py` проверяет покрытие валидатора. |
| `ansible` | `verify.py` проверяет каркас Ansible, `tests.py` запускает unittest и `ansible-lint`. |
| `salt` | `verify.py` проверяет каркас Salt, `tests.py` запускает unittest и `salt-lint` для `src/states` и `src/pillar`. |
