FROM python:{{PYTHON_VERSION}}-slim

RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*

RUN python -m pip install --no-cache-dir \
    "build>=1.2,<2" \
    "hatchling>=1.27,<2" \
    "pytest>=8.3,<9" \
    "coverage>=7.10,<8" \
    "ruff>=0.11,<1"
