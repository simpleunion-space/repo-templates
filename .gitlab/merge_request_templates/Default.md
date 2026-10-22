# Pull request / Запрос на слияние

## Summary / Описание

<!-- Explain the user-facing change and its motivation. / Опишите изменение для пользователя и его причину. -->

## Verification / Проверки

- [ ] `docker compose -f tools/docker/verify.yaml run --rm verify`
- [ ] `docker compose -f tools/docker/tests.yaml run --rm tests`
- [ ] `docker compose -f tools/docker/build.yaml run --rm build`

## Shared checklist / Общая проверка

- [ ] Russian and English documentation are updated. / Обновлены русская и английская документация.
- [ ] The change contains no secrets, production configuration, or generated artifacts. / Изменение не содержит секретов, production-конфигурации или сгенерированных артефактов.

## repo-template checklist / Проверка repo-template

- [ ] Changed manifests, profiles, or generators have relevant tests. / Для изменённых manifest, профилей или генераторов добавлены необходимые тесты.
- [ ] Local `builds/catalog/debug` and `builds/site/debug` artifacts are generated, not committed. / Локальные артефакты `builds/catalog/debug` и `builds/site/debug` сгенерированы и не добавлены в Git.
