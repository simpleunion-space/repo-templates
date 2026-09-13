# Правила оформления

Форматирование определяется `.editorconfig` и `.gitattributes`. Используйте UTF-8, LF, финальный перевод строки и пробельные отступы.

Каталоговые скрипты и тесты должны оставаться кроссплатформенными: не используйте GNU-only параметры в Bash и сохраняйте одинаковый результат PowerShell и Bash генераторов.

Для .NET, Python и Unity каждому компоненту `src/<component>` соответствует одноимённый `tests/<component>`. IaC, Ansible и Salt сохраняют только `tests/.gitkeep`. `build/<component>` добавляйте только когда он объявлен обязательным в profile manifest или появляется как фактический результат сборки.

Обычные YAML-конфигурации, включая workflow в root `.github`, называйте с расширением `.yaml`, форматируйте с минимальными permissions и без `pull_request_target`. Исключения: GitHub Issue Forms используют требуемое GitHub расширение `.yml`, а Jekyll использует `docs/_config.yml`. PR checklist остаётся двуязычным Markdown. Эти файлы не входят в состав шаблонов.
