FROM python:3.12-slim-bookworm

RUN apt-get update && apt-get install -y --no-install-recommends git=1:2.39.5-0+deb12u3 && rm -rf /var/lib/apt/lists/*

RUN python -m pip install --no-cache-dir "ansible-lint[lock]==26.8.0"
