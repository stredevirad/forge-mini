#!/usr/bin/env bash
# Fetch the G2 libraries at the commits pinned in config/libs.yaml into third_party/src/<lib>.
# Only training + heldout lists are fetched. Idempotent; verifies the checked-out commit.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
mkdir -p "$ROOT/third_party/src"
python3 - "$ROOT/config/libs.yaml" <<'PY' |
import re, sys
sec = None
for line in open(sys.argv[1]):
    m = re.match(r'^(\w+):', line)
    if m: sec = m.group(1); continue
    m = re.search(r'name:\s*(\S+),\s*repo:\s*(\S+),\s*commit:\s*(\w+)', line)
    if m and sec in ("training", "heldout"): print(*m.groups())
PY
while read -r name repo commit; do
  [[ "$commit" =~ ^[0-9a-f]{40}$ ]] || { echo "fetch_libs: $name commit not pinned" >&2; exit 1; }
  d="$ROOT/third_party/src/$name"
  if [[ -d "$d/.git" ]] && [[ "$(git -C "$d" rev-parse HEAD)" == "$commit" ]]; then echo "fetch_libs: $name @ ${commit:0:12} (cached)"; continue; fi
  rm -rf "$d"; mkdir -p "$d"
  git -C "$d" init -q
  git -C "$d" fetch -q --depth 1 "$repo" "$commit"
  git -C "$d" -c advice.detachedHead=false checkout -q FETCH_HEAD
  [[ "$(git -C "$d" rev-parse HEAD)" == "$commit" ]] || { echo "fetch_libs: $name commit mismatch" >&2; exit 1; }
  echo "fetch_libs: $name @ ${commit:0:12}"
done
