# Каталог шаблонов репозиториев

Этот каталог содержит нейтральный базовый шаблон и профильные overlays в `src`. Новый репозиторий создаётся из `base-tmpl`, одного основного профиля и дополнительных профилей одной ветки .NET или Python.

## Шаблоны

| Каталог | Назначение |
| --- | --- |
| src/base-tmpl | Общая документация, правила безопасности и базовая структура. |
| src/net-tmpl | Общая .NET 10 основа: настройки SDK, solution и центральное управление пакетами без компонентов. |
| src/net-library-tmpl | Подключаемая библиотека `*.Core` и парный xUnit-проект. |
| src/net-cliapp-tmpl | .NET CLI-приложение со smoke-тестом запуска. |
| src/net-apiapp-tmpl | ASP.NET Core HTTP API и integration-тест. |
| src/net-webapp-tmpl | ASP.NET Core Razor Pages приложение и integration-тест. |
| src/net-workerapp-tmpl | Долгоживущее .NET Worker-приложение без API и UI. |
| src/net-desktopapp-tmpl | Кроссплатформенное Avalonia-приложение; GUI запускается на хосте. |
| src/net-unity-tmpl | Unity-клиент под собственным Editor, совместимый с .NET-профилями. |
| src/mkdocs-site-tmpl | Сайт документации на MkDocs Material, не Python-пакет. |
| src/roadmap-tmpl | Планы и проверка локальных ссылок. |
| src/python-tmpl | Общая Python-основа с pytest, Ruff и общими скриптами. |
| src/python-library-tmpl | Подключаемая Python-библиотека. |
| src/python-cliapp-tmpl | CLI-приложение на Typer. |
| src/python-apiapp-tmpl | HTTP API на Django REST Framework. |
| src/python-webapp-tmpl | HTML-приложение на Django. |
| src/python-workerapp-tmpl | Долгоживущий Python Worker без очередей. |
| src/iac-base-tmpl | Инструмент-независимая база IaC. |
| src/ansible-tmpl | Ansible поверх IaC-базы. |
| src/salt-tmpl | Salt поверх IaC-базы. |

## Создание проекта

Из корня каталога на Windows, Linux и macOS запустите `make -f make/Makefile generate PROFILE=base NAME=Demo DESTINATION=.tmp/demo`. Для команд Make нужны Python 3.12 и Docker Compose. `PYTHON` позволяет выбрать интерпретатор. Git при генерации не инициализируется.

Версия каталога хранится в `VERSION`. Генератор записывает версии профилей, параметры и итоговые требования к путям в корневой `templates.json`. Для воспроизведения локального Git-тега выпуска задайте `CATALOG_VERSION`.

Для .NET-профилей `DOTNET_SDK_VERSION` выбирает SDK ветки `10.0` для `global.json` и Docker, а `TARGET_FRAMEWORK` принимает `net10.0`. Для Python-профилей `PYTHON_VERSION` задаёт образ, минимальную версию компонентов и цель Ruff.

Команды обновления описаны в [инструкции](docs/template-update.md).

Профили одной ветки .NET или Python объединяются через `PROFILE` и список `WITH_PROFILES` через запятую. Общая основа применяется один раз. Пример: `PROFILE=net-apiapp WITH_PROFILES=net-webapp,net-workerapp,net-library`. Ansible и Salt создаются отдельно.

Для именованных компонентов задайте `COMPONENTS` списком `профиль=имя` через запятую. См. [примеры](docs/experimental-generator.md).

`net-library` подключается к выбранным .NET приложениям через `ProjectReference`, только если профиль выбран явно. `net-unity` использует Unity Editor и не получает автоматическую ссылку на `net-library`. `python-library` автоматически устанавливается и импортируется Python-приложениями, когда выбран вместе с ними. Python API и Web работают как отдельные Django-сервисы; Worker работает отдельным процессом. Django-заготовки не добавляют моделей, миграций или внешнюю базу данных.

Имя API задаётся через `APIAPP_NAME`, имя Worker — через `WORKERAPP_NAME`. Значения по умолчанию — `<имя>.Api` и `<имя>.WorkerApp`. При генерации .NET через `PROFILE` параметры `NAME`, `APIAPP_NAME` и `WORKERAPP_NAME` должны начинаться с латинской буквы и состоять из корректных C#-идентификаторов, разделённых точками. Например, `Company.Product` допустимо.

