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
| Подготовка выпуска | `make -f make/Makefile release-prepare` | Полный локальный прогон, архив и готовый сайт в `builds/publication/release/` |
| Публикация | `make -f make/Makefile release-publish TAG=vX.Y.Z` | Публикация подготовленных материалов на площадках |
| Workspace | `make -f make/Makefile up` | Запускает локальный workspace; `ENV=local_docker` пересобирает контейнер |

Публичные команды каталога запускаются через `make -f make/Makefile <цель>`. Дополнительные цели каталога — `generate`, `update-plan`, `update-apply`, `update-recover`, `release-prepare` и `release-publish`. Make вызывает Python и Docker Compose. `PYTHON` позволяет выбрать интерпретатор.

`verify` выполняет базовую проверку с `verify_template.py`, затем проверяет файлы каталога. `tests` проверяет `pathRequirements`, состав профилей, обновление и переносимость через unittest и линтеры. Для тестов на Windows bind mount используются отдельные временные каталоги. Генератор проверяет дерево до публикации. [Назначения Python-инструментов](../tools/)

`verify` по умолчанию собирает образы проверки. Для автономного прогона заранее подготовьте образы задач и их зависимостей и задайте `VERIFY_BUILD=0`.

### Полный локальный прогон {#full-local-run}

Сохраните ключи Unity и API-токены публикации в `.env` в корне каталога. Для этого файла действуют правила `.gitignore` и `.dockerignore`. Он сохраняется при очистке `.tmp`.

```dotenv
UNITY_SERVICE_ACCOUNT_ID=идентификатор_ключа
UNITY_SERVICE_ACCOUNT_SECRET=секрет_ключа
GITHUB_API_TOKEN=github_token
GITVERSE_API_TOKEN=gitverse_token
GITFLIC_API_TOKEN=gitflic_token
```

Запустите `make -f make/Makefile tests FULL=1`. Для этого прогона достаточно двух ключей Unity в файле. При необходимости укажите другой файл через `UNITY_ENV_FILE="путь к .env"`. Относительный путь отсчитывается от корня каталога. Подготовка выпуска также использует общий файл из исходного каталога.

Прогон проверяет ключи, запускает обычные тесты и выполняет `verify`, `build` и `tests` для 20 профилей и наборов `net-all` и `python-all`. Unity CLI запускает сборку и EditMode на хосте с активированным Editor. Хостовая задача получает путь к общему файлу, а Compose получает окружение без ключей и пути. Make отключает автоматическую загрузку `.env` средствами Compose в каталоге.

Проекты и журналы остаются в `.tmp/profile-matrix/<запуск>/`. Сводка сохраняется в `reports/profile-matrix/<запуск>/report.md`. Обычный `tests` подходит для проверок каталога без Editor.

Локальная подготовка выпуска также запускает именованные .NET/Python smoke-проверки с `up` и `down`, Python 3.13, MkDocs, Ansible/Salt, Roadmap, проверку wheel, Chromium и нативную переносимость на текущей ОС. Проверки других ОС отмечаются `SKIP` с причиной. Для контейнерных задач используется локальный Docker.

Для Docker-образов задавайте числовой тег или явно указывайте `:latest`. Для прямых зависимостей пакетов и инструментов задавайте версию или поддерживаемый менеджером диапазон. Обновляйте системные пакеты вместе с версией дистрибутива в базовом образе и проверяйте установку на чистом образе.

`build` по умолчанию пишет результаты Debug в `builds/{catalog,site}/debug`. `CONFIG=Release` выбирает `builds/{catalog,site}/release`. Каждый запуск заменяет результаты только выбранной конфигурации.

## Результаты сборки

