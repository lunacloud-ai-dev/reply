#!/usr/bin/env bash
# Tests for plan-release.sh in a throwaway git repo. Run: .github/scripts/test-plan-release.sh
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
cd "$work"
git init -q
commit() { git -c user.name=t -c user.email=t@example.com -c commit.gpgsign=false commit -q --allow-empty "$@"; }
expect() {
  got=$(bash "$here/plan-release.sh" | paste -sd' ' -)
  [ "$got" = "$1" ] || { echo "FAIL ($2): want '$1' got '$got'"; exit 1; }
}
commit -m "feat: start"
expect "skip=true" "no build script"
mkdir scripts && touch scripts/build-release.sh
expect "skip=false version=0.1.0" "first release"
git tag v0.1.0
expect "skip=true" "already released"
commit -m "fix: a"
expect "skip=false version=0.1.1" "fix"
commit -m "feat: b"
expect "skip=false version=0.2.0" "feature"
git tag v0.2.0
git checkout -q -b topic
commit -m "docs: c"
git checkout -q -
git -c user.name=t -c user.email=t@example.com -c commit.gpgsign=false merge -q --no-ff -m "feat: title of the pull request" topic
expect "skip=false version=0.3.0" "merge commit with a pull request title"
commit -m "refactor: c" -m "BREAKING CHANGE: d"
expect "skip=false version=1.0.0" "breaking footer"
for bad in "../evil" "a/b" "1..2" 'a\b'; do
  if bash "$here/pack-release.sh" "$bad" "1.0.0" "$work/out" >/dev/null 2>&1; then
    echo "FAIL (pack-release accepted name '$bad')"; exit 1
  fi
  if bash "$here/pack-release.sh" "app" "$bad" "$work/out" >/dev/null 2>&1; then
    echo "FAIL (pack-release accepted version '$bad')"; exit 1
  fi
done
echo "plan-release tests passed"
