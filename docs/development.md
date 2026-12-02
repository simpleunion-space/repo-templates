---
title: "Разработка"
lang: ru
---

# Разработка

| Действие | Команда | Побочные эффекты |
| --- | --- | --- |
| Verify | `make -f make/Makefile verify` | Кэш Docker; предварительная проверка и статический контракт каталога |
| Tests | `make -f make/Makefile tests` | Кэш Docker; тесты генераторов, линтеры и порог покрытия |
| Все профили | `make -f make/Makefile tests FULL=1` | Тесты каталога, сгенерированные проекты, сборки и отчёт |
| Build Debug | `make -f make/Makefile build` | Кэш Docker; результаты в `builds/{catalog,site}/debug` |
| Build Release | `make -f make/Makefile build CONFIG=Release` | Кэш Docker; результаты в `builds/{catalog,site}/release` |
| Workspace | `make -f make/Makefile up` | Запускает локальный workspace; `ENV=local_docker` пересобирает контейнер |

Публичные команды каталога запускаются через `make -f make/Makefile <цель>`. Дополнительные цели каталога — `generate`, `update-plan`, `update-apply` и `update-recover`. Make вызывает Python и Docker Compose. `PYTHON` позволяет выбрать интерпретатор.

`verify` выполняет базовую проверку с `verify_template.py`, затем проверяет файлы каталога. `tests` проверяет `pathRequirements`, состав профилей, обновление и переносимость через unittest и линтеры. Для тестов на Windows bind mount используются отдельные временные каталоги. Генератор проверяет дерево до публикации. [Назначения Python-инструментов](../tools/)

`verify` по умолчанию собирает образы проверки. Для автономного прогона заранее подготовьте образы задач и их зависимостей и задайте `VERIFY_BUILD=0`.

### Полный локальный прогон {#full-local-run}

Один раз положите ключи в `.tmp/unity/.env`. Для этого пути действуют правила `.gitignore` и `.dockerignore`.

```dotenv
UNITY_SERVICE_ACCOUNT_ID=идентификатор_ключа
UNITY_SERVICE_ACCOUNT_SECRET=секрет_ключа
```

Запустите `make -f make/Makefile tests FULL=1`. При необходимости укажите другой файл через `UNITY_ENV_FILE="путь к .env"`. Относительный путь отсчитывается от корня каталога. Для хранения между ручными очистками `.tmp` можно задать путь вне каталога.

Прогон проверяет ключи, запускает обычные тесты и выполняет `verify`, `build` и `tests` для 20 профилей и наборов `net-all` и `python-all`. Unity CLI запускает сборку и EditMode на хосте с активированным Editor. Хостовая задача получает путь к общему файлу, а Compose получает окружение без ключей и пути.

Проекты и журналы остаются в `.tmp/profile-matrix/<запуск>/`. Сводка сохраняется в `reports/profile-matrix/<запуск>/report.md`. Обычный `tests` подходит для проверок каталога без Editor.

GitHub CI запускает профильные проверки runtime через Docker Compose. CI на облачных раннерах GitVerse запускает проверки каталога без Docker daemon. [Облачные раннеры GitVerse](https://gitverse.ru/docs/cicd/docs/runners/cloud-hosted/)

Внешние Actions указываются через мажорный тег, например `@v6`. Для Docker-образов задавайте числовой тег или явно указывайте `:latest`. Для прямых зависимостей пакетов и инструментов задавайте версию или поддерживаемый менеджером диапазон. Обновляйте системные пакеты вместе с версией дистрибутива в базовом образе и проверяйте установку на чистом образе.

`build` по умолчанию пишет результаты Debug в `builds/{catalog,site}/debug`. `CONFIG=Release` выбирает `builds/{catalog,site}/release`. Каждый запуск заменяет результаты только выбранной конфигурации.

## Результаты сборки

- В `builds/catalog/<config>/` локальный snapshot по списку `tools/catalog-files.txt` содержит `repo-templates-catalog.tar.gz` и `repo-templates-catalog-manifest.json`. Манифест хранит версии каталога и профилей. Локальная сборка читает файлы напрямую.
- В `builds/site/<config>/` Jekyll собирает документацию из `docs/`. GitHub Pages и GitVerse Pages публикуют документацию из этого же каталога исходников.
- Публичный релиз на GitHub и GitVerse публикует архив снимка SemVer-тега с совпадающим `VERSION`. Имя файла — `repo-templates-v<SemVer>.tar.gz` с заменой `+` на `_`. Для снимков с `tools/docker/release-archive.version` архив проверяет инвентарь и записывает нормализованные метаданные tar. Снимки без этого файла воспроизводят прежний формат.

## Публикация и восстановление релиза {#release-publishing}

Владелец создаёт тег `v<SemVer>` с версией из `VERSION` и отправляет его на обе площадки. В настройках репозитория GitVerse добавьте секрет `REPO_RELEASE_TOKEN` со значением API-токена с правом записи в репозиторий. [Секреты GitVerse](https://gitverse.ru/docs/cicd/docs/secrets-and-variables/) · [Релизы GitVerse API](https://gitverse.ru/docs/developers/public-api/releases/api-post-releases)

Для ручного запуска `Release` в GitVerse выберите ветку `master` и укажите существующий тег. Режим `check` проверяет доступность репозитория и релиза через API. `publish` собирает архив, публикует или продолжает прерванную публикацию и затем сравнивает вложения. `compare` проверяет два ранее опубликованных архива побайтово без сборки и публикации.

Сравнение ждёт оба архива ограниченное время. Если одна из площадок завершила выпуск позже, запустите `compare` повторно. При различии файлов проверьте выбранный тег и источники сборки на обеих площадках. Существующее вложение с другим содержимым блокирует повторную публикацию.

## Настройка Pages {#pages-setup}

На GitHub в **Settings → Pages** выберите **Deploy from a branch**, `master` и `/docs`. На GitVerse в **Настройки → Страницы** включите Pages и задайте источник **Ветка**, `master` и `/docs`. В репозитории GitVerse включите CI/CD. [Публикация GitHub Pages из ветки](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site#publishing-from-a-branch) · [Настройка GitVerse Pages](https://gitverse.ru/docs/pages/quick-start/)

## Контракт base-tmpl в корне

Каталог использует базовый контракт путей и добавляет Compose-конфигурацию `build.yaml` и локальный workspace в `compose.yaml`. В сгенерированном проекте `verify.yaml` и `tests.yaml` обязательны. `build.yaml` появляется у профилей со сборкой, а `compose.yaml` для запуска приложений создаётся у профилей API, Web и Worker в ветках .NET и Python и у MkDocs. В каталог входят `src/*-tmpl`, тесты генератора, расширенные Docker-инструменты, Jekyll-документация и файлы публикации на GitHub и GitVerse.
