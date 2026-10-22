---
title: Выпуски каталога
lang: ru
---

# Выпуски каталога

GitHub, GitLab и GitVerse собирают релиз из коммита одного аннотированного тега. Каждая площадка публикует архив Git-снимка `repo-templates-v{SemVer}.tar.gz` и файл контрольных сумм. Для версии с build metadata в имени архива `+` заменяется на `_`. Имя тега и заголовок релиза сохраняют исходный SemVer.

Файл контрольных сумм называется `SHA256SUMS` на GitHub и GitLab и `SHA256SUMS.txt` на GitVerse, где API требует расширение у вложений. Содержимое файла совпадает на всех трёх площадках. [Правила имён вложений GitVerse](https://gitverse.ru/docs/developers/public-api/releases/api-post-releases-assets)

## Настройка площадок

| Площадка | Что нужно для выпуска |
| --- | --- |
| GitHub | Включите Actions. Задание запускает Make и Docker Compose, публикует файлы из черновика и создаёт provenance attestation. [Проверка attestation](../github/) |
| GitLab | Включите CI/CD, Docker Runner и Package Registry. Задание загружает файлы в Generic Package Registry и публикует ссылки на них в релизе. Для обеих операций используется `CI_JOB_TOKEN`. [Generic Package Registry](https://docs.gitlab.com/user/packages/generic_packages/) |
| GitVerse | Включите CI/CD в обычном репозитории и задайте приоритет `.gitverse/workflows/`. Добавьте секрет `REPO_RELEASE_TOKEN` со значением токена с правом **Репозитории → Запись**. Задание передаёт секрет скрипту как `GITVERSE_API_TOKEN` и использует облачный раннер `ubuntu-latest`. [Настройки CI/CD](https://gitverse.ru/docs/cicd/faq/) · [Токен для релизов](https://gitverse.ru/docs/cicd/manuals/release-action/) |

## Первый и последующие выпуски

1. Доставьте коммит с конфигурацией релиза и нужным значением `VERSION` на GitHub, GitLab и GitVerse.
2. Из корня каталога создайте один аннотированный тег. Для первого выпуска используйте `v1.0.0` и подставьте хеш коммита вместо `COMMIT_SHA`. Отправьте только этот тег в каждый remote.

   ```shell
   git tag -a v1.0.0 COMMIT_SHA -m "repo-template 1.0.0"
   git push github refs/tags/v1.0.0
   git push gitlab refs/tags/v1.0.0
   git push gitverse refs/tags/v1.0.0
   ```

3. Убедитесь на каждой площадке, что тег указывает на тот же коммит, CI прошёл и доступны оба вложения. Скачайте их в один каталог и выполните `sha256sum -c SHA256SUMS` (на GitVerse — `sha256sum -c SHA256SUMS.txt`). Значение SHA-256 должно совпасть на всех трёх площадках.

Если загрузка оборвалась, перезапустите задание для того же тега. CI сверит существующие файлы и догрузит недостающие. При конфликте тега или контрольных сумм задание остановится. GitHub и GitVerse открывают релиз после проверки обоих вложений. GitLab создаёт релиз после проверки файлов в реестре.
