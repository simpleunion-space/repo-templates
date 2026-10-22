# Профиль `python-workerapp`

Профиль добавляет отдельный Python-компонент в `src/workerapp` со своим `pyproject.toml`, тестами в `tests/workerapp` и результатом сборки в `builds/workerapp/<config>`. Он может использовать `python-library`, если этот профиль выбран вместе с приложением.

Long-running Python worker that handles graceful termination without a queue.
