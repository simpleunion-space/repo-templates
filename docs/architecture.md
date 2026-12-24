---
title: "Архитектура каталога"
lang: ru
---

# Архитектура каталога

Шаблоны расположены в `src`. Профили образуют дерево:

```text
base
├── net
│   ├── net-library
│   ├── net-cliapp
│   ├── net-apiapp
│   ├── net-webapp
│   ├── net-workerapp
│   ├── net-desktopapp
│   └── net-unity
├── python
│   ├── python-library
│   ├── python-cliapp
│   ├── python-apiapp
│   ├── python-webapp
│   └── python-workerapp
├── mkdocs-site
├── roadmap
└── iac-base
    ├── ansible
    └── salt
```

`net` — общая .NET 10 основа: SDK, настройки, центральное управление пакетами и solution без компонентов. Любые .NET-компоненты можно выбрать вместе. `net-library` создаёт `*.Core`; приложения получают `ProjectReference` только при явном выборе библиотеки. `net-unity` использует Unity Editor и не получает ссылку на эту библиотеку автоматически.

`python` — общая основа pytest, Ruff и контейнерных скриптов без компонента. Каждый дочерний профиль создаёт свой проект с `pyproject.toml`, тестами и отдельным `builds/<component>/<config>`. Компоненты можно выбирать в любом сочетании. Если вместе с приложением выбран `python-library`, генератор добавляет импорт библиотеки, а тестовые и runtime-контейнеры устанавливают оба локальных проекта. Без библиотеки приложение остаётся самостоятельным.

Make принимает `PROFILE` и список `WITH_PROFILES` через запятую. Общие цепочки родителей применяются один раз. Можно явно включить `net` или `python` вместе с дочерними профилями. Несовместимые комбинации, повторный выбор, конфликты файлов, версий NuGet или Compose-служб завершаются ошибкой до публикации.

Профили наследуются по `parentProfile`. Overlay и fragments применяются после родителя. Генератор разрешает параметры в `pathRequirements` и сохраняет итог в `templates.json` в поле `contract.pathRequirements`. Сгенерированный репозиторий проверяет этот контракт автономно. `builds/` и `reports/` появляются по итогам запуска команд.

## Структура каталога и сгенерированных репозиториев

```text
repo-template/
├── VERSION, pyproject.toml  # версия и зависимости инструментов каталога
├── CHANGELOG.md, CHANGELOG_EN.md  # история изменений каталога
├── README*, AGENTS*, CODESTYLE*, repo-template.code-workspace  # команды, правила и рабочая область
├── .gitignore, .dockerignore, .editorconfig, .gitattributes, .yamllint  # настройки Git, Docker, редактора и YAML
├── .github/{ISSUE_TEMPLATE/,PULL_REQUEST_TEMPLATE.md}  # формы Issue и PR
├── docs/  # архитектура, инструкции и конфигурация Jekyll
├── make/{Makefile,common.mk}  # цели каталога и общая обвязка
├── src/<profile>-tmpl/  # исходники описанных ниже профилей
├── tests/  # регрессии генерации, обновления, сборки и профилей
├── tools/{generators/,build_catalog.py}  # генерация, обновление и snapshot
├── tools/docker/{Dockerfile*,verify.yaml,build.yaml,tests.yaml,compose.yaml,release-checks.yaml}  # контейнеры и задачи каталога
├── tools/checks/  # покрытие, полный прогон профилей, отчёты этапов и проверки выпуска
├── tools/release/  # подготовка и публикация выпуска, проверка архивов и сайтов
└── tools/scripts/  # задачи Compose, сборка, проверка, тесты и общие модули
```

`base-tmpl/.template/template.json` описывает общий контракт. У остальных профилей `.template/profile.json` задаёт родителя, требования и исключения, `overlay/` поставляет файлы проекта, а `fragments/` сливаются с базовыми файлами и Compose. `templates.json` создаётся генератором в корне проекта.

В каталоге `builds/catalog/` и `builds/site/` содержат последнюю успешную сборку. В `builds/projects/` находятся 22 примера, в `reports/<команда>.md` — результат последней попытки каждой команды. Временные файлы каталога размещаются в `builds/tmp/`, журналы — в `reports/logs/`. Созданные проекты сохраняют `builds/<компонент>/<конфигурация>/`, `reports/<проверка>/<прогон>/report.md` и `.tmp/`. Updater размещает планы и отчёты внутри обновляемого проекта.

