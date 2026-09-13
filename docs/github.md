# GitHub: публикация каталога

GitHub-конфигурация относится только к корню `repo-template`. Генераторы не копируют `.github` в создаваемые репозитории.

Обычные GitHub YAML-файлы используют расширение `.yaml`. Исключение — GitHub
Issue Forms: GitHub требует для них `.yml`; файл конфигурации Jekyll также
сохраняет документированное имя `docs/_config.yml`.

## Pages

В GitHub Pages выберите publishing source **GitHub Actions**. Workflow `Documentation Pages` собирает и публикует `docs/` из `master` либо при ручном запуске; для Pull Request автоматический workflow не запускается.

## Release

Push полного SemVer-тега `vX.Y.Z`, включая prerelease и build metadata, запускает Compose-проверки каталога. Workflow создаёт или продолжает draft GitHub Release с архивом `repo-templates-<tag>.tar.gz`, создаёт provenance attestation и публикует Release после загрузки архива. После выпуска проверьте скачанный файл командой:

```powershell
gh attestation verify repo-templates-vX.Y.Z.tar.gz --repo simpleunion-space/repo-templates --signer-workflow simpleunion-space/repo-templates/.github/workflows/release.yaml
```

Повторный запуск может продолжить только draft release; опубликованный release не изменяется.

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
