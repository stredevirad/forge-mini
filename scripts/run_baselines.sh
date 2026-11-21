#!/usr/bin/env bash
# M8: real `untuned` + `fewshot` baselines on the laptop CPU, eval protocol v1.1 (1 greedy + 5 @ T=0.8 per function).
# Resumable: rerun the same command; generated and gated samples are skipped. Long: run it detached, e.g.
#   systemd-run --user --unit=forge-m8-baselines --working-directory=$HOME/forge-mini \
#     -p StandardOutput=append:$HOME/forge-mini/runs/logs/m8_baselines.log \
#     -p StandardError=append:$HOME/forge-mini/runs/logs/m8_baselines.log -- bash scripts/run_baselines.sh
# Steps: preflight (G3 decided, prompt frozen at tag harness_v1, student GGUF SHA-256, 15 frozen held-out functions)
#   -> llama-server with the student GGUF -> generate every held-out function per condition -> stop the server
#   -> gate EVERY harness (4 workers: no model server running, Rule 16) -> completeness check
#   -> metrics.json, results.md (table), review.md (hand-review sheet), summary.md.
# Env overrides: CONFIG (student config), OUT (output dir), JOBS (gate workers), CONDITIONS.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
PY="$ROOT/.venv/bin/python"
CONFIG="${CONFIG:-config/student.local.yaml}"
OUT="${OUT:-data/m8}"
JOBS="${JOBS:-4}"
CONDITIONS="${CONDITIONS:-untuned fewshot}"
TAG=harness_v1
LABEL="laptop CPU, prompt v1 (harness_v1 + fewshot_v1), Qwen2.5-Coder-1.5B-Instruct Q4_K_M via llama.cpp"
mkdir -p "$OUT" runs/logs
ts() { date '+%F %T'; }

echo "== [$(ts)] preflight"
git rev-parse -q --verify "refs/tags/$TAG" >/dev/null || { echo "preflight: git tag $TAG missing (freeze the prompt first)" >&2; exit 2; }
if ! git diff --quiet "$TAG" -- prompts/ forge/prompts.py forge/fewshot.py config/models.yaml; then
  echo "preflight: prompt/few-shot/sampling files differ from tag $TAG — a prompt change needs a new prompt_version" >&2; exit 2
fi
"$PY" -m forge.fewshot check
MODEL="$("$PY" - "$CONFIG" <<'PY'
import hashlib, json, sys, yaml
cfg = yaml.safe_load(open(sys.argv[1]))
m = yaml.safe_load(open("config/models.yaml"))
assert m["student"]["status"] == "DECIDED", "G3 not decided"
assert cfg["student"] == m["student"]["model"], f"config student {cfg['student']} != G3 {m['student']['model']}"
h = hashlib.sha256()
with open(cfg["model_file"], "rb") as f:
    for chunk in iter(lambda: f.read(1 << 20), b""):
        h.update(chunk)
assert h.hexdigest() == cfg["model_sha256"], f"model SHA-256 mismatch: {h.hexdigest()}"
fns = [json.loads(l) for l in open("data/functions.jsonl")]
held = sorted(r["name"] for r in fns if r["split"] == "heldout")
frozen = json.load(open("config/heldout_sample.json"))
want = sorted(frozen["cmp"] + frozen["libcsv"]) if "cmp" in frozen else None
assert len(held) == 15 and (want is None or held == want), "held-out set is not the frozen 15"
print(cfg["model_file"])
PY
)"
echo "preflight ok: model $MODEL, tag $TAG ($(git rev-parse --short "$TAG^{commit}")), conditions: $CONDITIONS"

need_gen=0
for c in $CONDITIONS; do
  n=$( [[ -f "$OUT/gen_$c.jsonl" ]] && wc -l < "$OUT/gen_$c.jsonl" || echo 0 )
  [[ "$n" -ge 90 ]] || need_gen=1