`release-prepare` хранит в `builds/release/` последний успешный выпуск из двух архивов TAR.GZ и ZIP, сводки `summary.md` и подтверждений `preparation.json` и `checks.json`. Параметр `TAG` выбирает существующий тег. Каждая новая подготовка начинается с чистой копии в `builds/tmp/`. `release-publish` сверяет оба архива с локальным и удалёнными тегами по HTTPS и загружает отсутствующие вложения через REST API. `CHECK=1` проверяет обе площадки перед публикацией. GitHub и GitVerse собирают Pages из `master:/docs`. `release-verify` проверяет опубликованные архивы и сверяет сайты с временной сборкой Jekyll из тега.

Для каждого профиля показаны пути относительно корня сгенерированного проекта. Профили наследуют дерево родителя. В каждой ветке указаны добавленные или заменённые файлы. Исключения приведены после дерева. `<name>` — имя проекта, `<package>` — его Python slug с подчёркиваниями. В именованном режиме пути используют имена компонентов.

### `base`

```text
<repo>/
├── README*, AGENTS*, CODESTYLE*, <name>.code-workspace  # руководства и рабочая область
├── .gitignore, .dockerignore, .editorconfig, .gitattributes  # исключения и формат файлов
├── templates.json  # применённые профили, версия, параметры и контракт verify
├── docs/{README*,development*}.md  # общая документация
├── make/{Makefile,common.mk}  # публичные цели и их реализация
├── {src,tests}/.gitkeep  # пустые каталоги до появления исходников и тестов
├── tools/docker/{Dockerfile,verify.yaml,tests.yaml}  # образ и задачи базовых проверок
├── tools/scripts/{verify_template,template_receipt,template_paths,verify,tests,run_unit_tests,run_compose,build_output,build_inputs}.py  # контракт, задачи, входы и публикация сборок
└── tools/coverage/gate.py  # пороги покрытия Cobertura
```

### `net`

```text
net ← base
├── <name>.slnx, global.json, Directory.Build.props, Directory.Packages.props  # solution, SDK и общие настройки NuGet
├── .gitignore, .dockerignore, <name>.code-workspace, docs/{profile*,make-contract*,coverage}.md  # среда .NET и профильная документация
├── tools/docker/{Dockerfile.sdk,verify.yaml,build.yaml,tests.yaml}  # SDK и задачи проверки, сборки и тестов
├── tools/scripts/dotnet_names.json  # правила имён C# для генерации и автономной проверки
├── tools/scripts/{verify,build,tests}.py  # задачи .NET
└── tools/coverage/{policy.json,gate.py,run.py,merge.py,cli_smoke.py,cli_target.py}  # политика и сбор покрытия unit- и smoke-тестов
```

### `net-library`

```text
net-library ← net
├── docs/profiles/net-library*.md  # описание профиля
├── src/<name>.Core/{<name>.Core.csproj,TemplateMarker.cs}  # общая библиотека
└── tests/<name>.Core/{<name>.Core.Tests.csproj,TemplateIntegrityTests.cs}  # xUnit-тест библиотеки
```

Исключает `src/.gitkeep`, `tests/.gitkeep`.

### `net-cliapp`

```text
net-cliapp ← net
├── docs/profiles/net-cliapp*.md  # описание профиля
├── src/<name>.CliApp/{<name>.CliApp.csproj,Program.cs}  # консольное приложение и точка входа
├── tests/<name>.CliApp/{<name>.CliApp.Tests.csproj,ProgramTests.cs}  # xUnit-тест сообщения
└── tools/coverage/policy.json  # запись CLI для Coverlet smoke-теста
```

### `net-apiapp`

```text
net-apiapp ← net
├── docs/profiles/net-apiapp*.md  # описание профиля
├── src/<api>/{<api>.csproj,Program.cs}  # HTTP API, по умолчанию <name>.Api
├── tests/<api>/{<api>.Tests.csproj,HealthEndpointTests.cs}  # проверка /health
└── tools/docker/{Dockerfile.api,compose.yaml}  # runtime-образ и Compose-сервис API
```

Исключает `src/.gitkeep`, `tests/.gitkeep`.

### `net-webapp`

```text
net-webapp ← net
├── docs/profiles/net-webapp*.md  # описание профиля
├── src/<name>.WebApp/{<name>.WebApp.csproj,Program.cs,Pages/Index.cshtml*}  # Razor Pages и HTML-страница
├── tests/<name>.WebApp/{<name>.WebApp.Tests.csproj,HealthEndpointTests.cs}  # проверка /health
└── tools/docker/{Dockerfile.web,compose.yaml}  # runtime-образ и Compose-сервис Web
```

### `net-workerapp`

```text
net-workerapp ← net
├── docs/profiles/net-workerapp*.md  # описание профиля
├── src/<worker>/{<worker>.csproj,Program.cs,Worker.cs}  # фоновый процесс, по умолчанию <name>.WorkerApp
├── tests/<worker>/{<worker>.Tests.csproj,WorkerTests.cs}  # проверка запуска и отмены
└── tools/docker/{Dockerfile.worker,compose.yaml}  # runtime-образ и Compose-сервис Worker
```

