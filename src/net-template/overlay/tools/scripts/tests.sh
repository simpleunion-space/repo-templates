#!/usr/bin/env sh
set -eu

dotnet format "{{PROJECT_NAME}}.slnx" --verify-no-changes
dotnet test "{{PROJECT_NAME}}.slnx" --no-restore
