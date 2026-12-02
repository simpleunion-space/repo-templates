FROM python:{{PYTHON_VERSION}}-slim-bookworm

RUN apt-get update && apt-get install -y --no-install-recommends git=1:2.39.5-0+deb12u3 && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml /tmp/project-dev.toml
RUN python -c 'import tomllib; print(*tomllib.load(open("/tmp/project-dev.toml", "rb"))["dependency-groups"]["dev"], sep="\n")' \
       > /tmp/project-dev.txt \
    && python -m pip install --no-cache-dir -r /tmp/project-dev.txt \
    && rm -f /tmp/project-dev.toml /tmp/project-dev.txt
