# Профиль .NET Worker App

Добавляет долгоживущий Worker Service без HTTP API и UI, с тестом завершения по `CancellationToken`. В Compose сервис запускается без портов и bind mount; healthcheck проверяет, что процесс PID 1 жив. При совместном выборе профилей он входит в общий локальный стенд.

Профиль работает без `net-library`; если библиотека включена в генерацию, Worker получает ссылку на `*.Core`. Команды стенда: `make -f make/Makefile up` и `make -f make/Makefile down`.


Имя проекта по умолчанию — `<имя-репозитория>.WorkerApp`. Чтобы задать другое при создании репозитория, передайте `WORKERAPP_NAME=<имя>` цели `generate` в каталоге шаблонов.
