---
layout: default
title: Repository Template Catalog
lang: en
permalink: /index_EN/
---

# Repository Template Catalog

Create repositories with shared Make commands and profiles for .NET, Python, documentation, and infrastructure.

## Quick start

Run this from the catalog root with Make and Python 3.12. Checks in the generated repository require Docker Compose.

```shell
make -f make/Makefile generate PROFILE=base NAME=Demo DESTINATION=.tmp/demo
```

## Common tasks

<ul class="task-links" role="list">
  <li><a href="../architecture_EN/">Choose a profile</a><p>Profile inheritance, supported combinations, and generated files.</p></li>
  <li><a href="../template-adoption_EN/">Adopt a template</a><p>Apply a catalog release to an existing repository.</p></li>
  <li><a href="../template-update/" hreflang="ru">Update templates (Russian)</a><p>Plan and apply changes between catalog releases.</p></li>
  <li><a href="../changelog_EN/">Read the changelog</a><p>Changes in each catalog version.</p></li>
</ul>
