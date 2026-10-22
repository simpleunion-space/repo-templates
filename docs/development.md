---
title: "Разработка"
lang: ru
---

# Разработка

| Действие | Команда | Побочные эффекты |
| --- | --- | --- |
| Verify | `make -f make/Makefile verify` | Кэш Docker; предварительная проверка и статический контракт каталога |
| Tests | `make -f make/Makefile tests` | Кэш Docker; тесты генераторов, линтеры и порог покрытия |
| Build Debug | `make -f make/Makefile build` | Кэш Docker; результаты в `builds/{catalog,site}/debug` |
| Build Release | `make -f make/Makefile build CONFIG=Release` | Кэш Docker; результаты в `builds/{catalog,site}/release` |
| Workspace | `make -f make/Makefile up` | Запускает локальный workspace; `ENV=local_docker` пересобирает контейнер |

Публичные команды каталога запускаются через `make -f make/Makefile <цель>`. Дополнительные цели каталога — `generate`, `update-plan`, `update-apply` и `update-recover`. Make вызывает Python и Docker Compose. `PYTHON` позволяет выбрать интерпретатор.

`verify` выполняет базовую проверку с `verify_template.py`, затем проверяет файлы каталога. `tests` проверяет `pathRequirements`, состав профилей, обновление и переносимость через unittest и линтеры. Для тестов на Windows bind mount используются отдельные временные каталоги. Генератор проверяет дерево до публикации. [Назначения Python-инструментов](../tools/)

`build` без чтения Git-состояния собирает детерминированный archive, manifest и `SHA256SUMS`, а также Jekyll-сайт. По умолчанию Debug-результаты размещаются в `builds/{catalog,site}/debug`; `CONFIG=Release` — в `builds/{catalog,site}/release`. Manifest содержит тип артефакта, schema version и content hashes всего каталога и всех профилей, но не содержит tag, commit или timestamp. GitHub Release использует отдельный tag/commit-pinned archive.

## catalog и site — в чём разница

Каждый режим `build` заменяет только результаты соответствующего каталога `builds/<component>/debug` или `builds/<component>/release`.

`builds/catalog/debug` — детерминированный машиночитаемый снэпшот самих
шаблонов: архив, `manifest.json` и `SHA256SUMS`. Строит его
`tools/build_catalog.py`; версия, пересобранная из tag-pinned коммита,
прикрепляется к GitHub Release и потребляется программно — например,
skill `create-repository` в AiSkills клонирует репозиторий именно ради
содержимого, зеркального этому каталогу.

`builds/site/debug` — обычный человекочитаемый сайт документации, собранный
Jekyll из `docs/`. Этот же исходник используют GitHub Pages, GitLab Pages и
GitVerse Pages.

Оба собираются одной командой `build` для локального удобства, но это
независимые артефакты с разными потребителями и разными каналами
публикации (Release vs Pages).

## Контракт base-tmpl в корне

Корень `repo-template` соблюдает все обязательные пути `base-tmpl`: `src`, `make`, `tests`, `tools`, общие root-документы, Makefile, скрипты и три обязательных Compose-файла. Его четвёртый `compose.yaml` — root-only локальный workspace, тогда как у генерируемых репозиториев Compose runtime добавляют только профили Worker и Web. В отличие от сгенерированного base-репозитория он содержит `src/*-tmpl`, каталоговые unittest, генераторы в `tools/generators/` и root-only `.github`. Эти отличия проверяются каталоговыми тестами; `builds/catalog/debug` и `builds/site/debug` являются игнорируемыми локальными артефактами. Расширенный Docker toolchain, `.yamllint` и GitHub Pages/Release/Issue/PR с Jekyll-документацией также допустимы только в root и не входят в генерируемые репозитории.
## Интеграция каталога с площадками

`.github`, `.gitlab` и `.gitlab-ci.yml` относятся только к корню каталога. Шаблоны задач и запросов на слияние двуязычны. Площадки публикации сайта, порядок настройки и проверка описаны в [инструкции](../hosting/).

Отправка аннотированного SemVer-тега `vX.Y.Z` запускает проверки и выпуск архива на GitHub, GitLab и GitVerse. [Выпуски каталога](../releases/)
