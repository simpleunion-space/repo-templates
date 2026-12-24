---
layout: default
title: Каталог шаблонов репозиториев
lang: ru
permalink: /
---

# Каталог шаблонов репозиториев

Создавайте репозитории с едиными командами Make и профилями для .NET, Python, документации и инфраструктуры.

## Быстрый старт

Запустите команду из корня каталога. Для генерации нужны Make и Python 3.11 или новее, для проверок сгенерированного репозитория — Docker Compose.

```shell
make -f make/Makefile generate PROFILE=base NAME=Demo DESTINATION=builds/demo
```

## Частые задачи

<ul class="task-links" role="list">
  <li><a href="architecture.md">Выбрать профиль</a><p>Дерево профилей, правила объединения и состав файлов.</p></li>
  <li><a href="template-adoption.md">Подключить шаблон</a><p>Первичное применение к существующему репозиторию.</p></li>
  <li><a href="template-update.md">Обновить шаблоны</a><p>Планирование и применение изменений между версиями.</p></li>
  <li><a href="changelog.md">Посмотреть историю изменений</a><p>Что изменилось в каждой версии каталога.</p></li>
</ul>
