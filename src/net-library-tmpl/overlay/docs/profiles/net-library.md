# Профиль .NET Library

Добавляет библиотеку `src/{{PRJ_NAME}}.Core` и парный xUnit-проект в `tests/`. Проекты автоматически добавляются в root solution. При генерации с app-профилями приложение получает project reference на библиотеку.

Профиль можно использовать отдельно (`--profile net-library`) или подключить к API/Web/Worker через повторяемый `--with-profile net-library`. `build` собирает библиотеку в `builds/{{PRJ_NAME}}.Core/<config>`; `tests` запускает format-check и xUnit.
