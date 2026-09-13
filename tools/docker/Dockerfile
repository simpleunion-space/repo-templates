FROM mcr.microsoft.com/powershell:7.5-ubuntu-24.04

ARG DEBIAN_FRONTEND=noninteractive

ENV PATH="/opt/catalog-tools/bin:${PATH}"

# ruff/yamllint versions here must match pyproject.toml's [project.
# optional-dependencies] dev extra (kept separate because this Dockerfile's
# build context is tools/docker/ itself, which cannot COPY the repo root's
# pyproject.toml to install from it directly).
RUN apt-get update \
    && apt-get install --yes --no-install-recommends bash build-essential git python3 python3-venv ruby-full shellcheck \
    && python3 -m venv /opt/catalog-tools \
    && /opt/catalog-tools/bin/pip install --no-cache-dir "ruff==0.16.5" "yamllint==1.37.1" \
    && gem install --no-document jekyll -v 4.4.1 \
    && pwsh -NoProfile -Command "Set-PSRepository -Name PSGallery -InstallationPolicy Trusted; Install-Module PSScriptAnalyzer -RequiredVersion 1.25.0 -Scope AllUsers -Force" \
    && rm -rf /var/lib/apt/lists/*