done
if [[ $need_gen == 1 ]]; then
  echo "== [$(ts)] start llama-server"
  bash scripts/serve_local.sh start "$MODEL"
  trap 'bash scripts/serve_local.sh stop >/dev/null 2>&1 || true' EXIT
  for c in $CONDITIONS; do
    for attempt in 1 2 3; do
      echo "== [$(ts)] generate $c (attempt $attempt)"
      t0=$(date +%s)
      rc=0; "$PY" -m forge.client --config "$CONFIG" --condition "$c" --split heldout --out "$OUT/gen_$c.jsonl" \
        > "$OUT/client_stats_$c.json" || rc=$?
      echo "{\"condition\": \"$c\", \"attempt\": $attempt, \"wall_s\": $(( $(date +%s) - t0 )), \"rc\": $rc}" >> "$OUT/gen_wall.jsonl"
      cat "$OUT/client_stats_$c.json"
      [[ $rc == 0 ]] && break
    done
    [[ $rc == 0 ]] || { echo "generation for $c still failing after 3 attempts" >&2; exit 3; }
  done
fi
echo "== [$(ts)] stop llama-server (gating runs with no model server)"
bash scripts/serve_local.sh stop || true
trap - EXIT

for c in $CONDITIONS; do
  for attempt in 1 2 3; do
    echo "== [$(ts)] gate $c (attempt $attempt, $JOBS workers)"
    rc=0; "$PY" -m forge.gate batch --in "$OUT/gen_$c.jsonl" --out "$OUT/gate_$c.jsonl" --jobs "$JOBS" || rc=$?
    [[ $rc == 0 ]] && break
  done
  [[ $rc == 0 ]] || { echo "gating $c still has infra errors after 3 attempts" >&2; exit 2; }
done

echo "== [$(ts)] completeness + schema"
"$PY" - "$OUT" $CONDITIONS <<'PY'
import json, sys, jsonschema
out, conds = sys.argv[1], sys.argv[2:]
gs, qs = json.load(open("schemas/gen.schema.json")), json.load(open("schemas/gate.schema.json"))
for c in conds:
    gen = [json.loads(l) for l in open(f"{out}/gen_{c}.jsonl")]
    gate = {json.loads(l)["sample_id"]: json.loads(l) for l in open(f"{out}/gate_{c}.jsonl")}
    for r in gen: jsonschema.validate(r, gs)
    for r in gate.values(): jsonschema.validate(r, qs)
    ids = {r["sample_id"] for r in gen}
    fns = {r["fn_id"] for r in gen}
    assert len(gen) == len(ids) == 90 and len(fns) == 15, f"{c}: {len(gen)} rows, {len(ids)} ids, {len(fns)} fns"
    missing = ids - set(gate)
    assert not missing, f"{c}: {len(missing)} harnesses not gated"
    assert all(r["condition"] == c for r in gen)
    print(f"{c}: 90 harnesses / 15 functions, all gated, schema-valid")
PY

echo "== [$(ts)] metrics, table, review sheet"
GENS=(); GATES=()
for c in $CONDITIONS; do GENS+=(--gen "$OUT/gen_$c.jsonl"); GATES+=(--gate "$OUT/gate_$c.jsonl"); done
"$PY" -m forge.evaluate metrics "${GENS[@]}" "${GATES[@]}" --json "$OUT/metrics.json" >/dev/null
"$PY" -m forge.report table --metrics "$OUT/metrics.json" --label "$LABEL" > "$OUT/results.md"
"$PY" -m forge.report review "${GENS[@]}" "${GATES[@]}" --out "$OUT/review.md" --per-condition 10 --seed 1
: > "$OUT/summary.md"
for c in $CONDITIONS; do
  "$PY" scripts/gen_summary.py "$OUT/gen_$c.jsonl" "$OUT/gate_$c.jsonl" "$c (per library)" >> "$OUT/summary.md"
  echo >> "$OUT/summary.md"
done
cat "$OUT/results.md" "$OUT/summary.md"
echo "== [$(ts)] done"
