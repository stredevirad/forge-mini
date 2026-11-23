#!/usr/bin/env bash
# M8: real `untuned` + `fewshot` baselines on the laptop CPU, eval protocol v1.1 (1 greedy + 5 @ T=0.8 per function).
# Prompt version = forge.prompts.PROMPT_VERSION (frozen at the git tag of the same name). SPLIT=heldout (default) or dev.
# Resumable: rerun the same command; generated and gated samples are skipped. Long: run it detached, e.g.
#   systemd-run --user --unit=forge-m8-baselines --working-directory=$HOME/forge-mini \
#     -p StandardOutput=append:$HOME/forge-mini/runs/logs/m8_baselines.log \
#     -p StandardError=append:$HOME/forge-mini/runs/logs/m8_baselines.log -- bash scripts/run_baselines.sh
# Steps: preflight (G3 decided, prompt + inventory + gate code frozen at the prompt-version tag, student GGUF SHA-256,
#   held-out = the 15 frozen functions; data/functions.jsonl regenerated and its SHA-256 recorded)
#   -> llama-server with the student GGUF -> generate every held-out function per condition -> stop the server
#   -> gate EVERY harness (4 workers: no model server running, Rule 16) -> completeness check
#   -> metrics.json, results.md (table), review.md (hand-review sheet), summary.md.
# Env overrides: CONFIG (student config), SPLIT, OUT (output dir), JOBS (gate workers), CONDITIONS, FORGE_CTX (server ctx).
# The final eval calls this script for untuned + fewshot (config/student.local.yaml) and for tuned
# (config/student.tuned.yaml); see scripts/final_eval.sh. A config whose model_file/model_sha256 is OPEN is refused;
# a `rehearsal_only: true` config (e.g. config/student.tuned.rehearsal.yaml) is refused on held-out.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
PY="$ROOT/.venv/bin/python"
CONFIG="${CONFIG:-config/student.local.yaml}"
TAG="$("$PY" -c 'from forge.prompts import PROMPT_VERSION; print(PROMPT_VERSION)')"
SPLIT="${SPLIT:-heldout}"
if [[ "$SPLIT" == heldout && "${FORGE_FINAL_EVAL:-0}" != 1 ]]; then   # Kirito 2026-11-22: prompt frozen; held-out only once
  echo "run_baselines: held-out runs are reserved for the final eval (DECISIONS D-2026-11-22-5)." >&2
  echo "  Development checks: SPLIT=dev. Final eval (all four conditions, once): FORGE_FINAL_EVAL=1." >&2
  exit 2
fi
if [[ "$SPLIT" == heldout ]]; then DEF_OUT="data/m8_$TAG"; else DEF_OUT="data/${SPLIT}_$TAG"; fi
[[ "$TAG" == harness_v1 ]] && DEF_OUT=data/m8      # where the v1 run lives
OUT="${OUT:-$DEF_OUT}"
JOBS="${JOBS:-4}"
CONDITIONS="${CONDITIONS:-untuned fewshot}"
export FORGE_CTX="${FORGE_CTX:-16384}"   # 8192 per slot: harness_v2 few-shot prompts reach ~4.0k tokens + 1200 out
MODEL_ID="$("$PY" -c 'import sys, yaml; print(yaml.safe_load(open(sys.argv[1]))["model_id"])' "$CONFIG")"
LABEL="laptop CPU, split $SPLIT, prompt $TAG (+ few-shot set of the same version), gate v$("$PY" -c 'from forge.gate import GATE_VERSION; print(GATE_VERSION)'), $MODEL_ID via llama.cpp"
mkdir -p "$OUT" runs/logs
ts() { date '+%F %T'; }

