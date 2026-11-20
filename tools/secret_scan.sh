#!/usr/bin/env bash
# Secret scanner. Matches FULL token shapes only (bare prefixes in docs are fine).
# Usage:
#   tools/secret_scan.sh <file>...     scan files
#   tools/secret_scan.sh --staged      scan staged content (pre-commit hook mode)
# Exit 0 = clean, 1 = secret found, 2 = usage error.
set -uo pipefail
PATTERNS=(
  'github_pat_[A-Za-z0-9_]{50,}'
  'gh[pousr]_[A-Za-z0-9]{36,}'
  '-----BEGIN [A-Z ]*PRIVATE KEY-----'
  '[0-9]{8,10}:[A-Za-z0-9_-]{35}'
)
ARGS=()
for p in "${PATTERNS[@]}"; do ARGS+=(-e "$p"); done

found=0
scan_stream() {  # $1 = label; stdin = content
  if grep -E -q "${ARGS[@]}"; then
    echo "secret_scan: possible secret in $1 (content not shown)" >&2
    found=1
  fi
}

if [[ $# -eq 0 ]]; then echo "usage: $0 --staged | <file>..." >&2; exit 2; fi
if [[ "$1" == "--staged" ]]; then
  while IFS= read -r -d '' f; do
    scan_stream "$f" < <(git show ":$f" 2>/dev/null)
  done < <(git diff --cached --name-only --diff-filter=ACMR -z)
else
  for f in "$@"; do
    [[ -f "$f" ]] || { echo "secret_scan: no such file: $f" >&2; exit 2; }
    scan_stream "$f" < "$f"
  done
fi
if [[ $found -ne 0 ]]; then echo "secret_scan: commit blocked. Remove the secret (do not use --no-verify)." >&2; exit 1; fi
exit 0
