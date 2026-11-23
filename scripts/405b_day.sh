#!/usr/bin/env bash
# 405B day: preflight -> resumable teacher run (train+dev) + teacher_ref run (held-out, evaluation) -> gate -> summary.
# Prompt: the FROZEN eval/teacher prompt (forge.prompts.PROMPT_VERSION; preflight refuses if the prompt/inventory code
# differs from the git tag of that name). Held-out (Kirito 2026-11-22): teacher_ref is GENERATED here (the 405B is only
# available today) but SEALED in data/405b/sealed/: not gated, summarised or viewed until the final eval, where all
# four conditions are gated once together.
#   scripts/405b_day.sh [--config config/teacher.405b.yaml] [--jobs N] [--dry-run]
# --dry-run: uses config/teacher.local.yaml unless --config is given; 3 dev functions x 1 sample for `teacher` and
#            2 dev functions for the `teacher_ref` code path (NO held-out records are sent in a dry run);
#            outputs go to runs/405b_dryrun/ instead of data/405b/.
# Resumable: rerunning skips sample_ids already in the output files (client and gate).
# After gating: scripts/dataset_fallback.sh builds the dataset (data/dataset; dry run: $OUT/dataset) and checks
# config/dataset.yaml (Kirito 2026-11-23, D-2026-11-23-5). Under either threshold with access time left: ONE extra
# pass (4 more samples at T=0.8 for train functions with 0 passing harnesses) -> gate -> rebuild; still under -> the
# script stops and reports (exit 4) after the summary and backup. Never lowers thresholds or loosens the gate.
# At the end: scripts/backup_405b.sh writes a tar.gz of $OUT + its SHA-256 to ~/forge-mini-backups/ (dry run:
# runs/405b_dryrun_backups/; FORGE_BACKUP_DIR overrides) and prints a reminder to copy it off the laptop.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
PY="$ROOT/.venv/bin/python"
CONFIG=""; JOBS=""; DRY=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --config) CONFIG="$2"; shift 2 ;;
    --jobs) JOBS="$2"; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    *) echo "unknown arg $1" >&2; exit 2 ;;
  esac
done
if [[ -z "$CONFIG" ]]; then CONFIG=$([[ $DRY == 1 ]] && echo config/teacher.local.yaml || echo config/teacher.405b.yaml); fi
OUT=$([[ $DRY == 1 ]] && echo runs/405b_dryrun || echo data/405b)
mkdir -p "$OUT" runs/logs
LOG="$OUT/405b_day.log"
exec > >(tee -a "$LOG") 2>&1
echo "== 405b_day $(date -Iseconds) config=$CONFIG dry_run=$DRY out=$OUT"

base=$("$PY" -c "import yaml,sys; c=yaml.safe_load(open('$CONFIG')); print(c['base_url'])")
model=$("$PY" -c "import yaml,sys; c=yaml.safe_load(open('$CONFIG')); print(c['model_id'])")
[[ "$base" != OPEN && "$model" != OPEN ]] || { echo "PREFLIGHT FAIL: $CONFIG still OPEN (base_url/model_id). Fill it from the operator's answers (A1)."; exit 2; }
# Every field the client reads as a number must be filled too (an OPEN value would crash the client mid-run).
open_nums=$("$PY" -c "import yaml; c=yaml.safe_load(open('$CONFIG')); print(' '.join(k for k in ('concurrency','rpm','timeout_s','max_retries','backoff_base_s') if str(c.get(k, 0)).strip().upper()=='OPEN'))")
[[ -z "$open_nums" ]] || { echo "PREFLIGHT FAIL: $CONFIG still OPEN: $open_nums (set from the operator's limits, A1; rpm 0 = no limit)"; exit 2; }
# Gate workers (Rule 16): a local model server on this machine -> at most 3.
if [[ -z "$JOBS" ]]; then
  if systemctl --user is-active --quiet forge-llama-server; then JOBS=3; else JOBS=4; fi
fi

echo "== preflight"
TAG="$("$PY" -c 'from forge.prompts import PROMPT_VERSION; print(PROMPT_VERSION)')"
git rev-parse -q --verify "refs/tags/$TAG" >/dev/null || { echo "PREFLIGHT FAIL: git tag $TAG (frozen prompt) missing"; exit 2; }
for f in prompts/ forge/prompts.py forge/headers.py forge/inventory.py forge/client.py config/inventory.yaml config/models.yaml; do
  git diff --quiet "$TAG" -- "$f" || { echo "PREFLIGHT FAIL: $f differs from the frozen prompt tag $TAG"; exit 2; }
done
echo "prompt: $TAG (frozen at $(git rev-parse --short "$TAG^{commit}"))"
code=$(curl -s -o /dev/null -w '%{http_code}' -m 20 ${FORGE_405B_KEY:+-H "Authorization: Bearer $FORGE_405B_KEY"} "$base/models" || true)
[[ "$code" == 200 ]] || { echo "PREFLIGHT FAIL: $base/models -> HTTP $code"; exit 2; }
echo "endpoint healthy ($base/models -> 200)"
free_gb=$(df -BG --output=avail "$ROOT" | tail -1 | tr -dc 0-9)
[[ "$free_gb" -ge 5 ]] || { echo "PREFLIGHT FAIL: only ${free_gb} GB free"; exit 2; }
echo "disk: ${free_gb} GB free"
rm -f "$OUT/preflight_gen.jsonl"
"$PY" -m forge.client --config "$CONFIG" --condition teacher --split dev --limit 3 --samples 1 --out "$OUT/preflight_gen.jsonl" > "$OUT/preflight_stats.json"
"$PY" - "$OUT" "$CONFIG" "$DRY" <<'PYEOF'
import json, sys, yaml
from pathlib import Path
out, cfgp, dry = Path(sys.argv[1]), sys.argv[2], sys.argv[3] == "1"
rows = [json.loads(l) for l in (out / "preflight_gen.jsonl").read_text().splitlines()]
ok = sum(r["extract_ok"] for r in rows)
toks = sum(r["tokens_out"] for r in rows); secs = sum(r["latency_s"] for r in rows) or 1
cfg = yaml.safe_load(open(cfgp)); m = yaml.safe_load(open("config/models.yaml"))["sampling"]
fns = [json.loads(l) for l in open("data/functions.jsonl")]
n_teacher = sum(r["split"] in ("train", "dev") for r in fns) * m["teacher"]["samples_per_fn"]
ref_per_fn = m["eval"]["greedy"]["samples_per_fn"] + m["eval"]["sampled"]["samples_per_fn"]   # eval protocol v1.1
n_ref = sum(r["split"] == "heldout" for r in fns) * ref_per_fn
if dry:
    n_teacher, n_ref = 3, 2 * ref_per_fn
