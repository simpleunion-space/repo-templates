#!/usr/bin/env sh
set -eu

# Shared base contract. Every profile inherits this file unchanged --
# never override it; add profile-specific checks to your own verify.sh
# instead, calling this script first (see docs/architecture.md).

for directory in src tests make tools tools/scripts tools/docker; do
    if [ ! -d "$directory" ]; then
        printf 'Required directory is missing: %s\n' "$directory" >&2
        exit 1
    fi
done

for file in README.md README_EN.md AGENTS.md AGENTS_EN.md CODESTYLE.md CODESTYLE_EN.md "{{PROJECT_NAME}}.code-workspace" .dockerignore \
    make/Makefile tools/scripts/verify.sh tools/scripts/verify-template.sh tools/scripts/build.sh tools/scripts/tests.sh tools/docker/Dockerfile \
    tools/docker/verify.yaml tools/docker/build.yaml tools/docker/tests.yaml; do
    if [ ! -f "$file" ]; then
        printf 'Required file is missing: %s\n' "$file" >&2
        exit 1
    fi
done

# Catches leftover double-brace placeholders a generator failed to
# substitute. Built from two literal brace characters so this check's own
# source line can't trip itself.
token_start='{'
token_start="${token_start}${token_start}"
if grep -R -F "$token_start" . --exclude-dir=.git >/dev/null 2>&1; then
    printf '%s\n' 'Unresolved template tokens found.' >&2
    exit 1
fi

# Only meaningful inside a real Git working tree -- not every consumer of a
# generated repository has one yet (e.g. right after generation, before
# `git init`), so this whole check is skipped rather than failing.
if command -v git >/dev/null 2>&1 && git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    git diff --check
    git diff --cached --check
fi
