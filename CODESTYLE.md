# Правила оформления

Форматирование определяется `.editorconfig` и `.gitattributes`. Используйте UTF-8, LF, финальный перевод строки и пробельные отступы.

Инструменты каталога и шаблонов используют Python и Compose. Публичный вход через Make сохраняет одинаковое поведение на Windows, Linux и macOS.

Для .NET, Python и Unity каждому компоненту `src/<component>` соответствует одноимённый `tests/<component>`. IaC, Ansible и Salt размещают тесты непосредственно в `tests/`. Результаты сборок размещаются в `builds/<component>/<config>`.

Обычные YAML-конфигурации называйте с расширением `.yaml`. Исключения: GitHub Issue Forms используют требуемое GitHub расширение `.yml`, а Jekyll использует `docs/_config.yml`. PR checklist остаётся двуязычным Markdown. Эти файлы не входят в состав шаблонов.
