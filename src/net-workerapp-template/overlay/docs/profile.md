# Профиль .NET Worker App

Профиль наследует библиотеку `src/{{PROJECT_NAME}}.Core` из `net` и добавляет долгоживущую службу `src/{{PROJECT_NAME}}.WorkerApp` на базе .NET Generic Host. Worker не содержит API, UI, HTTP-портов или внешней инфраструктуры.

Общий root solution `{{PROJECT_NAME}}.slnx` включает Core, WorkerApp и их тестовые проекты; workspace наследует рекомендацию `ms-dotnettools.csdevkit`.

`build` собирает библиотеку и Worker в `build`, а `tests` выполняет format-check и xUnit-тест жизненного цикла Worker. `make up` собирает и запускает изолированный runtime-образ, а `make down` останавливает его. Compose healthcheck подтверждает, что Worker остаётся живым PID 1, без открытия сетевого endpoint.