### `net-desktopapp`

```text
net-desktopapp ← net
├── docs/profiles/net-desktopapp*.md  # описание профиля
├── src/<name>.DesktopApp/{<name>.DesktopApp.csproj,Program.cs,ApplicationIdentity.cs,App.axaml*,MainWindow.axaml*}  # Avalonia, окно и идентичность
└── tests/<name>.DesktopApp/{<name>.DesktopApp.Tests.csproj,ApplicationIdentityTests.cs,MarkupTests.cs}  # идентичность и разметка в headless-режиме
```

### `net-unity`

```text
net-unity ← net
├── docs/profiles/net-unity*.md  # описание профиля
├── .gitignore, <name>.code-workspace  # рабочая область Unity
├── src/<name>/Assets/<name>/{Editor/,Runtime/,Scenes/,Tests/}  # сборщик Editor, код, стартовая сцена и EditMode-тест
├── src/<name>/{Packages/manifest.json,ProjectSettings/ProjectVersion.txt}  # зависимости и версия Editor
├── tests/<name>/unity-runner.json  # режим тестов и сцена сборки
├── tools/docker/verify.yaml  # структурная проверка Unity
└── tools/scripts/{native_tasks,unity_project,verify-unity,verify-unity-results}.py  # Unity CLI и проверки
```

Исключает `src/.gitkeep`, `tests/.gitkeep`.

Unity сохраняет результаты и журналы в `.tmp/unity/<run>/<name>/` и `.tmp/unity-build/<run>/<name>/`. Идентификатор запуска совпадает с каталогом Markdown-отчёта Make.

### `python`

```text
python ← base
├── pyproject.toml, .gitignore, .dockerignore, <name>.code-workspace  # настройки Ruff, pytest и IDE
├── docs/{profiles/python*,make-contract*,coverage}.md  # профиль, команды и покрытие
├── tools/docker/{Dockerfile,verify.yaml,build.yaml,tests.yaml}  # образ и задачи Python
├── tools/scripts/{verify,build,tests,install_runtime,package_metadata}.py  # проверка метаданных, сборка, тесты и установка пакетов
└── tools/coverage/{.coveragerc,policy.json,gate.py,run.py,pytest_plugin.py}  # параметры и проверка покрытия pytest
```

`README.md` каждого пакета используется в его метаданных. `README_EN.md` поставляется для английской документации и является опциональным.

### `python-library`

```text
python-library ← python
├── docs/profiles/python-library*.md  # описание профиля
├── src/library/{README.md,README_EN.md,pyproject.toml,src/<package>_library/__init__.py}  # пакет общей библиотеки
└── tests/library/test_library.py  # тест библиотеки
```

Исключает `src/.gitkeep`, `tests/.gitkeep`.

### `python-cliapp`

```text
python-cliapp ← python
├── docs/profiles/python-cliapp*.md  # описание профиля
├── src/cliapp/{README.md,README_EN.md,pyproject.toml,src/<package>_cli/}  # пакет и точка входа Typer
└── tests/cliapp/test_cliapp.py  # тест команды
```

Исключает `src/.gitkeep`, `tests/.gitkeep`.

### `python-apiapp`

```text
python-apiapp ← python
├── docs/profiles/python-apiapp*.md  # описание профиля
├── src/apiapp/{README.md,README_EN.md,pyproject.toml,src/<package>_api/}  # пакет Django REST API, настройки и маршруты
├── tests/apiapp/test_apiapp.py  # тест маршрута API
└── tools/docker/{Dockerfile.api,compose.yaml}  # runtime-образ и Compose-сервис API
```

Исключает `src/.gitkeep`, `tests/.gitkeep`.

### `python-webapp`

```text
python-webapp ← python
├── docs/profiles/python-webapp*.md  # описание профиля
├── src/webapp/{README.md,README_EN.md,pyproject.toml,src/<package>_web/}  # Django Web, маршруты и HTML-шаблон
├── tests/webapp/test_webapp.py  # тест HTML-ответа
└── tools/docker/{Dockerfile.web,compose.yaml}  # runtime-образ и Compose-сервис Web
```

Исключает `src/.gitkeep`, `tests/.gitkeep`.

### `python-workerapp`

```text
python-workerapp ← python
├── docs/profiles/python-workerapp*.md  # описание профиля
├── src/workerapp/{README.md,README_EN.md,pyproject.toml,src/<package>_worker/}  # пакет и фоновый цикл
├── tests/workerapp/test_workerapp.py  # тест завершения
└── tools/docker/{Dockerfile.worker,compose.yaml}  # runtime-образ и Compose-сервис Worker
```

