#!/usr/bin/env bash
# Builds the one release asset: <name>-<version>.zip, holding a <name>-<version>/ folder.
#   pack-release.sh <name> <version> <output-dir>
# scripts/build-release.sh <version> <folder> decides what goes into the folder.
set -euo pipefail
name=$1; version=$2; out=$3
for value in "$name" "$version"; do
  if [[ ! "$value" =~ ^[A-Za-z0-9._-]+$ || "$value" == *..* ]]; then
    echo "invalid name or version: $value" >&2
    exit 1
  fi
done
mkdir -p "$out"; out=$(cd -- "$out" && pwd)
folder="$name-$version"
[ ! -e "$out/$folder.zip" ] || { echo "$out/$folder.zip already exists" >&2; exit 1; }
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
mkdir "$stage/$folder"
bash scripts/build-release.sh "$version" "$stage/$folder"
[ -n "$(find "$stage/$folder" -type f -print -quit)" ] || { echo "build-release.sh produced no files" >&2; exit 1; }
(cd -- "$stage" && zip -qrXy "$out/$folder.zip" "$folder")
echo "$out/$folder.zip"
