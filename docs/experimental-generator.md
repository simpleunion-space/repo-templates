---
title: "Именованные компоненты"
lang: ru
---

# Именованные компоненты

Используйте `make -f make/Makefile generate` с `COMPONENTS`, `NAME`, `DESTINATION` и при необходимости `CATALOG_VERSION`. Укажите список `профиль=имя` через запятую и новый каталог назначения.

```text
make -f make/Makefile generate NAME=Demo COMPONENTS=net-apiapp=PublicApi,net-apiapp=InternalApi,net-workerapp=Jobs DESTINATION=.tmp/demo
```

Компоненты выбираются внутри одной ветки .NET или Python. Имена уникальны без учёта регистра. Дополнительные API и Web по умолчанию не публикуют порты. Unity требует подходящий образ или Editor, модули и лицензию. Для публикации на Windows, Linux и macOS требуется файловая система с эксклюзивным переименованием каталога. На Windows bind mount в Linux-контейнере это может быть недоступно. В таком случае используйте временную файловую систему контейнера или запустите Make на хосте. Для воспроизведения выпуска используйте локальный тег. [Обновление](../template-update/)
