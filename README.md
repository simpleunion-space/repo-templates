# Каталог шаблонов репозиториев

Этот каталог содержит нейтральный базовый шаблон и профильные overlays в `src`. Новый репозиторий создаётся из `base-template` и одного конечного профиля.

## Шаблоны

| Каталог | Назначение |
| --- | --- |
| src/base-template | Общая документация, правила безопасности и базовая структура. |
| src/net-template | .NET 10 solution, библиотека и unit-тесты. |
| src/net-cliapp-template | CLI-приложение .NET поверх библиотеки net. |
| src/net-workerapp-template | Долгоживущее .NET Worker-приложение поверх библиотеки net. |
| src/net-webapp-template | Razor Pages-приложение .NET поверх библиотеки net. |
| src/net-desktopapp-template | Кроссплатформенное Avalonia-приложение поверх библиотеки net. |
| src/python-template | Python-пакет в src с pytest и Ruff. |
| src/unity-template | Unity-клиент на C# с EditMode-тестами. |
| src/iac-base-template | Инструмент-независимая база IaC. |
| src/ansible-template | Ansible поверх IaC-базы. |
| src/salt-template | Salt поверх IaC-базы. |

## Создание проекта

На Windows запустите `make/New-RepositoryFromTemplate.ps1`; на Linux и macOS — `make/New-RepositoryFromTemplate.sh`. Оба генератора принимают профиль, имя и пустой каталог назначения, собирают и проверяют результат во внутреннем temporary-каталоге, а затем публикуют готовое дерево без перезаписи пользовательских файлов. Они не инициализируют Git и не запускают внешние команды. Для Linux и macOS доступен фасад `make -f make/Makefile generate-bash`; для Windows — `generate-powershell`.

## VS Code и .NET solution

Каждый создаваемый репозиторий получает root-файл `{{PROJECT_NAME}}.code-workspace`: он открывает текущую папку, исключает производные каталоги из проводника, поиска и watcher, а также предлагает расширения для выбранного профиля. Рекомендации не устанавливают расширения и не запускают сборку. У .NET-профилей файл `{{PROJECT_NAME}}.slnx` расположен в корне создаваемого репозитория; проекты остаются в `src/` и `tests/`.

## Проверка каталога

Запустите `docker compose -f tools/docker/verify.yaml run --rm verify` для
base preflight и статического контракта каталога,
`docker compose -f tools/docker/tests.yaml run --rm tests` для unittest и
линтеров, затем `docker compose -f tools/docker/build.yaml run --rm build`.
Проверка сопоставляет результаты PowerShell и Bash во временных каталогах, не
выполняя сборку созданных проектов. Build создаёт локальные
`build/catalog` и `build/site`: snapshot-архив каталога, manifest,
`SHA256SUMS` и Jekyll-сайт. Это не GitHub Release.

Во всех генерируемых репозиториях обязательны `src`, `make`, `tests` и `tools`; `docs` и `build` опциональны. Опциональный каталог создаётся только при наличии настоящих файлов, а `.gitkeep` не считается содержимым. .NET, Python и Unity поддерживают одноимённые src/tests-компоненты; IaC, Ansible и Salt оставляют tests пустым с `.gitkeep`. `build/<component>` обязателен только у .NET, Python и Unity. Docker Compose — единственный источник поведения для `verify`, `build` и `tests`; `tools/docker/compose.yaml` добавляют только профили с долгоживущим runtime-сервисом. На Windows, Linux и macOS проверки запускаются командами Compose, а `tools/scripts/*.sh` служат внутренними entrypoint-ами контейнеров.

Корень `repo-template` сам соответствует обязательному контракту `base-template`. Его расширения — `src/*-template`, каталоговые unittest, генераторы в `make/` и root-only `.github`; `build/catalog` и `build/site` создаются только локальной сборкой и не отслеживаются Git. Root-only также остаются расширенные Docker-инструменты, `.yamllint`, GitHub Pages/Release/Issue/PR-конфигурация и Jekyll-документация; они не переносятся в создаваемые репозитории.
Подробные правила работы агентов описаны в AGENTS.md.

## GitHub

GitHub-интеграция относится только к этому каталогу, а не к `src/*-template` и не к создаваемым репозиториям. `Documentation Pages` собирает и публикует `docs/` из `master` либо при ручном запуске. Push полного SemVer-тега `vX.Y.Z`, включая prerelease и build metadata, запускает Compose-проверки, создаёт или продолжает draft GitHub Release с архивом каталога и публикует его после provenance attestation. Публикация в NuGet, PyPI или инфраструктуру отсутствует.

Для pull request используйте двуязычный ручной checklist в `.github/PULL_REQUEST_TEMPLATE.md`: обязательных GitHub checks нет. Для обратной связи доступны только двуязычные Issue Forms: bug report и feature request. Свободные Issues отключены, labels и автоматическая маршрутизация не используются. Владелец один раз выбирает `GitHub Actions` как source GitHub Pages; подробности Pages, релизов и форм — в [docs/github.md](docs/github.md).
