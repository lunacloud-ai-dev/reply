#!/usr/bin/env bash
# Claude Code Stop hook: run the project checks; exit 2 blocks the stop and shows the output.
# When this hook already continued Claude once, let it stop, so a lasting failure cannot loop.
set -euo pipefail
if python3 -I -c 'import json, sys; raw = sys.stdin.read().strip(); d = json.loads(raw) if raw else {}; sys.exit(0 if isinstance(d, dict) and d.get("stop_hook_active") is True else 1)' 2>/dev/null; then
  exit 0
fi
if [ -z "${CLAUDE_PROJECT_DIR:-}" ] || ! cd -- "$CLAUDE_PROJECT_DIR"; then
  echo "stop_checks: CLAUDE_PROJECT_DIR is not accessible" >&2
  exit 2
fi
if ! out=$(bash scripts/check.sh 2>&1); then
  printf '%s\n' "$out" | tail -60 >&2
  exit 2
fi
