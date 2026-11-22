#!/usr/bin/env bash
# Commit the new SEALED line(s) in docs/DECISIONS.md on their own branch, open a PR and squash-merge it
# (Kirito 2026-11-22: nothing left to commit by hand). Called by scripts/405b_day.sh right after `forge.sealed seal`.
# Safety: refuses (exit 2, nothing changed) unless the checkout is on main, docs/DECISIONS.md is the ONLY change, and
# every added line is a SEALED record (or its section header / a blank line). Never force-pushes, never deletes.
#   scripts/commit_sealed.sh            (REPO=<path> to run on another checkout, used by the tests)
set -euo pipefail
cd "${REPO:-$(cd "$(dirname "$0")/.." && pwd)}"
F=docs/DECISIONS.md
[[ "$(git rev-parse --abbrev-ref HEAD)" == main ]] || { echo "commit_sealed: not on main; commit $F by hand" >&2; exit 2; }
st="$(git status --porcelain)"
[[ -n "$st" ]] || { echo "commit_sealed: nothing to commit"; exit 0; }
[[ "$st" == " M $F" ]] || { echo "commit_sealed: other changes present, refusing:"$'\n'"$st" >&2; exit 2; }
added="$(git diff -U0 -- "$F" | grep '^+' | grep -v '^+++' | sed 's/^+//')"
bad="$(printf '%s\n' "$added" | grep -v -e '^- SEALED `' -e '^### Sealed held-out outputs' -e '^$' || true)"
[[ -z "$bad" ]] || { echo "commit_sealed: $F has non-SEALED additions, refusing:"$'\n'"$bad" >&2; exit 2; }
[[ -z "$(git diff -U0 -- "$F" | grep '^-' | grep -v '^---' || true)" ]] || { echo "commit_sealed: $F has removed lines, refusing" >&2; exit 2; }
BR="m405b-sealed-$(date +%Y%m%d-%H%M%S)"
SHAS="$(printf '%s\n' "$added" | sed -n 's/^- SEALED `\([^`]*\)` sha256 \([0-9a-f]\{12\}\).*/\1 \2…/p' | paste -sd ';' -)"
git checkout -q -b "$BR"
git add "$F"
git commit -q -m "405B day: record SEALED held-out output hash ($SHAS)"
git push -q -u origin "$BR"
URL="$(gh pr create --base main --head "$BR" --title "405B day: SEALED teacher_ref hash" \
      --body "Automatic (scripts/commit_sealed.sh): records the SHA-256 of the sealed held-out teacher_ref output in docs/DECISIONS.md. The file itself stays unopened until the final eval, which verifies this hash before gating (D-2026-11-22-6).")"
gh pr merge "$URL" --squash
git checkout -q main
git pull -q --ff-only
echo "commit_sealed: SEALED line merged via $URL (branch $BR kept)"
