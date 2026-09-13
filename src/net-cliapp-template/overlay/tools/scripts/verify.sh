#!/usr/bin/env sh
set -eu

# Replaces net-template's verify.sh rather than extending it, so only this
# profile's own CliApp paths are listed below -- the inherited Core
# component isn't re-checked explicitly here (dotnet build/test in
# build.sh/tests.sh would still fail if it were missing).
sh tools/scripts/verify-template.sh

for path in \
    "{{PROJECT_NAME}}.slnx" \
    "src/{{PROJECT_NAME}}.CliApp/{{PROJECT_NAME}}.CliApp.csproj" \
    "src/{{PROJECT_NAME}}.CliApp/Program.cs" \
    "tests/{{PROJECT_NAME}}.CliApp/{{PROJECT_NAME}}.CliApp.Tests.csproj" \
    "build/{{PROJECT_NAME}}.CliApp/.gitkeep"; do
    [ -f "$path" ] || {
        printf 'Required CLI application path is missing: %s\n' "$path" >&2
        exit 1
    }
done
