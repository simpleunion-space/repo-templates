FROM ubuntu:24.04

ARG DEBIAN_FRONTEND=noninteractive

ENV PATH="/opt/catalog-tools/bin:${PATH}"

COPY requirements-dev.txt /tmp/catalog-requirements-dev.txt

RUN apt-get update \
    && apt-get install --yes --no-install-recommends build-essential=12.10ubuntu1 \
       ca-certificates=20261130ubuntu0.24.04.1 git=1:2.43.0-1ubuntu7.5 \
       python3=3.12.3-0ubuntu2.1 python3-venv=3.12.3-0ubuntu2.1 ruby-full=1:3.2~ubuntu1 \
    && python3 -m venv /opt/catalog-tools \
    && /opt/catalog-tools/bin/pip install --no-cache-dir -r /tmp/catalog-requirements-dev.txt \
    && rm -rf /var/lib/apt/lists/*

COPY jekyll.version /tmp/catalog-jekyll.version
RUN gem install --no-document jekyll --version "$(cat /tmp/catalog-jekyll.version)"
