# Профиль `net-unity`

Профиль добавляет Unity-проект на C# в `src/{{PRJ_NAME}}` со стартовой сценой, runtime-кодом и EditMode-тестом. Версия Editor задана в `ProjectSettings/ProjectVersion.txt`. В `tests/{{PRJ_NAME}}/unity-runner.json` задаются тестовый режим и путь сцены сборки внутри `Assets/`. Профиль можно объединять с другими .NET-компонентами. Библиотека `net-library` подключается к Unity явно при необходимости.

## Настройка

1. Установите Unity CLI версии `1.0.1` или новее и Editor версии из проекта. Для установки конкретной версии CLI через его обновление используйте `unity self-update --target 1.0.1`. Если CLI установлен через пакетный менеджер, выберите версию в нём. Для сборки установите модуль поддержки нужной платформы. [Установка версии Unity CLI](https://docs.unity.com/en-us/unity-cli/use-unity-cli#install-a-specific-unity-cli-version)
2. Активируйте Unity Personal на машине через Unity Hub. Сервисная учётная запись аутентифицирует CLI в Unity Cloud. Локальная лицензия разрешает запуск Editor. [Лицензии и учётные записи Unity CLI](https://docs.unity.com/en-us/unity-cli/reference/accounts-licenses-cloud-commands)
3. Задайте ключи [сервисной учётной записи Unity](https://docs.unity.com/en-us/unity-cli/use-unity-cli#sign-in-as-a-service-account) в окружении процесса или в локальном `.env`, который игнорируется Git.

```dotenv
UNITY_SERVICE_ACCOUNT_ID=идентификатор_ключа
UNITY_SERVICE_ACCOUNT_SECRET=секрет_ключа
```

Значения из окружения процесса имеют приоритет. Разрешены значения без кавычек, в одинарных или двойных кавычках. Переменные для контейнерных проверок задаются отдельно в окружении процесса.

Чтобы использовать один файл в нескольких репозиториях, запустите `make -f make/Makefile tests UNITY_ENV_FILE="путь к .env"`. Принимаются абсолютные пути и пути относительно корня проекта. Та же настройка применяется при сборке Unity.

## Команды

```text
make -f make/Makefile verify
make -f make/Makefile build CONFIG=Debug
make -f make/Makefile tests
```

`verify` проверяет структуру, манифест пакетов, версию Editor и выбранную сцену через Compose. Make проверяет версию CLI и запускает `unity build` или `unity test` на временной копии проекта на хосте. Копирование исключает корневые кэши Unity и локальные секреты по общему правилу шаблона, сохраняет обычные вложенные Assets и файл `.env.example`, отклоняет символические ссылки и junction. Перед публикацией Player проверяются его пути и отсутствие локальных файлов. Пути `file:` задаются относительно `Packages/` и должны вести к файлам или каталогам внутри копии. Если решение содержит обычные .NET-проекты, их задачи выполняет Compose. Make сохраняет общий Markdown-отчёт.

Цель сборки по умолчанию — `linux64` (`StandaloneLinux64`). Поддерживаются также `StandaloneWindows`, `StandaloneWindows64`, `StandaloneOSX`, `Android` (APK), `WebGL` и `iOS`. Выберите цель через `UNITY_BUILD_TARGET`. Проверка Windows требует исполняемый файл и каталог данных, macOS — `.app` с `Contents/Info.plist` и `Contents/MacOS`, Android — APK с манифестом, WebGL — `index.html` и каталог `Build`, iOS — проект Xcode и каталог `Data`. Для переопределения путей к CLI и Editor используйте `UNITY_CLI` и `UNITY_EDITOR_PATH`. Отдельное ограничение времени `UNITY_TASK_TIMEOUT` задаётся в секундах, по умолчанию используется общий тайм-аут задачи. `CONFIG=Debug` включает Development Build.

Артефакты Linux Player лежат в `builds/{{PRJ_NAME}}/debug/linux64/`. Для публикации сборки нужны непустой файл `.x86_64` и каталог данных `{{PRJ_NAME}}_Data/`. Очищенные журналы сборки сохраняются в `.tmp/unity-build/<run-id>/{{PRJ_NAME}}/`. Журнал тестов и NUnit XML лежат в `.tmp/unity/<run-id>/{{PRJ_NAME}}/`. Проверка требует непустой отчёт текущего запуска со всеми пройденными тестами. Для покрытия Unity используется отдельная настройка Unity Code Coverage.

В `Packages/manifest.json` указывайте версию пакета SemVer или относительный путь `file:` внутри проекта. `verify` отклоняет `latest` и ссылки на ветки.
