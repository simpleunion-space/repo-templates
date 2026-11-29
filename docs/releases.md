---
title: Выпуски каталога
lang: ru
---

# Выпуски каталога

GitHub и GitVerse собирают релиз из коммита одного аннотированного тега. Каждая площадка публикует архив Git-снимка `repo-templates-v{SemVer}.tar.gz` и файл контрольных сумм. Для версии с build metadata в имени архива `+` заменяется на `_`. Имя тега и заголовок релиза сохраняют исходный SemVer.

Файл контрольных сумм называется `SHA256SUMS` на GitHub и `SHA256SUMS.txt` на GitVerse, где API требует расширение у вложений. Содержимое файла совпадает на обеих площадках. [Правила имён вложений GitVerse](https://gitverse.ru/docs/developers/public-api/releases/api-post-releases-assets)

## Настройка площадок

| Площадка | Что нужно для выпуска |
| --- | --- |
| GitHub | Включите Actions. Задание запускает Make и Docker Compose, публикует файлы из черновика и создаёт provenance attestation. [Проверка attestation](../github/) |
| GitVerse | Включите CI/CD в обычном репозитории и задайте приоритет `.gitverse/workflows/`. В секрете `REPO_RELEASE_TOKEN` укажите токен пользователя с правами чтения и записи для этого репозитория. CI передаёт секрет как `GITVERSE_API_TOKEN`. [Настройки CI/CD](https://gitverse.ru/docs/cicd/faq/) · [Токен для релизов](https://gitverse.ru/docs/cicd/manuals/release-action/) |

## Порядок выпуска

1. Доставьте коммит с конфигурацией релиза и нужным значением `VERSION` на GitHub и GitVerse.
2. Из корня каталога создайте один аннотированный тег. Подставьте версию из `VERSION` вместо `X.Y.Z` и полный хеш коммита вместо `COMMIT_SHA`. Отправьте этот тег в оба remote.

   ```shell
   git tag -a vX.Y.Z COMMIT_SHA -m "repo-template X.Y.Z"
   git push github refs/tags/vX.Y.Z
   git push gitverse refs/tags/vX.Y.Z
   ```

3. Убедитесь на каждой площадке, что тег указывает на тот же коммит, CI прошёл и доступны оба вложения. Скачайте их в один каталог и выполните `sha256sum -c SHA256SUMS` (на GitVerse — `sha256sum -c SHA256SUMS.txt`). Значение SHA-256 должно совпасть на обеих площадках.

Если загрузка оборвалась, перезапустите задание для того же тега. CI сверит существующие файлы и догрузит недостающие. При конфликте тега или контрольных сумм задание остановится. GitHub и GitVerse открывают релиз после проверки обоих вложений.

## Повторный выпуск существующего тега на GitVerse

Доставьте обновлённую конфигурацию в `master` на GitVerse, затем откройте **CI/CD → Release** и выберите эту ветку для ручного запуска. Для `v1.0.2` укажите `tag=v1.0.2` и `commit=9dfda8f326482e224464399a3a55cdb7e7fde5ff`. [Ручной запуск GitVerse](https://gitverse.ru/docs/cicd/docs/triggers/#workflow_dispatch)

1. Запустите режим `check`. Он проверит аннотированный тег в `origin` и доступ к релизу по тегу. Сообщение об отсутствии релиза для проверенного тега допускает запуск публикации.
2. С теми же `tag` и `commit` запустите режим `publish`. GitVerse выполнит проверки и сборку в отдельной копии коммита тега, а для публикации использует инструменты из `master`. Сверьте оба вложения с релизом GitHub.

При `REPO_NOT_FOUND` сохраните маршрут, HTTP-статус и код API из журнала для поддержки GitVerse. [Поиск релиза по тегу](https://gitverse.ru/docs/developers/public-api/releases/api-get-releases-tags)
