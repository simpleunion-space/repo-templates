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

Из корня каталога на Windows, Linux и macOS запустите `make -f make/Makefile generate PROFILE=base NAME=Demo DESTINATION=builds/demo`. Генерация использует Python 3.11 или новее на хосте. Для контейнерных задач нужен Docker Compose. `PYTHON` позволяет выбрать интерпретатор. Git при генерации не инициализируется.

Чтобы посмотреть все 20 профилей и наборы `net-all` и `python-all`, запустите `make -f make/Makefile generate-all`. Проекты появятся в `builds/projects/`. Достаточно Make и Python. Команда пропускает сборку, тесты и чтение `.env`. При успешной генерации команда **заменяет все 22 проекта**, включая ручные правки. Сохраняйте свои изменения за пределами `builds/projects/`. При сбое генерации прежний набор остаётся доступен.

Перед переходом на 1.1.3 завершите активные задачи и выполните `make -f make/Makefile layout-migrate`. Первая команда с результатами также проверяет структуру. Прежние результаты сохраняются в `builds/legacy/`, каталог `builds/.work/` переносится целиком в `builds/legacy/work/`. Если перенос остановился, устраните указанный конфликт и повторите команду. Корневая `.tmp/` выделена для ассистента и остаётся на месте.

Версия каталога хранится в `VERSION`. Генератор записывает версии профилей, применимые параметры и итоговые требования к путям в корневой `templates.json`. Для воспроизведения локального Git-тега выпуска задайте `CATALOG_VERSION`.

[История изменений каталога](CHANGELOG.md) · [Changelog in English](CHANGELOG_EN.md)

Для .NET-профилей `DOTNET_SDK_VERSION` выбирает SDK ветки `10.0` для `global.json` и Docker, а `TARGET_FRAMEWORK` принимает `net10.0`. Для Python-профилей `PYTHON_VERSION` задаёт образ, минимальную версию компонентов и цель Ruff.

