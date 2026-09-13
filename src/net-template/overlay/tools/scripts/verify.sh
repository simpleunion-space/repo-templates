#!/usr/bin/env sh
set -eu

# Overlay replaces base-template's verify.sh entirely (see
# docs/architecture.md); a child profile (net-cliapp, net-workerapp, net-webapp,
# net-desktopapp) replaces this file again and repeats these Core checks
# rather than inheriting them, since each verify.sh is a full replacement.
sh tools/scripts/verify-template.sh
[ -f "{{PROJECT_NAME}}.slnx" ]

[ -d "build/{{PROJECT_NAME}}.Core" ] || {
    printf '%s\n' 'Required build component is missing: build/{{PROJECT_NAME}}.Core' >&2
    exit 1
}

[ -f "src/{{PROJECT_NAME}}.Core/{{PROJECT_NAME}}.Core.csproj" ]
[ -f "tests/{{PROJECT_NAME}}.Core/{{PROJECT_NAME}}.Core.Tests.csproj" ]