## VS Code и .NET solution

Каждый создаваемый репозиторий получает root-файл `{{PRJ_NAME}}.code-workspace`: он открывает текущую папку, исключает производные каталоги из проводника, поиска и watcher, а также предлагает расширения для выбранного профиля. Рекомендации не устанавливают расширения и не запускают сборку. У .NET-профилей файл `{{PRJ_NAME}}.slnx` расположен в корне создаваемого репозитория; проекты остаются в `src/` и `tests/`.

`make -f make/Makefile verify`, `make -f make/Makefile tests` и `make -f make/Makefile build` запускают сервисы выбранных .NET-компонентов. `net-unity` использует Unity `6000.3.28f1` по умолчанию. Для контейнерных сборок и тестов нужен соответствующий образ GameCI, файл Unity Personal на хосте и данные Unity ID. Явный путь к ULF задаётся через `UNITY_LICENSE_FILE`. Для нативной сборки используйте установленный Unity Editor с модулем целевой платформы. iOS требует macOS и Xcode.

Русская документация обязательна; английская необязательна.

## Проверка каталога

Запустите `make -f make/Makefile verify`, `make -f make/Makefile tests` и
`make -f make/Makefile build`. Проверки охватывают манифесты, состав
сгенерированных профилей, обновление и линтеры. Сборка создаёт локальные
`builds/catalog/debug` и `builds/site/debug`: snapshot-архив каталога, manifest,
`SHA256SUMS` и Jekyll-сайт. Это не GitHub Release.

Во всех генерируемых репозиториях обязательны `src`, `make`, `tests`, `tools` и `docs`. `make -f make/Makefile verify` проверяет локальный контракт из `templates.json` и профильные правила. Для него достаточно файлов самого проекта и образа проверки. Компоненты размещаются в парных каталогах `src/` и `tests/`, а артефакты сборок — в `builds/<component>/<config>`. `tools/docker/compose.yaml` получают .NET API/Web/Worker, Python API/Web/Worker и MkDocs preview.

Корень `repo-template` сам соответствует обязательному контракту `base-tmpl`. Его расширения — `src/*-tmpl`, каталоговые unittest, генераторы в `tools/generators/` и root-only `.github`; `builds/catalog/debug` и `builds/site/debug` создаются только локальной сборкой и не отслеживаются Git. Root-only также остаются расширенные Docker-инструменты, `.yamllint`, GitHub Pages/Release/Issue/PR-конфигурация и Jekyll-документация; они не переносятся в создаваемые репозитории.
Подробные правила работы агентов описаны в AGENTS.md.

## Площадки

Документация из `docs/` публикуется средствами GitHub Pages, GitLab Pages и GitVerse Pages. [Настройка площадок](docs/hosting.md)

На GitVerse и GitFlic откройте нужный Markdown-шаблон и скопируйте его в описание. GitLab предлагает те же шаблоны при создании задачи или запроса на слияние.

[Фича](.gitlab/issue_templates/Feature.md) · [Баг](.gitlab/issue_templates/Bug.md) · [Запрос на слияние](.gitlab/merge_request_templates/Default.md)

На GitHub выберите **Feature request** или **Bug report** при создании Issue. Для Pull Request подставляется двуязычный чеклист. [Формы GitHub](docs/github.md)

Отправка одного аннотированного SemVer-тега `vX.Y.Z` на GitHub, GitLab и GitVerse запускает сборку и публикацию релиза на каждой из этих площадок. [Инструкция выпуска](docs/releases.md)

Профиль `roadmap` содержит проверки структуры и локальных ссылок; см. `src/roadmap-tmpl/AGENTS.md`.

Единые цели Make — `help`, `verify`, `build`, `tests`, `up` и `down`. `build` использует профильный Compose-файл сборки или `BUILD_COMPOSE_FILE`. Без файла сборка неприменима. `CONFIG=Release` выбирает Release вместо Debug. `up/down` напрямую вызывают Compose для `local`, а `ENV=local_docker` выбирает режим с пересборкой при запуске. Команды каталога — `generate`, `update-plan`, `update-apply` и `update-recover`.

Итоговые отчёты хранятся в reports/<проверка>/<прогон>/report.md. Технические XML, JSON и логи сохраняются в .tmp/. Local VM описан в профиле Ansible как опция, которую реализует владелец стенда.
