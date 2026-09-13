#!/usr/bin/env sh
set -eu

# Every profile replaces this file entirely and must call
# verify-template.sh first (see docs/architecture.md); this base version is
# the "no profile" case, so it does nothing else.
exec sh tools/scripts/verify-template.sh
