#!/usr/bin/env sh
set -eu

sh tools/scripts/verify-template.sh

for path in \
    "{{PROJECT_NAME}}.slnx" \
    "src/{{PROJECT_NAME}}.WorkerApp/{{PROJECT_NAME}}.WorkerApp.csproj" \
    "src/{{PROJECT_NAME}}.WorkerApp/Program.cs" \
    "src/{{PROJECT_NAME}}.WorkerApp/Worker.cs" \
    "tests/{{PROJECT_NAME}}.WorkerApp/{{PROJECT_NAME}}.WorkerApp.Tests.csproj" \
    "tests/{{PROJECT_NAME}}.WorkerApp/WorkerTests.cs" \
    "build/{{PROJECT_NAME}}.WorkerApp/.gitkeep" \
    "tools/docker/compose.yaml"; do
    [ -f "$path" ] || {
        printf 'Required worker application path is missing: %s\n' "$path" >&2
        exit 1
    }
done
