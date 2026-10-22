# Профиль MkDocs Site

Профиль создаёт отдельный сайт документации на MkDocs Material, а не Python-пакет. Исходные страницы находятся в `src/site`, навигация — в `mkdocs.yml`; `build` и `tests` запускают строгую сборку и проверку навигации.

Локальный Compose-стенд собирает статический сайт и обслуживает его через Nginx на `127.0.0.1:${DOCS_PORT:-8000}`. Запускайте его командами `make -f make/Makefile up` и `make -f make/Makefile down`.
