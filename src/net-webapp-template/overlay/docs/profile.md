# Профиль .NET Web App

Профиль наследует `src/{{PROJECT_NAME}}.Core` из `net` и добавляет запускаемое Razor Pages-приложение `src/{{PROJECT_NAME}}.WebApp` с endpoint `/health`. Для приложения создаются одноимённые каталоги tests и build.

Общий root solution `{{PROJECT_NAME}}.slnx` включает Core, WebApp и их тестовые проекты; workspace наследует рекомендацию `ms-dotnettools.csdevkit`.

`build` собирает библиотеку и web-приложение в `build`; `tests` выполняет format-check и запускает xUnit, включая HTTP-проверку `/health`. `make up` собирает и запускает runtime-образ на `${SERVER_PORT:-8080}` (по умолчанию `8080`), а `make down` останавливает стек. Compose healthcheck ожидает успешный `/health`.
