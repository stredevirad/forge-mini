#!/usr/bin/env bash
# M5 plumbing test: stand-in teacher on every dev function (teacher sampling) -> gate -> yields. Yields mean NOTHING.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
PY="$ROOT/.venv/bin/python"
OUT="${OUT:-runs/gen_smoke_$("$PY" -c 'from forge.prompts import PROMPT_VERSION; print(PROMPT_VERSION)')}"; export OUT; mkdir -p "$OUT"
curl -sf http://127.0.0.1:8080/health >/dev/null || { echo "gen-smoke: start the server first: scripts/serve_local.sh start" >&2; exit 2; }
"$PY" -m forge.client --config config/teacher.local.yaml --condition teacher --split dev --out "$OUT/gen.jsonl" | tee "$OUT/client_stats.json"
"$PY" -m forge.gate batch --in "$OUT/gen.jsonl" --out "$OUT/gate.jsonl" --jobs 3
"$PY" scripts/gen_summary.py "$OUT/gen.jsonl" "$OUT/gate.jsonl" "gen-smoke (stand-in teacher; plumbing only — yields mean nothing)" | tee "$OUT/summary.md"
"$PY" - <<'PY'
import json, jsonschema
g = json.load(open("schemas/gen.schema.json")); q = json.load(open("schemas/gate.schema.json"))
import os
out = os.environ["OUT"]
for l in open(f"{out}/gen.jsonl"): jsonschema.validate(json.loads(l), g)
for l in open(f"{out}/gate.jsonl"): jsonschema.validate(json.loads(l), q)
print("gen-smoke outputs schema-valid")
PY
