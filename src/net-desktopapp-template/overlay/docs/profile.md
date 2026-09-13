# Профиль .NET Desktop App

Профиль наследует `src/{{PROJECT_NAME}}.Core` из `net` и добавляет кроссплатформенное Avalonia-приложение `src/{{PROJECT_NAME}}.DesktopApp`. Версия Avalonia закреплена в `Directory.Packages.props`.

Общий root solution `{{PROJECT_NAME}}.slnx` включает Core, DesktopApp и их тестовые проекты; workspace наследует рекомендацию `ms-dotnettools.csdevkit`.

`build` собирает библиотеку и desktop-приложение в `build`, а `tests` запускает format-check и xUnit-тесты без открытия графического интерфейса. Compose runtime не создаётся: после проверок запускайте GUI нативно на хосте командой `dotnet run --project src/{{PROJECT_NAME}}.DesktopApp/{{PROJECT_NAME}}.DesktopApp.csproj`.
