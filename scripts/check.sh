#!/usr/bin/env bash
# Project checks: lint, format, types and tests. CI and the Claude Code Stop hook both run this.
# Setup, once, in a virtual environment: python -m pip install -e ".[dev]"
set -euo pipefail
cd "$(dirname "$0")/.."
py=$(command -v python || command -v python3)
# -EP: a file in this folder or in PYTHONPATH must not replace a module.
"$py" -EP -m ruff check .
"$py" -EP -m ruff format --check .
"$py" -EP -m mypy
"$py" -EP -m unittest discover -s tests
