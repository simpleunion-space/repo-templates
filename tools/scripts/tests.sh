#!/usr/bin/env sh
set -eu

python3 -m unittest discover -s tests -p 'test_*.py'

shell_files=$(find make tools src -type f -name '*.sh' -print)
[ -n "$shell_files" ] && printf '%s\n' "$shell_files" | xargs shellcheck -x

yaml_files=$(find .github tools src -type f \( -name '*.yaml' -o -name '*.yml' \) -print)
[ -n "$yaml_files" ] && printf '%s\n' "$yaml_files" | xargs yamllint -c .yamllint

# Redirected off the (read-only-mounted) repo tree, which ruff's default
# in-repo cache location cannot write to.
export RUFF_CACHE_DIR=/tmp/ruff-cache
ruff check tests tools
ruff format --check tests tools
pwsh -NoProfile -Command "Invoke-ScriptAnalyzer -Path make/New-RepositoryFromTemplate.ps1 -ExcludeRule PSAvoidAssignmentToAutomaticVariable,PSUseShouldProcessForStateChangingFunctions,PSUseApprovedVerbs,PSUseSingularNouns -EnableExit"
