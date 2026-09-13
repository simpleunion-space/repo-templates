# Архитектура каталога

Шаблоны расположены в `src`. Профили наследуются по цепочкам `base → net → net-cliapp|net-workerapp|net-webapp|net-desktopapp` и `base → iac-base → ansible|salt`; `python` и `unity` наследуются непосредственно от `base`. Overlay, fragments и удаления дочернего профиля применяются после родителя.

Каждый создаваемый репозиторий содержит `{{PROJECT_NAME}}.code-workspace` в корне. Base задаёт общие recommendations и исключения производных путей, а профиль добавляет только относящиеся к стеку расширения. .NET solution `{{PROJECT_NAME}}.slnx` находится в корне, а его проекты указывают на `src/` и `tests/`.

PowerShell используется на Windows, Bash — на Linux и macOS; оба генератора находятся в `make`. Каждый сначала собирает, преобразует и валидирует дерево во внутреннем temporary-каталоге, затем однократно публикует его в пустое назначение без переименований и перезаписи публичных файлов. Schema v2 manifest’ов содержит `pathRequirements`: `src`, `make`, `tests` и `tools` обязательны, а `docs`, `build` и `tools/docker/compose.yaml` опциональны. Файлы наследуют статус ближайшего размеченного каталога; точное file-правило может его переопределить. .NET, Python и Unity имеют симметричные src/tests-компоненты; IaC, Ansible и Salt сохраняют пустой `tests/.gitkeep`. `build/<component>` обязателен только у .NET, Python и Unity. Это правило относится к создаваемым репозиториям: в самом каталоге тестов есть единственный файл `tests/test_templates.py`, который проверяет все profiles и не зеркалит `src`. `verify` проверяет контракт шаблона, `build` собирает проект, а `tests` запускает проектные тесты и линтеры. Контейнерный Python-тест сравнивает результаты обоих генераторов, включая host bind mount. Root `.github` — отдельная интеграция текущего каталога с GitHub и никогда не копируется генераторами в создаваемые репозитории.

Compose runtime намеренно создают только `net-workerapp` и `net-webapp`. Worker запускается без портов и считается healthy, пока его основной процесс жив; WebApp публикует `/health` на `${SERVER_PORT:-8080}`. CLI, library, Avalonia, Python, Unity и IaC не получают фиктивный runtime Compose.

## Расширение verify/build/tests профилем

`base-template` даёт технологически нейтральные заглушки:
`tools/scripts/verify.sh` целиком делегирует в общую
`verify-template.sh` (её профили никогда не переопределяют — она одна на
всех и проверяет только универсальный base-контракт: обязательные пути,
отсутствие незакрытых `{{ }}` токенов, чистый whitespace в git diff), а
`build.sh`/`tests.sh` — no-op-заглушки ("This profile has no build
step." / "...no project test suite.").

Профиль **полностью заменяет** `tools/scripts/{verify,build,tests}.sh`
своей версией оверлеем (и опционально `tools/docker/*.yaml`, если стек
требует другой образ) — это обычная перезапись файла, а не наследование
кода. Единственное жёсткое правило: собственный `verify.sh` профиля
обязан первым делом вызвать `sh tools/scripts/verify-template.sh`, и
только потом добавлять проверки, специфичные для стека.

Пример полностью разобранной цепочки наследования — `base → net →
net-cliapp`:
- `net-template` заменяет все три скрипта на .NET-версии (`dotnet
  restore`/`build`/`test`/`format`), добавляет `Directory.Build.props`,
  `Directory.Packages.props`, `global.json`, свой `.slnx` и общий
  компонент `{{PROJECT_NAME}}.Core`.
- `net-cliapp-template` (дочерний профиль `net`) не трогает
  `tools/docker/*.yaml` — использует унаследованные от `net` файлы — но
  снова заменяет `verify.sh`/`build.sh`/`tests.sh`: теперь они также
  проверяют/собирают новый компонент `{{PROJECT_NAME}}.CliApp`, а
  `tests.sh` дополнительно делает smoke-run собранного приложения
  (`dotnet run ... | grep -Fx "{{PROJECT_NAME}}"`).

Остальные профили (`net-workerapp`, `net-webapp`, `net-desktopapp`, `python`, `unity`,
`iac-base`, `ansible`, `salt`) следуют тому же паттерну — замена трёх
скриптов оверлеем, обязательный вызов `verify-template.sh` первой
строкой в `verify.sh`; здесь это не расписано для каждого профиля
отдельно, поскольку правило общее для всех.

Генератор создаёт репозиторий только по одному профилю за раз. Объединение
двух соседних профилей в одном репозитории (например, `net-desktopapp` и
`net-cliapp` в общем `.slnx`-решении с общими `Core`/`Adapters`) — это
поддерживаемый, но полностью ручной паттерн: overlay обоих профилей
переносится в репозиторий вручную (второй — с ручным слиянием `.slnx`,
`Directory.Packages.props` и `tools/scripts/*`), и никакой генератор или тест
каталога не проверяет такой репозиторий автоматически при обновлении
исходных профилей. Ведите в таком репозитории `.template-sync.json` (см.
AGENTS.md) и после любого изменения `net-template`/`net-desktopapp-template`/
`net-cliapp-template` вручную сверяйте актуальность слияния.
