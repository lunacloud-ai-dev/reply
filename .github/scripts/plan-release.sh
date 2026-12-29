#!/usr/bin/env bash
# Prints skip=true, or skip=false and version=X.Y.Z, for the commit at HEAD.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
if [ ! -f scripts/build-release.sh ]; then echo "skip=true"; exit 0; fi
if [ -n "$(git tag --list 'v*' --contains HEAD)" ]; then echo "skip=true"; exit 0; fi
last=$(git tag --list 'v*' --merged HEAD | grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' | sort -V | tail -1 || true)
if [ -z "$last" ]; then echo "skip=false"; echo "version=0.1.0"; exit 0; fi
# One line per commit, plus any BREAKING CHANGE footer. A merge commit counts through its pull
# request title; default "Merge ..." subjects say nothing about the change.
lines=$(git log --format='%s%n%b' "$last..HEAD" | grep -E '^BREAKING[ -]CHANGE: ' || true)
lines+=$'\n'$(git log --format=%s "$last..HEAD" | grep -vE '^Merge (pull request|branch|remote-tracking) ' || true)
bump=$("$here/next-bump.sh" <<<"$lines")
IFS=. read -r major minor patch <<<"${last#v}"
case $bump in
  major) version="$((major + 1)).0.0" ;;
  minor) version="$major.$((minor + 1)).0" ;;
  *) version="$major.$minor.$((patch + 1))" ;;
esac
echo "skip=false"
echo "version=$version"
