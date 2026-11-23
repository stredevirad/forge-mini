#!/usr/bin/env bash
# Dataset thresholds + the ONE extra teacher pass (Kirito 2026-11-23, DECISIONS D-2026-11-23-5). Called by
# scripts/405b_day.sh after the teacher run is gated.
#   scripts/dataset_fallback.sh --config <teacher cfg> --out <dir with gen_teacher.jsonl + gate_teacher.jsonl>
#       --dataset-out <dir> [--functions <functions.jsonl>] [--dry-run]
# 1. Build the dataset (forge.dataset) and compare it with config/dataset.yaml (min_train_rows, min_functions_covered).
# 2. Under either threshold and access time remains -> ONE extra pass: 4 more samples at T=0.8 (sample_idx 4-7,
#    seeds 5-8) for every train function the teacher run covered with 0 passing harnesses -> gate -> rebuild.
#    "Access time remains" = config access_ends (if set) is >= 10 min away AND the endpoint answers GET /models.
# 3. Still under (or no access time for the pass) -> stop and report: exit 4.
# The thresholds come only from the committed config/dataset.yaml and the gate only from the committed config/gate.yaml
# + config/min_gain.json: never lowered or loosened to get past them (refuses, exit 2, if they differ from HEAD).
# Rerunning is safe: the pass is "teacher samples 0-7", so samples that exist are skipped; there is never a second pass.
# --dry-run: report only, never runs the extra pass, exit 0.
# Exit: 0 = thresholds met (or dry run); 4 = under the thresholds: stop and report; 2 = refused.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; cd "$ROOT"
PY="$ROOT/.venv/bin/python"
CONFIG=""; OUT=""; DS=""; FNS=data/functions.jsonl; DRY=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --config) CONFIG="$2"; shift 2 ;;
    --out) OUT="$2"; shift 2 ;;
    --dataset-out) DS="$2"; shift 2 ;;
    --functions) FNS="$2"; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    *) echo "dataset_fallback: unknown arg $1" >&2; exit 2 ;;
  esac
done
[[ -n "$CONFIG" && -n "$OUT" && -n "$DS" ]] || { echo "dataset_fallback: --config, --out and --dataset-out are required" >&2; exit 2; }
THRESHOLDS=config/dataset.yaml          # fixed: never overridden
EXTRA=4                                 # Kirito 2026-11-23: 4 more samples at T=0.8
for f in config/dataset.yaml config/gate.yaml config/min_gain.json; do
  git diff --quiet HEAD -- "$f" || {
    echo "dataset_fallback: REFUSED: $f differs from the committed version; thresholds and gate are never changed to get past them" >&2
    exit 2; }
done
if [[ -z "${JOBS:-}" ]]; then
  if systemctl --user is-active --quiet forge-llama-server; then JOBS=3; else JOBS=4; fi   # Rule 16
fi
GEN="$OUT/gen_teacher.jsonl"; GATE="$OUT/gate_teacher.jsonl"

build() {   # $1 = status file; forge.dataset exits 2 when it refuses to write (e.g. real data under the thresholds)
  local rc=0
  "$PY" -m forge.dataset --gen "$GEN" --gate "$GATE" --functions "$FNS" --out-dir "$DS" --thresholds "$THRESHOLDS" \
    --status-json "$1" || rc=$?
  [[ $rc == 0 || $rc == 2 ]] || { echo "dataset_fallback: forge.dataset failed (rc $rc)" >&2; exit 2; }
  [[ -s "$1" ]] || { echo "dataset_fallback: no status written ($1)" >&2; exit 2; }
}
verdict() {  # prints one line; exit 0 = meets, 1 = under, 2 = OPEN
  "$PY" - "$1" <<'PY'
import json, sys
s = json.load(open(sys.argv[1]))
v, t = s["values"], s["thresholds"]
line = (f"train rows {v['min_train_rows']} (min {t['min_train_rows']}), train functions covered "
        f"{v['min_functions_covered']} (min {t['min_functions_covered']}); source {s['source']}")
if s["meets_thresholds"] is None:
    print(f"thresholds OPEN in config/dataset.yaml: {line}"); sys.exit(2)
print(("MEETS THRESHOLDS: " if s["meets_thresholds"] else "UNDER THRESHOLDS: ") + line)
sys.exit(0 if s["meets_thresholds"] else 1)
PY
}

echo "== dataset_fallback: build + thresholds ($THRESHOLDS)"
build "$OUT/dataset_status_before.json"
rc=0; verdict "$OUT/dataset_status_before.json" || rc=$?
[[ $rc == 0 ]] && exit 0
[[ $rc == 2 ]] && { echo "dataset_fallback: REFUSED: thresholds OPEN" >&2; exit 2; }
if [[ $DRY == 1 ]]; then echo "dataset_fallback: dry run: under the thresholds; the extra pass is not run in a dry run"; exit 0; fi

