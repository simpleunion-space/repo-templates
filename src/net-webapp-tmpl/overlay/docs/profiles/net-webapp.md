# Профиль .NET Web App

Добавляет Razor Pages-приложение с `/health` и integration-тестом. В локальном Compose оно публикуется на `127.0.0.1:${SERVER_PORT:-8080}`; runtime собирается из ASP.NET image без bind mount. При совместном выборе API и Worker все сервисы попадают в один стенд.

Профиль работает без `net-library`; если библиотека выбрана, приложение получает ссылку на `*.Core`. Используйте `make -f make/Makefile up` и `make -f make/Makefile down` для локального стенда.
