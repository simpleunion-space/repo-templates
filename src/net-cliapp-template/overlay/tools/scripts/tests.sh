#!/usr/bin/env sh
set -eu

dotnet format "{{PROJECT_NAME}}.slnx" --verify-no-changes
dotnet test "{{PROJECT_NAME}}.slnx" --no-restore
# Smoke-runs the built CLI end to end (not just unit tests): a
# generated app prints its own project name, so this fails loudly if the
# published entry point is broken in a way unit tests wouldn't catch.
dotnet run --project "src/{{PROJECT_NAME}}.CliApp/{{PROJECT_NAME}}.CliApp.csproj" --no-restore | grep -Fx "{{PROJECT_NAME}}"