conc = cfg.get("concurrency"); conc = conc if isinstance(conc, int) and conc > 0 else 1
avg_lat = secs / len(rows)
est = (n_teacher + n_ref) * avg_lat / conc
print(f"smoke: {len(rows)} prompts, {ok} extracted, {toks / secs:.1f} tok/s per request, {avg_lat:.1f}s avg latency")
print(f"plan: {n_teacher} teacher + {n_ref} teacher_ref requests, concurrency {conc} -> estimated {est / 3600:.2f} h")
if ok == 0:
    print("PREFLIGHT FAIL: no harness extracted from the smoke prompts"); sys.exit(2)
PYEOF
echo "== run (resumable)"
if [[ $DRY == 1 ]]; then
  "$PY" -m forge.client --config "$CONFIG" --condition teacher --split dev --limit 3 --samples 1 --out "$OUT/gen_teacher.jsonl"
  "$PY" -m forge.client --config "$CONFIG" --condition teacher_ref --split dev --limit 2 --out "$OUT/gen_teacher_ref.jsonl"
else
  "$PY" -m forge.client --config "$CONFIG" --condition teacher --split train --out "$OUT/gen_teacher.jsonl"
  "$PY" -m forge.client --config "$CONFIG" --condition teacher --split dev --out "$OUT/gen_teacher.jsonl"
  mkdir -p "$OUT/sealed"
  "$PY" -m forge.client --config "$CONFIG" --condition teacher_ref --split heldout --out "$OUT/sealed/gen_teacher_ref.jsonl" \
    > "$OUT/sealed/client_stats.json"
  N_REF=$("$PY" -c "import json, yaml; e=yaml.safe_load(open('config/models.yaml'))['sampling']['eval']; print(sum(json.loads(l)['split']=='heldout' for l in open('data/functions.jsonl')) * (e['greedy']['samples_per_fn'] + e['sampled']['samples_per_fn']))")
  # Seal: record SHA-256 + row count in docs/DECISIONS.md (only once complete); final eval verifies it before gating.
  if "$PY" -m forge.sealed seal "$OUT/sealed/gen_teacher_ref.jsonl" --expect-rows "$N_REF"; then
    echo "teacher_ref (held-out): SEALED until final eval (not gated, not summarised)."
    # Commit the SEALED line on its own branch, PR + squash-merge (no manual step). Refuses safely if anything else changed.
    bash scripts/commit_sealed.sh || echo "WARNING: SEALED line not committed automatically; commit docs/DECISIONS.md by hand"
  else
    echo "teacher_ref (held-out): incomplete, NOT sealed yet: rerun this script to resume, it seals when all $N_REF rows exist"
  fi
fi
# Gate + summarise what may be looked at today: teacher (training data); in a dry run also the dev teacher_ref path.
CONDS=teacher; [[ $DRY == 1 ]] && CONDS="teacher teacher_ref"
echo "== gate (jobs=$JOBS): $CONDS"
for c in $CONDS; do
  "$PY" -m forge.gate batch --in "$OUT/gen_$c.jsonl" --out "$OUT/gate_$c.jsonl" --jobs "$JOBS"
done
echo "== dataset + thresholds (one extra pass if under; Kirito 2026-11-23)"
DS_ARGS=(--config "$CONFIG" --out "$OUT" --dataset-out data/dataset)
[[ $DRY == 1 ]] && DS_ARGS=(--config "$CONFIG" --out "$OUT" --dataset-out "$OUT/dataset" --dry-run)
ds_rc=0; JOBS="$JOBS" bash scripts/dataset_fallback.sh "${DS_ARGS[@]}" || ds_rc=$?
echo "== summary"
for c in $CONDS; do
  "$PY" scripts/gen_summary.py "$OUT/gen_$c.jsonl" "$OUT/gate_$c.jsonl" "$c" | tee "$OUT/summary_$c.md"
done
echo "== backup (Kirito 2026-11-23)"
if [[ $DRY == 1 ]]; then BACKUP_DIR="${FORGE_BACKUP_DIR:-runs/405b_dryrun_backups}"; else BACKUP_DIR="${FORGE_BACKUP_DIR:-$HOME/forge-mini-backups}"; fi
bash scripts/backup_405b.sh "$OUT" "$BACKUP_DIR"
if [[ $ds_rc != 0 ]]; then
  echo "== STOPPED $(date -Iseconds): dataset_fallback rc $ds_rc (4 = under config/dataset.yaml thresholds after the one"
  echo "   extra pass, or no access time for it). Teacher data is gated and backed up. Report to Kirito; do not lower"
  echo "   the thresholds or loosen the gate."
  exit "$ds_rc"
fi
echo "== done $(date -Iseconds)"