Команды обновления описаны в [инструкции на GitHub Pages](https://simpleunion-space.github.io/repo-templates/template-update/) и [на GitVerse Pages](https://simpleunion-space.gitverse.site/repo-templates/template-update/).

Профили одной ветки .NET или Python объединяются через `PROFILE` и список `WITH_PROFILES` через запятую. Общая основа применяется один раз. Пример: `PROFILE=net-apiapp WITH_PROFILES=net-webapp,net-workerapp,net-library`. Ansible и Salt создаются отдельно.

Для именованных компонентов задайте `COMPONENTS` списком `профиль=имя` через запятую. [Примеры на GitHub Pages](https://simpleunion-space.github.io/repo-templates/experimental-generator/) · [На GitVerse Pages](https://simpleunion-space.gitverse.site/repo-templates/experimental-generator/)

`net-library` подключается к выбранным .NET приложениям через `ProjectReference`, только если профиль выбран явно. `net-unity` использует Unity Editor и не получает автоматическую ссылку на `net-library`. `python-library` автоматически устанавливается и импортируется Python-приложениями, когда выбран вместе с ними. Python API и Web работают как отдельные Django-сервисы; Worker работает отдельным процессом. Django-заготовки не добавляют моделей, миграций или внешнюю базу данных.

Имя API задаётся через `APIAPP_NAME`, имя Worker — через `WORKERAPP_NAME`. Значения по умолчанию — `<имя>.Api` и `<имя>.WorkerApp`. При генерации .NET через `PROFILE` параметры `NAME`, `APIAPP_NAME` и `WORKERAPP_NAME` должны начинаться с латинской буквы и состоять из корректных C#-идентификаторов, разделённых точками. Например, `Company.Product` допустимо.

## VS Code и .NET solution

Откройте каталог через `repo-template.code-workspace`. В проводнике видны результаты в `builds/`, временная папка `builds/tmp/` скрыта. Поиск и отслеживание изменений исключают весь `builds/`.

Каждый создаваемый репозиторий получает root-файл `{{PRJ_NAME}}.code-workspace`: он открывает текущую папку, исключает производные каталоги из проводника, поиска и watcher, а также предлагает расширения для выбранного профиля. Рекомендации не устанавливают расширения и не запускают сборку. У .NET-профилей файл `{{PRJ_NAME}}.slnx` расположен в корне создаваемого репозитория; проекты остаются в `src/` и `tests/`.

`make -f make/Makefile verify`, `make -f make/Makefile tests` и `make -f make/Makefile build` запускают задачи выбранных .NET-компонентов. Для `net-unity` сборку и EditMode выполняет Unity CLI на хосте с активированной лицензией Editor. По умолчанию используется Unity `6000.3.28f1`. Сервисная учётная запись задаётся через `UNITY_SERVICE_ACCOUNT_ID` и `UNITY_SERVICE_ACCOUNT_SECRET`. Для iOS нужны macOS и Xcode.

Русская документация обязательна; английская необязательна.

## Проверка каталога

Запустите `make -f make/Makefile verify`, `make -f make/Makefile tests` и
`make -f make/Makefile build`. Проверки охватывают манифесты, состав
сгенерированных профилей, обновление и линтеры. Сборка создаёт локальные
`builds/catalog/` и `builds/site/` с архивом каталога, манифестом версий и Jekyll-сайтом.
Локальный архив содержит актуальное содержимое отслеживаемых Git файлов. Новые файлы включаются после `git add`.

Для полного локального прогона сохраните ключи Unity в `.env` в корне каталога и запустите `make -f make/Makefile tests FULL=1`. В тот же файл добавляются API-токены публикации. Команда проверяет все одиночные профили, `net-all` и `python-all`, включая запуск Unity CLI на хосте. [Полный локальный прогон](https://simpleunion-space.github.io/repo-templates/development/#full-local-run)

Во всех генерируемых репозиториях обязательны `src`, `make`, `tests`, `tools` и `docs`. `make -f make/Makefile verify` проверяет локальный контракт из `templates.json` и профильные правила. Для него достаточно файлов самого проекта и образа проверки. Компоненты размещаются в парных каталогах `src/` и `tests/`, а артефакты сборок — в `builds/<component>/<config>`. `tools/docker/compose.yaml` получают .NET API/Web/Worker, Python API/Web/Worker и MkDocs preview.

Корень `repo-template` применяет базовый контракт в режиме каталога. Источники шаблонов находятся в `src/*-tmpl`, генераторы в `tools/generators/`, а каталоговые unittest запускаются `tools/scripts/tests.py`. Расширенные Docker-инструменты, `.yamllint`, конфигурация площадок и Jekyll-документация относятся к каталогу. Локальная сборка создаёт `builds/catalog/` и `builds/site/`.
Подробные правила работы агентов описаны в AGENTS.md.

## Площадки

[Участие в проекте](CONTRIBUTING.md) · [Сообщить об уязвимости](SECURITY.md)

Сайт документации собирается из `docs/`. Ссылки из Markdown работают и в исходниках, и на собранном сайте. [GitHub Pages](https://simpleunion-space.github.io/repo-templates/) · [GitVerse Pages](https://simpleunion-space.gitverse.site/repo-templates/)

На GitVerse откройте нужный Markdown-шаблон и скопируйте его в описание.

[Фича](docs/issue-templates/Feature.md) · [Баг](docs/issue-templates/Bug.md) · [Запрос на слияние](.github/PULL_REQUEST_TEMPLATE.md)

На GitHub выберите **Feature request** или **Bug report** при создании Issue. Для Pull Request подставляется двуязычный чеклист.

После коммита запустите `make -f make/Makefile release-prepare` и проверьте готовые материалы. Затем создайте SemVer-тег `vX.Y.Z` с версией из `VERSION`, отправьте исходники и тег вручную на GitHub и GitVerse и запустите `make -f make/Makefile release-publish TAG=vX.Y.Z`. Команда проверяет теги и существующие вложения на обеих площадках до загрузки отсутствующих архивов TAR.GZ и ZIP. Параметр `CHECK=1` выполняет эти проверки без публикации. Сайты собираются встроенными Pages из `master:/docs`. [Подготовка и публикация выпуска](https://simpleunion-space.github.io/repo-templates/development/#release-publishing)

Убедитесь, что в `reports/release-prepare.md` стоит `PASS`. В `builds/release/` хранится последний успешный комплект из TAR.GZ, ZIP, `summary.md`, `preparation.json` и `checks.json`. Сверьте номер прогона в `preparation.json`, `checks.json` и `summary.md`. Подготовка выполняет все проверки в чистой копии под `builds/tmp/`. После сбоя устраните причину и повторите команду с начала.

Профиль `roadmap` содержит проверки структуры и локальных ссылок; см. `src/roadmap-tmpl/AGENTS.md`.

Единые цели Make — `help`, `verify`, `build`, `tests`, `up` и `down`. Контейнерная сборка использует профильный Compose-файл или `BUILD_COMPOSE_FILE`. Unity CLI запускает сборку Unity на хосте. `CONFIG=Release` выбирает конфигурацию Release. `up/down` вызывают Compose, а `ENV=local_docker` включает пересборку при запуске. Команды каталога — `generate`, `generate-all`, `update-plan`, `update-apply`, `update-recover`, `release-prepare`, `release-publish` и `release-verify`. Подготовку по существующему тегу запускайте с `TAG`. После публикации выполните `release-verify TAG=vX.Y.Z`.

Команды каталога обновляют свои сводки в `reports/`. Откройте `verify.md`, `build.md`, `tests.md` или `full.md`. В созданных проектах сохраняются отчёты по прогонам и внутренние временные файлы. Local VM описан в профиле Ansible.
