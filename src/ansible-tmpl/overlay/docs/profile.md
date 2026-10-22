# Профиль Ansible


Workspace рекомендует `redhat.ansible` поверх общих рекомендаций; это не запускает playbook или ansible-lint автоматически.
Профиль создаёт `src/playbooks`, `src/roles` и `src/inventories` на базе IaC. В `tests/` можно добавлять Python unit-тесты. Команда `tests` запускает `unittest discover` при наличии тестовых файлов, затем запускает фиксированную версию ansible-lint в Docker. Цель `build` сообщает о неприменимости. Обязательные пути Ansible перечислены в манифесте. Проверки ограничены локальными тестами и линтингом.

Подробнее: [контракт Local VM](local-vm-contract.md).
