# Вклад в каталог / Contributing

Используйте шаблон бага или предложения в разделе Issues. Укажите профиль, версию каталога, ОС и команды Make. Добавьте ожидаемый результат и фактический вывод без секретов.

Перед запросом на слияние выполните из корня каталога:

```text
make -f make/Makefile verify
make -f make/Makefile tests
make -f make/Makefile build CONFIG=Release
```

Для изменения профиля сгенерируйте проект в новом каталоге под `.tmp/` и прогоните применимые команды его Makefile. Сопроводите изменение проверкой и обновите русскую и английскую документацию. Добавляйте в `tools/catalog-files.txt` новые исходные файлы каталога и удаляйте из списка пути, которые исчезли.

Указывайте версии для Actions, контейнерных образов и других зависимостей.

Уязвимости сообщайте по процедуре из [SECURITY.md](SECURITY.md).

## English

Use the bug or feature form in Issues. Include the profile, catalog version, operating system, Make commands, expected result, and relevant output with secrets removed.

Run the three catalog checks above before opening a pull request. For profile changes, generate a fresh project under `.tmp/` and run its applicable Make targets. Add a regression check and update the Russian and English documentation. Keep `tools/catalog-files.txt` in sync when adding or removing catalog sources.

Use version references for Actions, container images, and other dependencies.

Follow [SECURITY.md](SECURITY.md) for vulnerability reports.
