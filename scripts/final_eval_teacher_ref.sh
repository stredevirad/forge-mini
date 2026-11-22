#!/usr/bin/env bash
# Final eval only (DECISIONS D-2026-11-22-5/-6): verify the sealed 405B-day teacher_ref file against the SHA-256
# recorded in docs/DECISIONS.md, then gate it (resumable). Refuses without FORGE_FINAL_EVAL=1 or on any hash mismatch.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; cd "$ROOT"
PY="$ROOT/.venv/bin/python"
SEALED="${SEALED:-data/405b/sealed/gen_teacher_ref.jsonl}"
OUT="${OUT:-data/final_eval}"
[[ "${FORGE_FINAL_EVAL:-0}" == 1 ]] || { echo "final_eval_teacher_ref: final eval only (set FORGE_FINAL_EVAL=1)" >&2; exit 2; }
"$PY" -m forge.sealed verify "$SEALED"
mkdir -p "$OUT"
"$PY" -m forge.gate batch --in "$SEALED" --out "$OUT/gate_teacher_ref.jsonl" --jobs "${JOBS:-4}"
echo "teacher_ref gated -> $OUT/gate_teacher_ref.jsonl (gate v$("$PY" -c 'from forge.gate import GATE_VERSION; print(GATE_VERSION)'))"
