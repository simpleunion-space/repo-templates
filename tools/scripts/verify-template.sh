#!/usr/bin/env sh
set -eu

# The catalog root's own copy of the base contract check -- logically the
# same rules as src/base-template/tools/scripts/verify-template.sh, but the
# unresolved-token scan below deliberately prunes src/ (the templates
# themselves legitimately contain unresolved {{ }} tokens; a generated
# repository does not).

for directory in src tests make tools tools/scripts tools/docker; do
    if [ ! -d "$directory" ]; then
        printf 'Required directory is missing: %s\n' "$directory" >&2
        exit 1
    fi
done

for file in README.md README_EN.md AGENTS.md AGENTS_EN.md CODESTYLE.md CODESTYLE_EN.md repo-template.code-workspace .dockerignore \
    make/Makefile tools/scripts/verify.sh tools/scripts/verify-template.sh tools/scripts/build.sh tools/scripts/tests.sh tools/docker/Dockerfile \
    tools/docker/verify.yaml tools/docker/build.yaml tools/docker/tests.yaml tools/docker/compose.yaml; do
    if [ ! -f "$file" ]; then
        printf 'Required file is missing: %s\n' "$file" >&2
        exit 1
    fi
done

unresolved_paths=$(find . \
    -path './.git' -prune -o \
    -path './.cache' -prune -o \
    -path './.tmp' -prune -o \
    -path './src' -prune -o \
    -name '*{{*' -print)
if [ -n "$unresolved_paths" ]; then
    printf '%s\n' 'Unresolved template tokens found in catalog paths:' >&2
    printf '%s\n' "$unresolved_paths" >&2
    exit 1
fi

if command -v git >/dev/null 2>&1 && git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    git diff --check
    git diff --cached --check
fi
