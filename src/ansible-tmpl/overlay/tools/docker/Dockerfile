FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*

RUN python -m pip install --no-cache-dir "ansible-lint[lock]==26.8.0"