echo "== [$(ts)] preflight"
git rev-parse -q --verify "refs/tags/$TAG" >/dev/null || { echo "preflight: git tag $TAG missing (freeze the prompt first)" >&2; exit 2; }
# The prompt + inventory must equal the prompt-version tag. The gate is versioned separately (gate_version in every
# gate.jsonl row; its behaviour is pinned by the fixture tests), so a later gate soundness fix (v3) doesn't trip this.
FROZEN=(prompts/ forge/prompts.py forge/fewshot.py forge/headers.py forge/inventory.py config/models.yaml config/inventory.yaml)
for f in "${FROZEN[@]}"; do [[ -e "$f" ]] || continue; git diff --quiet "$TAG" -- "$f" || {
  echo "preflight: $f differs from tag $TAG — a prompt/inventory change needs a new prompt_version" >&2; exit 2; }; done
"$PY" -m forge.inventory > "$OUT.inventory.log" 2>&1 || { cat "$OUT.inventory.log" >&2; exit 2; }
mkdir -p "$OUT"; mv "$OUT.inventory.log" "$OUT/inventory.log"
sha256sum data/functions.jsonl config/min_gain.json > "$OUT/inputs.sha256"
"$PY" -m forge.fewshot check
MODEL="$("$PY" - "$CONFIG" "$SPLIT" <<'PY'
import hashlib, json, sys, yaml
cfg = yaml.safe_load(open(sys.argv[1]))
m = yaml.safe_load(open("config/models.yaml"))
assert m["student"]["status"] == "DECIDED", "G3 not decided"
open_keys = [k for k in ("model_file", "model_sha256") if str(cfg.get(k, "OPEN")).strip().upper() == "OPEN"]
if open_keys:
    sys.exit(f"preflight: {sys.argv[1]}: {', '.join(open_keys)} still OPEN")
if cfg.get("rehearsal_only"):     # final-eval rehearsal stand-in (e.g. the 0.5B smoke adapter as `tuned`)
    if sys.argv[2] == "heldout":
        sys.exit(f"preflight: {sys.argv[1]} is rehearsal_only; refused on held-out")
else:
    assert cfg["student"] == m["student"]["model"], f"config student {cfg['student']} != G3 {m['student']['model']}"
h = hashlib.sha256()
with open(cfg["model_file"], "rb") as f:
    for chunk in iter(lambda: f.read(1 << 20), b""):
        h.update(chunk)
assert h.hexdigest() == cfg["model_sha256"], f"model SHA-256 mismatch: {h.hexdigest()}"
fns = [json.loads(l) for l in open("data/functions.jsonl")]
held = sorted(r["name"] for r in fns if r["split"] == "heldout")
frozen = json.load(open("config/heldout_sample.json"))
want = sorted(n for v in frozen.values() for n in v)
assert held == want, "held-out set is not the frozen 15"
print(cfg["model_file"])
PY
)"
PER_FN="$("$PY" -c 'import yaml; e=yaml.safe_load(open("config/models.yaml"))["sampling"]["eval"]; print(e["greedy"]["samples_per_fn"]+e["sampled"]["samples_per_fn"])')"
N_FNS="$("$PY" -c "import json; print(sum(json.loads(l)['split']=='$SPLIT' for l in open('data/functions.jsonl')))")"
EXPECT=$(( N_FNS * PER_FN ))
echo "preflight ok: model $MODEL, tag $TAG ($(git rev-parse --short "$TAG^{commit}")), split $SPLIT ($N_FNS fns x $PER_FN = $EXPECT per condition), conditions: $CONDITIONS, ctx $FORGE_CTX"

need_gen=0
for c in $CONDITIONS; do
  n=$( [[ -f "$OUT/gen_$c.jsonl" ]] && wc -l < "$OUT/gen_$c.jsonl" || echo 0 )
  [[ "$n" -ge "$EXPECT" ]] || need_gen=1
