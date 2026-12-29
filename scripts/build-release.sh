#!/usr/bin/env bash
# Fills <folder> with the files of one release. release.yml zips it and publishes it.
#   bash scripts/build-release.sh <version> <folder>
# The version comes from the commit titles, so it is written into the copy, not into the repository.
set -euo pipefail
version=$1
folder=$2
if [[ ! "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  echo "invalid version: $version" >&2
  exit 1
fi
cd "$(dirname "$0")/.."

# Only tracked files of these paths. Tests, CI and local settings stay out.
git archive HEAD -- .claude-plugin wrappers src skills scripts requirements docs \
  pyproject.toml README.md CHANGELOG.md SECURITY.md LICENSE CLAUDE.md | tar -x -C "$folder"
rm "$folder/scripts/build-release.sh"

init="$folder/src/luna_app_reply/__init__.py"
sed "s/^__version__ = \".*\"/__version__ = \"$version\"/" "$init" >"$init.new"
mv "$init.new" "$init"
grep -qF "__version__ = \"$version\"" "$init" || { echo "no version line in $init" >&2; exit 1; }
# The plugins and extensions carry the same version.
python3 -B "$folder/scripts/build_wrappers.py"
