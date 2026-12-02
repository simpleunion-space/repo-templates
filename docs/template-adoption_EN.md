---
title: "Adopt a catalog release"
lang: en
---

# Adopt a catalog release

Select a catalog version with a trusted local `v<version>` tag. Run `make -f make/Makefile generate` with `CATALOG_VERSION` and a temporary destination. Check the selected profiles and their parents, then align the project with `contract.pathRequirements` from that release.

Copy the verified `templates.json` and explicitly list updater-owned files in `managedPaths`, for example `["make/common.mk", ".editorconfig"]`. Review project differences before recording adoption. The updater also owns the version entries in `templates.json`. Generated repositories infer managed files from the rendered releases.

Add `/.tmp/` and `/reports/` to the project root's `.gitignore` before planning. Check that existing exceptions still leave the updater's output paths ignored.

Legacy records can inform the choice of inputs. Review the plan produced by the [updater](../template-update_EN/) before changing the project.
