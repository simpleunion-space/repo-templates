#!/usr/bin/env sh
set -eu

# This is the catalog root's own verify.sh (not a generated repo's) --
# it checks the base contract first, then catalog-only material that
# generators never copy into a produced repository.
sh tools/scripts/verify-template.sh

for directory in .github .github/workflows docs src/base-template; do
    if [ ! -d "$directory" ]; then
        printf 'Required catalog directory is missing: %s\n' "$directory" >&2
        exit 1
    fi
done

for file in .yamllint \
    docs/_config.yml docs/_layouts/default.html \
    make/New-RepositoryFromTemplate.ps1 make/New-RepositoryFromTemplate.sh \
    tests/test_templates.py tests/test_build_catalog.py tools/build_catalog.py; do
    if [ ! -f "$file" ]; then
        printf 'Required catalog file is missing: %s\n' "$file" >&2
        exit 1
    fi
done
