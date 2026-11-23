#!/usr/bin/env bash
# Final eval only (DECISIONS D-2026-11-22-5/-6): verify the sealed 405B-day teacher_ref file against the SHA-256
# recorded in docs/DECISIONS.md, then gate it (resumable). Refuses without FORGE_FINAL_EVAL=1 or on any hash mismatch.
# Normally called by scripts/final_eval.sh (step 3). Env: SEALED, OUT, JOBS.
#   --dev  rehearsal (scripts/final_eval.sh --dev): FORGE_FINAL_EVAL not needed; the seal is checked against
#          SEAL_LEDGER (a rehearsal ledger, required) instead of docs/DECISIONS.md, and every row must be a DEV
#          function, so a non-canonical ledger can never be used for held-out data.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; cd "$ROOT"
PY="$ROOT/.venv/bin/python"
DEV=0; [[ "${1:-}" == --dev ]] && DEV=1
SEALED="${SEALED:-data/405b/sealed/gen_teacher_ref.jsonl}"
OUT="${OUT:-data/final_eval}"
if [[ $DEV == 1 ]]; then
  [[ -n "${SEAL_LEDGER:-}" ]] || { echo "final_eval_teacher_ref --dev: SEAL_LEDGER (rehearsal ledger) not set" >&2; exit 2; }
  "$PY" - "$SEALED" <<'PY'
import json, sys
split = {r["fn_id"]: r["split"] for r in map(json.loads, open("data/functions.jsonl"))}
bad = [r["fn_id"] for r in map(json.loads, filter(str.strip, open(sys.argv[1]))) if split.get(r["fn_id"]) != "dev"]
if bad:
    sys.exit(f"final_eval_teacher_ref --dev: REFUSED: {sys.argv[1]} has {len(bad)} non-dev rows (e.g. {bad[0]})")
PY
  "$PY" -m forge.sealed verify "$SEALED" --decisions "$SEAL_LEDGER"
else
  [[ "${FORGE_FINAL_EVAL:-0}" == 1 ]] || { echo "final_eval_teacher_ref: final eval only (set FORGE_FINAL_EVAL=1)" >&2; exit 2; }
  "$PY" -m forge.sealed verify "$SEALED"
fi
mkdir -p "$OUT"
"$PY" -m forge.gate batch --in "$SEALED" --out "$OUT/gate_teacher_ref.jsonl" --jobs "${JOBS:-4}"
"$PY" - "$OUT/gate_teacher_ref.jsonl" <<'PY'
import json, sys
from forge.gate import GATE_VERSION
v = {json.loads(l)["gate_version"] for l in open(sys.argv[1])}
if v != {GATE_VERSION}:
    sys.exit(f"REFUSED: teacher_ref gate versions {sorted(v)} != current {GATE_VERSION}; re-gate into a fresh file")
print(f"teacher_ref gated with gate v{GATE_VERSION} -> {sys.argv[1]}")
PY
