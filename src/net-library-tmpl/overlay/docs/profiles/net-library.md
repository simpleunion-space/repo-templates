# Профиль .NET Library

Добавляет библиотеку `src/{{PRJ_NAME}}.Core` и парный xUnit-проект в `tests/`. Проекты автоматически добавляются в root solution. При генерации с app-профилями приложение получает project reference на библиотеку.

При создании репозитория укажите `PROFILE=net-library` либо включите `net-library` в список `WITH_PROFILES` у цели `generate` каталога шаблонов. `build` собирает библиотеку в `builds/{{PRJ_NAME}}.Core/<config>`. `tests` проверяет форматирование и запускает xUnit.
