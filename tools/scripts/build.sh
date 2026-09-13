#!/usr/bin/env sh
set -eu

temporary_root=$(mktemp -d)
cleanup() {
    rm -rf "$temporary_root"
}
trap cleanup EXIT HUP INT TERM

# catalog and site are independent artifacts for different consumers (see
# docs/development.md) -- built together here only for local convenience.
python3 -m tools.build_catalog --output-dir "$temporary_root/catalog"
jekyll build --disable-disk-cache --source docs --destination "$temporary_root/site"

mkdir -p build
rm -rf build/catalog build/site
mv "$temporary_root/catalog" build/catalog
mv "$temporary_root/site" build/site

printf '%s\n' 'Built local catalog and Pages artifacts in build/.'
