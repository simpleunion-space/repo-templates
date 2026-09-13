# Разработка

| Действие | Команда | Побочные эффекты |
| --- | --- | --- |
| Test | `docker compose -f tools/docker/tests.yaml run --rm tests` | Локальный Docker image/cache; unittest генераторов и линтеры каталога |
| Verify | `docker compose -f tools/docker/verify.yaml run --rm verify` | Локальный Docker image/cache; base preflight и статический контракт каталога |
| Build | `docker compose -f tools/docker/build.yaml run --rm build` | Локальный Docker image/cache; заменяет только `build/catalog` и `build/site` |
| Workspace | `docker compose -f tools/docker/compose.yaml up -d workspace` | Локальный контейнер workspace |

На Windows, Linux и macOS запускайте проверки только приведёнными командами Docker Compose. Те же Compose-команды доступны через `make -f make/Makefile <цель>` как удобный фасад для Linux и macOS; `tools/scripts/*.sh` вызываются контейнерами и не являются публичным способом запуска. Проверка не выполняет git init, deploy, apply, миграции или обращения к инфраструктуре. Docker может загрузить образ тестового окружения при первом запуске.

`verify` сначала запускает `verify-template.sh` для base-контракта, template tokens и whitespace Git diff, затем проверяет root-only материалы каталога. `tests` генерирует все одиннадцать профилей во временных каталогах, проверяет `pathRequirements` schema v2, запускает unittest и линтеры и не затрагивает сохранённые пользовательские `.tmp`. Регрессия Windows bind mount записывает диагностические результаты обоих генераторов в отдельные уникальные каталоги игнорируемого `.cache/template-bind-mount`; контейнерный `/tmp` остаётся эталонной файловой системой. Генераторы всегда собирают результат во внутреннем temporary-каталоге и публикуют его в назначение только после успешной проверки.

`build` без чтения Git-состояния собирает детерминированный archive, manifest и `SHA256SUMS` в `build/catalog`, а Jekyll-сайт — в `build/site`. Manifest содержит тип артефакта, schema version и content hashes всего каталога и одиннадцати профилей, но не содержит tag, commit или timestamp. Build заменяет только эти два output-каталога; GitHub Release использует отдельный tag/commit-pinned archive.

## catalog и site — в чём разница

`build/catalog` — детерминированный машиночитаемый снэпшот самих
шаблонов: архив, `manifest.json` и `SHA256SUMS`. Строит его
`tools/build_catalog.py`; версия, пересобранная из tag-pinned коммита,
прикрепляется к GitHub Release и потребляется программно — например,
skill `create-repository` в AiSkills клонирует репозиторий именно ради
содержимого, зеркального этому каталогу.

`build/site` — обычный человекочитаемый сайт документации, собранный
Jekyll из `docs/` и публикуемый в GitHub Pages. Он для чтения людьми, а
не для программного потребления.

Оба собираются одной командой `build` для локального удобства, но это
независимые артефакты с разными потребителями и разными каналами
публикации (Release vs Pages).

## Контракт base-template в корне

Корень `repo-template` соблюдает все обязательные пути `base-template`: `src`, `make`, `tests`, `tools`, общие root-документы, Makefile, скрипты и три обязательных Compose-файла. Его четвёртый `compose.yaml` — root-only локальный workspace, тогда как у генерируемых репозиториев Compose runtime добавляют только профили Worker и Web. В отличие от сгенерированного base-репозитория он содержит `src/*-template`, каталоговые unittest, генераторы в `make/` и root-only `.github`. Эти отличия проверяются каталоговыми тестами; `build/catalog` и `build/site` являются игнорируемыми локальными артефактами. Расширенный Docker toolchain, `.yamllint` и GitHub Pages/Release/Issue/PR с Jekyll-документацией также допустимы только в root и не входят в генерируемые репозитории.
## GitHub-интеграция каталога

Конфигурация `.github` существует только в корне `repo-template`: она не переносится в `src/*-template` и не создаётся генераторами. `Documentation Pages` собирает и публикует `docs/` из `master` либо при ручном запуске; для Pull Request автоматический workflow не запускается. Pull request использует двуязычный ручной checklist без обязательных GitHub checks.

Владелец репозитория один раз выбирает `GitHub Actions` как publishing source в настройках GitHub Pages. Push полного SemVer-тега `vX.Y.Z`, включая prerelease и build metadata, запускает Compose-проверки, создаёт или продолжает draft GitHub Release с архивом `repo-templates-<tag>.tar.gz` и provenance attestation; опубликованный release не изменяется. NuGet, PyPI, deploy, apply и другие внешние публикации отсутствуют. Подробности — в [github.md](github.md).
