---
layout: default
title: Repository Template Catalog
lang: en
permalink: /index_EN/
---

# Repository Template Catalog

Create repositories with shared Make commands and profiles for .NET, Python, documentation, and infrastructure.

## Quick start

Run this from the catalog root with Make and Python 3.11 or later. Checks in the generated repository require Docker Compose.

```shell
make -f make/Makefile generate PROFILE=base NAME=Demo DESTINATION=builds/demo
```

## Common tasks

<ul class="task-links" role="list">
  <li><a href="architecture_EN.md">Choose a profile</a><p>Profile inheritance, supported combinations, and generated files.</p></li>
  <li><a href="template-adoption_EN.md">Adopt a template</a><p>Apply a catalog release to an existing repository.</p></li>
  <li><a href="template-update_EN.md">Update templates</a><p>Plan and apply changes between catalog releases.</p></li>
  <li><a href="changelog_EN.md">Read the changelog</a><p>Changes in each catalog version.</p></li>
</ul>
