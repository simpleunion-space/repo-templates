---
layout: default
title: Покрытие инструментов каталога
lang: ru
---

# Покрытие инструментов каталога

Цель `make -f make/Makefile tests` измеряет Python-инструменты самого `repo-template` с помощью branch-aware покрытия и проверяет пороги независимо: не менее 50% строк и 50% ветвей. Отсутствующий отчёт, нулевое число ветвей или повреждённые счётчики завершают проверку ошибкой.

Область измерения — Python-файлы в `tools/`, включая сборщик каталога, генератор и updater. Тесты запускаются через `unittest`. Итог печатается в выводе `make -f make/Makefile tests`.

Команда `make -f make/Makefile tests` применяет минимальные пороги через внутренний `check_root_coverage.py`.

[English version](../root-coverage_EN/)