done
if [[ $need_gen == 1 ]]; then
  echo "== [$(ts)] start llama-server"
  bash scripts/serve_local.sh start "$MODEL"
  trap 'bash scripts/serve_local.sh stop >/dev/null 2>&1 || true' EXIT
  for c in $CONDITIONS; do
    for attempt in 1 2 3; do
      echo "== [$(ts)] generate $c (attempt $attempt)"
      t0=$(date +%s)
      rc=0; "$PY" -m forge.client --config "$CONFIG" --condition "$c" --split "$SPLIT" --out "$OUT/gen_$c.jsonl" \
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
"$PY" - "$OUT" "$EXPECT" "$SPLIT" $CONDITIONS <<'PY'
import json, sys, jsonschema
out, expect, split, conds = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4:]
n_fns = sum(json.loads(l)["split"] == split for l in open("data/functions.jsonl"))
gs, qs = json.load(open("schemas/gen.schema.json")), json.load(open("schemas/gate.schema.json"))
for c in conds:
    gen = [json.loads(l) for l in open(f"{out}/gen_{c}.jsonl")]
    gate = {json.loads(l)["sample_id"]: json.loads(l) for l in open(f"{out}/gate_{c}.jsonl")}
    for r in gen: jsonschema.validate(r, gs)
    for r in gate.values(): jsonschema.validate(r, qs)
    ids = {r["sample_id"] for r in gen}
    fns = {r["fn_id"] for r in gen}
    assert len(gen) == len(ids) == expect and len(fns) == n_fns, f"{c}: {len(gen)} rows, {len(ids)} ids, {len(fns)} fns"
    missing = ids - set(gate)
    assert not missing, f"{c}: {len(missing)} harnesses not gated"
    assert all(r["condition"] == c for r in gen)
    from forge.gate import GATE_VERSION
    gv = {gate[i]["gate_version"] for i in ids}
    assert gv == {GATE_VERSION}, f"{c}: gate versions {sorted(gv)} != current {GATE_VERSION} (re-gate into a fresh file)"
    print(f"{c}: {expect} harnesses / {n_fns} functions, all gated with gate v{GATE_VERSION}, schema-valid")
from forge.gate import GATE_VERSION
from forge.prompts import PROMPT_VERSION
json.dump({"gate_version": GATE_VERSION, "prompt_version": PROMPT_VERSION, "split": split, "conditions": conds},
          open(f"{out}/run_info.json", "w"), indent=2)
PY

echo "== [$(ts)] metrics, table, review sheet"
GENS=(); GATES=()
for c in $CONDITIONS; do GENS+=(--gen "$OUT/gen_$c.jsonl"); GATES+=(--gate "$OUT/gate_$c.jsonl"); done
ALL=""; [[ "$SPLIT" == heldout ]] || ALL=--all-splits
"$PY" -m forge.evaluate metrics "${GENS[@]}" "${GATES[@]}" $ALL --json "$OUT/metrics.json" >/dev/null
"$PY" -m forge.report table --metrics "$OUT/metrics.json" --label "$LABEL" > "$OUT/results.md"
# failure stages per condition, incl. the "defines target/library symbol" category (DECISIONS D-2026-11-22-7)
RUNSPEC="$TAG|$(IFS=,; echo "${GENS[*]}" | sed 's/--gen,//g')|$(IFS=,; echo "${GATES[*]}" | sed 's/--gate,//g')"
"$PY" scripts/compare_runs.py --split "$SPLIT" --run "$RUNSPEC" > "$OUT/stages.md"
cat "$OUT/stages.md" >> "$OUT/results.md"
"$PY" -m forge.report review "${GENS[@]}" "${GATES[@]}" --out "$OUT/review.md" --per-condition 10 --seed 1
: > "$OUT/summary.md"
for c in $CONDITIONS; do
  "$PY" scripts/gen_summary.py "$OUT/gen_$c.jsonl" "$OUT/gate_$c.jsonl" "$c (per library)" >> "$OUT/summary.md"
  echo >> "$OUT/summary.md"
done
cat "$OUT/results.md" "$OUT/summary.md"
echo "== [$(ts)] done"
