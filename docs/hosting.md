---
title: Настройка площадок
lang: ru
---

# Настройка площадок

Документация сайта берётся из `docs/` каталога `repo-template`. Настройки ниже относятся к репозиторию каталога.

| Площадка | Фича и баг | Запрос на слияние |
| --- | --- | --- |
| GitHub | Выберите **Feature request** или **Bug report** при создании Issue. | GitHub подставляет `.github/PULL_REQUEST_TEMPLATE.md`. |
| GitLab | В новой задаче выберите `Feature` или `Bug`. | GitLab подставляет `Default.md` из `.gitlab/merge_request_templates/` основной ветки. [Шаблоны GitLab](https://docs.gitlab.com/user/project/description_templates/) |
| GitVerse | Откройте Markdown-шаблон по ссылке в корневом README и скопируйте его в описание. | Скопируйте общий чеклист по ссылке в README. |
| GitFlic | Откройте Markdown-шаблон по ссылке в корневом README и скопируйте его в описание. | В настройках запросов на слияние вставьте содержимое `.gitlab/merge_request_templates/Default.md` в поле **Шаблон описания** и сохраните. [Настройки запросов на слияние](https://docs.gitflic.ru/latest/project/merge_settings/) |

## Публикация документации

- **GitHub.** Выберите **Settings → Pages → GitHub Actions**. Штатный workflow собирает `docs/` при обновлении основной ветки или при ручном запуске. [Публикация и выпуски на GitHub](../github/)
- **GitLab.** Включите CI/CD и предоставьте проекту Docker Runner. При обновлении основной ветки задача `deploy-pages` собирает `docs/` и публикует `builds/site/release`. Адрес сайта доступен в **Deploy → Pages**. [GitLab Pages](https://docs.gitlab.com/user/project/pages/)
- **GitVerse.** Используйте обычный публичный репозиторий с включённым CI/CD. В **Настройки → Страницы** включите Pages, выберите источник **Ветка**, основную ветку и папку `/docs`. GitVerse собирает и публикует сайт после сохранения и при следующих обновлениях выбранной ветки. [Быстрый старт GitVerse Pages](https://gitverse.ru/docs/pages/quick-start/)

После публикации откройте адрес из настроек площадки, переключите язык и перейдите на страницу архитектуры. Ссылки сайта относительны и работают как в корне домена, так и под префиксом проекта.

Публикация архива каталога запускается тегом и настраивается отдельно. [Выпуски каталога](../releases/)
