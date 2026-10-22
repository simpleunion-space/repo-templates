FROM ubuntu:24.04

ARG DEBIAN_FRONTEND=noninteractive

ENV PATH="/opt/catalog-tools/bin:${PATH}"

COPY requirements-dev.txt /tmp/catalog-requirements-dev.txt

RUN apt-get update \
    && apt-get install --yes --no-install-recommends build-essential ca-certificates git python3 python3-venv ruby-full \
    && python3 -m venv /opt/catalog-tools \
    && /opt/catalog-tools/bin/pip install --no-cache-dir -r /tmp/catalog-requirements-dev.txt \
    && rm -rf /var/lib/apt/lists/*

COPY jekyll.version /tmp/catalog-jekyll.version
RUN gem install --no-document jekyll --version "$(cat /tmp/catalog-jekyll.version)"
