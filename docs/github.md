---
title: "GitHub: публикация каталога"
lang: ru
---

# GitHub: публикация каталога

GitHub-конфигурация относится только к корню `repo-template`. Генераторы не копируют `.github` в создаваемые репозитории.

Обычные GitHub YAML-файлы используют расширение `.yaml`. Исключение — GitHub
Issue Forms: GitHub требует для них `.yml`; файл конфигурации Jekyll также
сохраняет документированное имя `docs/_config.yml`.

## Pages

В GitHub Pages выберите publishing source **GitHub Actions**. Workflow `Documentation Pages` собирает и публикует `docs/` из ветки по умолчанию либо при ручном запуске; для Pull Request автоматический workflow не запускается.

## Release

Push аннотированного SemVer-тега `vX.Y.Z`, включая prerelease и build metadata, запускает Compose-проверки каталога. Workflow создаёт provenance attestation и публикует GitHub Release после загрузки архива `repo-templates-vX.Y.Z.tar.gz` и `SHA256SUMS`. Для проверки скачанного архива используйте команду ниже.

```powershell
gh attestation verify repo-templates-vX.Y.Z.tar.gz --repo simpleunion-space/repo-templates --signer-workflow simpleunion-space/repo-templates/.github/workflows/release.yaml
```

Повторный запуск догружает недостающие файлы в черновик или сверяет уже опубликованные файлы. [Выпуски каталога](../releases/)

## Pull request

`.github/PULL_REQUEST_TEMPLATE.md` — единый двуязычный ручной checklist. Он требует локальных Compose-проверок и обновления документации, но не создаёт обязательных GitHub checks.

## Issues

Доступны только две двуязычные формы: **Bug report** для воспроизводимой
ошибки и **Feature request** для ограниченного предложения. Свободные Issues
отключены. Формы не назначают labels или исполнителей, не добавляют Issue в
Project и не запускают workflow.

В поле области можно указать путь, навык, шаблон, профиль, генератор или
страницу документации. Не добавляйте секреты, персональные данные, приватные
пути или приватные логи.
