# Профиль `net-unity`

Профиль `net-unity` добавляет Unity-клиент на C# с Runtime и EditMode assembly definitions в `src/{{PRJ_NAME}}`. Он наследует .NET-основу `net`, поэтому Unity можно объединять с любыми .NET-компонентами. Библиотека `net-library` автоматически к Unity не подключается. Каталог `tests/{{PRJ_NAME}}` содержит настройки тестового запуска в `unity-runner.json`; `builds/{{PRJ_NAME}}/<config>` создаётся при появлении артефактов приложения.

Есть два пути выполнения.

- **Контейнерный.** Для Unity `6000.3.28f1` Compose выбирает `unityci/editor:ubuntu-6000.3.28f1-linux-il2cpp-3` и цель `linux64` автоматически. Задайте `UNITY_EDITOR_IMAGE` для другой версии Unity или другого совместимого образа. Цель меняется через `UNITY_BUILD_TARGET`. Из корня репозитория запускайте `make -f make/Makefile build CONFIG=Debug` и `make -f make/Makefile tests`.
- **Нативный:** откройте `src/{{PRJ_NAME}}` в установленном Unity Editor или используйте его batchmode для тестов и сборок платформ, модули которых установлены. iOS требует macOS, Xcode и доступного iOS Build Support. Android и другие платформы также требуют соответствующих модулей Unity и SDK.

[Активация Unity Personal в GameCI](https://game.ci/docs/github/activation/)

Активируйте Unity Personal в Unity Hub. Перед запуском задайте `UNITY_EMAIL` и `UNITY_PASSWORD` в локальном сеансе. На Windows можно ввести данные через `Get-Credential` и заполнить переменные окружения. По завершении очистите их.

```powershell
$unityCredential = Get-Credential -Message 'Unity ID'
$env:UNITY_EMAIL = $unityCredential.UserName
$env:UNITY_PASSWORD = $unityCredential.GetNetworkCredential().Password
```

Make ищет ULF на хосте. Приоритет такой.

1. `UNITY_LICENSE_FILE` — явный абсолютный путь или путь относительно корня репозитория. Пример PowerShell — `$env:UNITY_LICENSE_FILE = 'C:\Licenses\Unity_lic.ulf'`. Ошибка чтения этого файла завершает команду.
2. `UNITY_LICENSE` — содержимое ULF из окружения.
3. Стандартный файл Unity для текущей ОС.

| OS | Unity Personal ULF |
| --- | --- |
| Windows | `%PROGRAMDATA%\Unity\Unity_lic.ulf`, `%LOCALAPPDATA%\VirtualStore\ProgramData\Unity\Unity_lic.ulf` |
| Linux | `~/.local/share/unity3d/Unity/Unity_lic.ulf` |
| macOS | `/Library/Application Support/Unity/Unity_lic.ulf` |

Сборка и тесты используют временные копии Unity-проекта. Linux Player в `builds/{{PRJ_NAME}}/debug/linux64/` имеет расширение `.x86_64`. Раннер активирует и возвращает лицензию в контейнере с `python3` и `unity-editor`. Очищенные журналы и свежий XML остаются в `.tmp/unity-build/{{PRJ_NAME}}/` и `.tmp/unity/{{PRJ_NAME}}/`. XML должен содержать хотя бы один тест, и все тесты должны пройти.

Версия редактора фиксируется в `src/{{PRJ_NAME}}/ProjectSettings/ProjectVersion.txt`.

Workspace рекомендует `ms-dotnettools.csdevkit` и `Unity.unity-debug`; он не передаёт лицензию Unity и не запускает editor автоматически.
