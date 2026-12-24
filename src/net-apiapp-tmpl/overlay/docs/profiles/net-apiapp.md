# Профиль .NET API App

Добавляет минимальное ASP.NET Core HTTP API с `/health` и integration-тестом. Ответ `/health` содержит `status`, `project` и имя текущего API в `component`. В локальном Compose сервис публикуется на `127.0.0.1:${API_PORT:-8081}`. Контейнер собирается из ASP.NET runtime image и не использует bind mount.

Профиль можно объединять с любыми профилями ветки .NET, включая `net-webapp`, `net-workerapp`, `net-desktopapp`, `net-unity` и `net-library`. Общая .NET-основа применяется один раз; API добавляется в общий solution и runtime Compose-стенд.


Имя проекта по умолчанию — `<имя-репозитория>.Api`. Чтобы задать другое при создании репозитория, передайте `APIAPP_NAME=<имя>` цели `generate` в каталоге шаблонов.
