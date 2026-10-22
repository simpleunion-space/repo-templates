# Профиль .NET Desktop App

Профиль добавляет кроссплатформенное Avalonia-приложение `src/{{PRJ_NAME}}.DesktopApp`. Версии Avalonia объединяются с версиями остальных компонентов в `Directory.Packages.props`. Если при генерации выбран `net-library`, приложение получает ссылку на `*.Core`.

Общий root solution `{{PRJ_NAME}}.slnx` включает выбранные проекты и их тестовые проекты; workspace наследует рекомендацию `ms-dotnettools.csdevkit`.

`build` собирает desktop-приложение в `builds/<компонент>/<конфигурация>/`. `tests` проверяет форматирование и запускает xUnit. Headless-тест загружает тему и разметку окна в памяти. Coverlet учитывает `.axaml` в общем покрытии. Для нативного запуска GUI на хосте используйте `dotnet run --project src/{{PRJ_NAME}}.DesktopApp/{{PRJ_NAME}}.DesktopApp.csproj`.