Исключает `src/.gitkeep`, `tests/.gitkeep`.

### `mkdocs-site`

```text
mkdocs-site ← base
├── mkdocs.yml, requirements.txt, .dockerignore, src/site/{index.md,index_EN.md}  # параметры и страницы, английская опциональна вместе с навигацией
├── docs/{make-contract*,profile*}.md, tests/test_site.py  # руководство и тест строгой сборки
├── tools/docker/{Dockerfile,Dockerfile.runtime,verify.yaml,build.yaml,tests.yaml,compose.yaml}  # сборочный образ и preview на Nginx
└── tools/scripts/{verify,build,tests}.py  # проверка структуры, сборка сайта и тесты
```

Исключает `src/.gitkeep`, `tests/.gitkeep`.

### `roadmap`

```text
roadmap ← base
├── AGENTS.md, docs/{profile,development*}.md  # правила планов и документация
├── tests/{test_roadmap,test_roadmap_extra,test_coverage_gate}.py  # тесты ссылок, якорей и покрытия
├── tools/docker/{Dockerfile,tests.yaml}  # образ валидатора и тестовая задача
└── tools/scripts/{verify,tests,check-roadmap,check_coverage}.py  # проверка документов и пороги покрытия
```

Исключает `tests/.gitkeep`.

### `iac-base`

```text
iac-base ← base
├── .gitignore, docs/{profile,profile_EN}.md  # структура IaC
└── src/{environments,modules}/.gitkeep  # каркас окружений и модулей
```

Исключает `src/.gitkeep`.

### `ansible`

```text
ansible ← iac-base
├── .ansible-lint, .gitignore, <name>.code-workspace  # линтер и редактор
├── docs/{profile*,local-vm-contract*}.md  # профиль и опциональный Local VM
├── src/{inventories,playbooks,roles}/.gitkeep  # каркас инвентарей, плейбуков и ролей
├── tools/docker/{Dockerfile,verify.yaml,tests.yaml}  # образ Ansible и проверки
└── tools/scripts/{verify,tests}.py  # структура, unittest и ansible-lint
```

Исключает `src/environments/`, `src/modules/`.

### `salt`

```text
salt ← iac-base
├── .salt-lint, .gitignore, docs/{profile,profile_EN}.md  # правила линтера и документация
├── src/{pillar,states}/.gitkeep  # каркас Salt pillar и states
├── tools/docker/{Dockerfile,verify.yaml,tests.yaml}  # образ Salt и проверки
└── tools/scripts/{verify,tests}.py  # структура, unittest и salt-lint
```

Исключает `src/environments/`, `src/modules/`.

.NET- и Python-компоненты имеют отдельные каталоги в `src/` и `tests/`; `builds/<component>/<config>` появляется при сборке компонента. `net` и `python` без дочерних профилей остаются основами без проектов. MkDocs проверяет структуру сайта, Ansible и Salt запускают Python unit-тесты вместе с линтерами и не выполняют операции над инфраструктурой.

Runtime Compose собирается из service fragments выбранных профилей. .NET API, Web и Worker входят в один стек. Для Unity Compose выполняет структурный `verify`, а Make вызывает Unity CLI на хосте для сборки и EditMode. Python API, Web и Worker также собираются в один стек, где каждый сервис запускает свой компонент. API и Web публикуют `/health`, Worker проверяет жизнь процесса. Django-заготовки не содержат моделей и миграций и не используют внешнюю базу данных. MkDocs поставляет отдельный preview на Nginx. CLI, библиотеки, Avalonia и IaC не получают фиктивный runtime Compose; GUI Avalonia запускается на хосте.

Compose-файлы шаблонов используют `PROJECT_SLUG` как имя проекта по умолчанию. Репозитории с одинаковым slug можно изолировать через `COMPOSE_PROJECT_NAME` или параметр `docker compose -p`.

`base-tmpl` задаёт общие цели Make. Профильные `verify.py`, `build.py` и `tests.py` обрабатывают созданные компоненты. `build` применяется при наличии профильного Compose-файла или файла, заданного через `BUILD_COMPOSE_FILE`. Для `verify`, `build` и `tests` общий раннер запускает сервисы и пишет отчёт. `up/down` вызывают Compose напрямую. `.github`, Jekyll-документация и расширенная инфраструктура Compose относятся к каталогу шаблонов. [Назначения Python-инструментов](tools.md)

Русская документация обязательна, английская необязательна. Unity CLI использует установленный Editor с активированной локальной лицензией и получает ключи сервисной учётной записи из окружения. Для iOS нужны macOS и Xcode.
