#!/usr/bin/env bash
# Create .venv (Debian python3 3.11) with pinned CPU-only deps. No root needed.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
[[ -x .venv/bin/python ]] || python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip==24.3.1
.venv/bin/pip install -q -r requirements.txt
[[ ! -f "${1:-}" ]] || .venv/bin/pip install -q -r "$1"
.venv/bin/python -c "import clang.cindex, jsonschema, yaml, pytest; print('python env ok')"