- В `builds/catalog/<config>/` локальный snapshot содержит `repo-templates-catalog.tar.gz` и `repo-templates-catalog-manifest.json`. Манифест хранит версии каталога и профилей. Git на хосте определяет состав через `git ls-files --cached`. Сборка читает актуальное содержимое файлов с диска, пропускает удалённые файлы и включает новые после `git add`. Локальные данные и секреты исключаются. Для сборки требуется рабочая копия Git.
- В `builds/site/<config>/` Jekyll собирает документацию из `docs/`. GitHub Pages и GitVerse Pages получают собранную статику из ветки `gh-pages`.
- Публичный релиз на GitHub, GitVerse и GitFlic содержит локально подготовленный архив зафиксированной версии с совпадающим `VERSION`. Имя файла — `repo-templates-v<SemVer>.tar.gz` с заменой `+` на `_`. Формат 3 (`tools/docker/release-archive.version`) сверяет состав с деревом файлов версии и нормализует метаданные tar. При работе с предыдущими выпусками поддерживаются их исторические форматы.

## Публикация и восстановление релиза {#release-publishing}

1. Зафиксируйте изменения исходников с новой версией в `VERSION` и обоих CHANGELOG. Запустите `make -f make/Makefile release-prepare` в чистой рабочей копии. Скрипт проверяет зафиксированный снимок, выполняет полный локальный прогон и собирает архив и сайт до создания тега.
2. Проверьте материалы в `builds/publication/release/v<SemVer>/` и отчёт `reports/publication/<запуск>/report.md`. Служебная копия и результаты проверок остаются в `.tmp/publication/<запуск>/`. Сохраните этот каталог до завершения публикации.
3. После успешной подготовки создайте аннотированный тег с версией из `VERSION` на подготовленном коммите и вручную отправьте исходники и тег на GitHub, GitVerse и GitFlic.
4. Настройте три API-токена публикации в общем корневом `.env`, описанном выше, или укажите `PUBLISH_ENV_FILE` с путём к другому файлу. Переменные окружения имеют приоритет над файлом.

GitHub требует право Contents: write для своего репозитория, GitVerse — запись в репозиторий. Для GitFlic проверьте доступ токена к проекту и релизам, включая чтение и запись. [GitFlic API](https://docs.gitflic.ru/latest/api/release/) · [Токены GitFlic](https://docs.gitflic.ru/latest/api/access-token/)

5. Запустите `make -f make/Makefile release-publish TAG=vX.Y.Z`. Скрипт сравнивает содержимое локального и отправленных тегов с проверенными материалами, выполняет предварительные чтения API и публикует один архив на трёх площадках. Затем отправляет готовую статику на два сайта и проверяет доступность страниц и ресурсов. Повторный запуск проверяет существующие вложения и добавляет недостающие. При изменении подготовленных материалов нужно повторить подготовку. Токены публикации используются на хосте.

## Настройка Pages {#pages-setup}

Сайты собираются локально с базовым путём `/repo-templates`. При публикации скрипт создаёт или обновляет отдельную ветку `gh-pages` с готовыми HTML, ресурсами и `.nojekyll`. На GitHub в **Settings → Pages** выберите **Deploy from a branch**, `gh-pages` и `/ (root)`. На GitVerse в **Настройки → Страницы** выберите **Ветка**, `gh-pages` и корень. GitVerse CI/CD должен быть включён для встроенного развёртывания Pages. Ветка появится после первого запуска публикации. После настройки источника повторите публикацию, если проверка сайта ещё не прошла. [GitHub Pages](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site) · [GitVerse Pages](https://gitverse.ru/docs/pages/faq/)

## Контракт base-tmpl в корне

Каталог использует базовый контракт путей и добавляет Compose-конфигурацию `build.yaml` и локальный workspace в `compose.yaml`. В сгенерированном проекте `verify.yaml` и `tests.yaml` обязательны. `build.yaml` появляется у профилей со сборкой, а `compose.yaml` для запуска приложений создаётся у профилей API, Web и Worker в ветках .NET и Python и у MkDocs. В каталог входят `src/*-tmpl`, тесты генератора, расширенные Docker-инструменты, Jekyll-документация и инструменты локальной публикации на GitHub, GitVerse и GitFlic.