ZERO=$("$PY" -c "import json,sys; print(' '.join(json.load(open(sys.argv[1]))['zero_pass_train_fns']))" "$OUT/dataset_status_before.json")
N_ZERO=$(wc -w <<< "$ZERO")
if [[ $N_ZERO == 0 ]]; then
  echo "STOP: under the thresholds and no train function has 0 passing harnesses, so the extra pass has nothing to do."
  echo "      Report to Kirito. The thresholds and the gate are not changed to get past them."
  exit 4
fi
TOTAL=$("$PY" -c "import yaml; print(int(yaml.safe_load(open('config/models.yaml'))['sampling']['teacher']['samples_per_fn']) + $EXTRA)")
echo "== dataset_fallback: access check for the extra pass ($N_ZERO train functions x $EXTRA samples)"
arc=0; "$PY" - "$CONFIG" "$GEN" "$N_ZERO" "$EXTRA" <<'PY' || arc=$?
import json, os, sys, urllib.request
from datetime import datetime, timedelta
import yaml
cfg = yaml.safe_load(open(sys.argv[1]))
rows = [json.loads(l) for l in open(sys.argv[2]) if l.strip()]
n_req = int(sys.argv[3]) * int(sys.argv[4])
lat = [r["latency_s"] for r in rows if r.get("latency_s")]
conc = cfg.get("concurrency"); conc = conc if isinstance(conc, int) and conc > 0 else 1
est = timedelta(seconds=n_req * (sum(lat) / len(lat) if lat else 60) / conc)
now = datetime.now().astimezone()
end = str(cfg.get("access_ends", "OPEN")).strip()
try:
    end_t = datetime.fromisoformat(end)
    end_t = end_t if end_t.tzinfo else end_t.astimezone()
except ValueError:
    end_t = None
    print(f"access_ends {end!r} not a time: relying on the endpoint health check only")
if end_t is not None:
    left = end_t - now
    print(f"access ends {end_t.isoformat(timespec='minutes')}: {left} left; extra pass estimated {est} ({n_req} requests)")
    if left < timedelta(minutes=10):
        print("no access time left for the extra pass"); sys.exit(1)
    if est > left:
        print("WARNING: the pass may not finish before access ends; whatever completes is gated and kept (resumable)")
else:
    print(f"extra pass estimated {est} ({n_req} requests)")
key = os.environ.get(cfg.get("api_key_env") or "", "")
req = urllib.request.Request(cfg["base_url"].rstrip("/") + "/models", headers={"Authorization": f"Bearer {key}"} if key else {})
try:
    code = urllib.request.urlopen(req, timeout=20).status
except Exception as e:  # noqa: BLE001
    code = f"error {e}"
print(f"endpoint {cfg['base_url']}/models -> {code}")
sys.exit(0 if code == 200 else 1)
PY
if [[ $arc != 0 ]]; then
  echo "STOP: under the thresholds and no access time for the extra pass. Report to Kirito."
  echo "      The thresholds and the gate are not changed to get past them."
  exit 4
fi

echo "== dataset_fallback: EXTRA PASS (one only): $EXTRA more samples at T=0.8 (teacher samples 0-$((TOTAL - 1)), existing ones skipped) for: $ZERO"
FNARGS=(); for f in $ZERO; do FNARGS+=(--fn-id "$f"); done
crc=0; "$PY" -m forge.client --config "$CONFIG" --functions "$FNS" --condition teacher --samples "$TOTAL" "${FNARGS[@]}" \
  --out "$GEN" > "$OUT/extra_pass_client_stats.json" || crc=$?
cat "$OUT/extra_pass_client_stats.json"
[[ $crc == 0 ]] || echo "WARNING: extra-pass generation incomplete (rc $crc, e.g. access ended); gating what exists"
echo "== dataset_fallback: gate the extra pass (jobs=$JOBS)"
grc=0; "$PY" -m forge.gate batch --in "$GEN" --out "$GATE" --jobs "$JOBS" || grc=$?
[[ $grc == 0 ]] || echo "WARNING: gate batch rc $grc (infra errors are retried by rerunning 405b_day.sh)"
"$PY" - "$GEN" "$OUT/extra_pass.json" "$EXTRA" "$TOTAL" $ZERO <<'PY'
import json, sys
gen, out, extra, total, fns = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), sys.argv[5:]
rows = [json.loads(l) for l in open(gen) if l.strip()]
got = {f: sum(r["fn_id"] == f and r["condition"] == "teacher" and total - extra <= r["sample_idx"] < total for r in rows)
       for f in fns}
json.dump({"functions": fns, "samples_per_function": extra, "sample_idx": [total - extra, total - 1],
           "written": got}, open(out, "w"), indent=2)
print(f"extra pass: {sum(got.values())} of {extra * len(fns)} samples written for {len(fns)} functions")
PY
echo "== dataset_fallback: rebuild + thresholds"
build "$OUT/dataset_status_after.json"
rc=0; verdict "$OUT/dataset_status_after.json" || rc=$?
[[ $rc == 0 ]] && exit 0
echo "STOP: still under the thresholds after the one extra pass. Report to Kirito."
echo "      The thresholds and the gate are not changed to get past them; no further passes."
exit 4
