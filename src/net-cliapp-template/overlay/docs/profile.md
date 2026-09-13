# Профиль .NET CLI App

Профиль наследует библиотеку `src/{{PROJECT_NAME}}.Core` из `net` и добавляет запускаемое CLI-приложение `src/{{PROJECT_NAME}}.CliApp`. Для обоих компонентов создаются одноимённые каталоги tests и build.

Общий root solution `{{PROJECT_NAME}}.slnx` включает Core, CliApp и их тестовые проекты; workspace наследует рекомендацию `ms-dotnettools.csdevkit`.

`build` собирает библиотеку и приложение в `build`, а `tests` выполняет format-check, xUnit-тесты и smoke-запуск CLI. Для CLI Compose runtime не создаётся: приложение запускается командой `dotnet run --project src/{{PROJECT_NAME}}.CliApp/{{PROJECT_NAME}}.CliApp.csproj`.
