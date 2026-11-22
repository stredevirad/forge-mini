#!/usr/bin/env bash
# Stand-in (plumbing-only) dataset inputs with the current frozen prompt. Same recipe as M5/M6:
# stand-in teacher (Qwen2.5-Coder-1.5B-Instruct GGUF, config/teacher.local.yaml), train x1 sample + dev x teacher
# default (4) samples at T=0.8, then gate. Output: runs/standin_train_<v>, runs/gen_smoke_<v> (make dataset reads them).
# Long (~25 min): run detached, e.g. systemd-run --user --unit=forge-standin ... -- bash scripts/standin_data.sh
set -euo pipefail
cd "$(dirname "$0")/.."
PY=.venv/bin/python
V=$($PY -c 'from forge.prompts import PROMPT_VERSION; print(PROMPT_VERSION)')
TR=runs/standin_train_$V; GS=runs/gen_smoke_$V
mkdir -p "$TR" "$GS"
echo "== [$(date '+%F %T')] stand-in server"
bash scripts/serve_local.sh start
trap 'bash scripts/serve_local.sh stop >/dev/null 2>&1 || true' EXIT
for a in 1 2 3; do $PY -m forge.client --config config/teacher.local.yaml --condition teacher --split train --samples 1 --out "$TR/gen.jsonl" > "$TR/client_stats.json" && break; done
for a in 1 2 3; do $PY -m forge.client --config config/teacher.local.yaml --condition teacher --split dev --out "$GS/gen.jsonl" > "$GS/client_stats.json" && break; done
bash scripts/serve_local.sh stop; trap - EXIT
echo "== [$(date '+%F %T')] gate"
$PY -m forge.gate batch --in "$TR/gen.jsonl" --out "$TR/gate.jsonl" --jobs 4
$PY -m forge.gate batch --in "$GS/gen.jsonl" --out "$GS/gate.jsonl" --jobs 4
$PY scripts/gen_summary.py "$TR/gen.jsonl" "$TR/gate.jsonl" "stand-in train ($V; plumbing only)" | tee "$TR/summary.md"
$PY scripts/gen_summary.py "$GS/gen.jsonl" "$GS/gate.jsonl" "stand-in dev x4 ($V; plumbing only)" | tee "$GS/summary.md"
echo "== [$(date '+%F %T')] done"
