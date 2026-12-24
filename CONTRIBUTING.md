# Вклад в каталог / Contributing

Используйте шаблон бага или предложения в разделе Issues. Укажите профиль, версию каталога, ОС и команды Make. Добавьте ожидаемый результат и фактический вывод без секретов.

Перед запросом на слияние выполните из корня каталога:

```text
make -f make/Makefile verify
make -f make/Makefile tests
make -f make/Makefile build CONFIG=Release
```

Для изменения профиля сгенерируйте проект в новом каталоге, например `builds/demo/`, и прогоните применимые команды его Makefile. Сопроводите изменение проверкой и обновите русскую и английскую документацию. Новые исходные файлы включаются в локальный архив каталога после добавления в индекс Git.

Указывайте версии для контейнерных образов и других зависимостей.

Уязвимости сообщайте по процедуре из [SECURITY.md](SECURITY.md).

## English

Use the bug or feature form in Issues. Include the profile, catalog version, operating system, Make commands, expected result, and relevant output with secrets removed.

Run the three catalog checks above before opening a pull request. For profile changes, generate a fresh project in a new directory such as `builds/demo/` and run its applicable Make targets. Add a regression check and update the Russian and English documentation. The local catalog archive includes new source files after they are added to the Git index.

Use version references for container images, and other dependencies.

Follow [SECURITY.md](SECURITY.md) for vulnerability reports.
