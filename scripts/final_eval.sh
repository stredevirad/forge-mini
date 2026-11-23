#!/usr/bin/env bash
# THE final eval as one rehearsed, resumable command (Kirito 2026-11-23, DECISIONS D-2026-11-23-1).
# Held-out runs only once (D-2026-11-22-5): all four conditions, frozen prompt harness_v2, gate v3, same machine.
#
#   FORGE_FINAL_EVAL=1 bash scripts/final_eval.sh      # held-out -> data/final_eval/
#   bash scripts/final_eval.sh --dev                    # REHEARSAL on the 13 dev functions -> runs/final_eval_rehearsal/
#   ... --check                                         # preflight only: prints every refusal reason, runs nothing
#
# If anything stops it, rerun the same command: every step skips finished work (generation and gating by sample_id,
# the campaign by (sample_id, run)). Held-out takes hours (the campaign alone is 3 x 5 min per passing harness), so
# run it detached:
#   systemd-run --user --unit=forge-final-eval --working-directory=$HOME/forge-mini --setenv=FORGE_FINAL_EVAL=1 \
#     -p StandardOutput=append:$HOME/forge-mini/runs/logs/final_eval.log \
#     -p StandardError=append:$HOME/forge-mini/runs/logs/final_eval.log -- bash scripts/final_eval.sh
#
# Steps (nothing starts until the whole preflight passes; it lists every failure at once):
#   0. preflight: FORGE_FINAL_EVAL=1; prompt files = tag harness_v2; gate v3; inventory = the frozen 15 held-out;
#      untuned GGUF (config/student.local.yaml) and tuned GGUF (config/student.tuned.yaml, refused while OPEN)
#      present with matching SHA-256, tuned != untuned; sealed teacher_ref present and its hash matches the SEALED
#      record in docs/DECISIONS.md; campaign 3 x 300 s; <= 4 workers (Rule 16); llama-server built; >= 5 GB free.
#   1. untuned + fewshot: scripts/run_baselines.sh (eval sampling from config/models.yaml) -> $OUT/student/
#   2. tuned:             scripts/run_baselines.sh with the tuned config                   -> $OUT/tuned/
#   3. teacher_ref:       scripts/final_eval_teacher_ref.sh: verify the seal, then gate    -> $OUT/teacher_ref/
#      (steps 1-3 gate with the current gate; run_baselines and final_eval_teacher_ref refuse mixed gate versions)
#   4. campaign: forge.evaluate campaign over every passing harness of all four conditions, one machine
#      -> $OUT/campaign.jsonl
#   5. report: forge.final_eval (all four on gate v3, full coverage, campaign complete) -> $OUT/results.md,
#      $OUT/final_metrics.json; hand-review sheet -> $OUT/review.md
#
# --dev differences (rehearsal only; never touches held-out): split dev; tuned = config/student.tuned.rehearsal.yaml
#   (0.5B CPU-smoke adapter GGUF); teacher_ref = stand-in teacher output from scripts/standin_data.sh
#   (runs/standin_teacher_ref_<prompt>/, sealed into the rehearsal ledger SEALED.md there); campaign 1 x 10 s.
# Env: OUT, TUNED_CONFIG, SEALED, JOBS (gate workers, 4), CAMPAIGN_JOBS (2); --dev only: SEAL_LEDGER,
#   CAMPAIGN_RUNS, CAMPAIGN_SECONDS.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; cd "$ROOT"
PY="$ROOT/.venv/bin/python"
MODE=heldout; CHECK=0
for a in "$@"; do
  case "$a" in
    --dev) MODE=dev ;;
    --check) CHECK=1 ;;
    -h|--help) sed -n '2,37p' "$0"; exit 0 ;;
    *) echo "final_eval: unknown argument $a" >&2; exit 2 ;;
  esac
done
EXPECT_GATE=3                     # the final eval is rehearsed with gate v3; a new gate version must be adopted deliberately
TAG="$("$PY" -c 'from forge.prompts import PROMPT_VERSION; print(PROMPT_VERSION)')"
STUDENT_CONFIG=config/student.local.yaml
if [[ $MODE == heldout ]]; then
  [[ "${FORGE_FINAL_EVAL:-0}" == 1 ]] || {
    echo "final_eval: held-out runs only once, at the final eval: set FORGE_FINAL_EVAL=1 (rehearsal on dev: --dev)" >&2; exit 2; }
  SPLIT=heldout
  OUT="${OUT:-data/final_eval}"
  TUNED_CONFIG="${TUNED_CONFIG:-config/student.tuned.yaml}"
  SEALED="${SEALED:-data/405b/sealed/gen_teacher_ref.jsonl}"
  LEDGER=docs/DECISIONS.md                       # canonical; not overridable on held-out
  CAMPAIGN_RUNS="${CAMPAIGN_RUNS:-3}"; CAMPAIGN_SECONDS="${CAMPAIGN_SECONDS:-300}"   # preflight refuses anything else
else
  SPLIT=dev
  OUT="${OUT:-runs/final_eval_rehearsal}"
  TUNED_CONFIG="${TUNED_CONFIG:-config/student.tuned.rehearsal.yaml}"
  SEALED="${SEALED:-runs/standin_teacher_ref_$TAG/gen_teacher_ref.jsonl}"
  LEDGER="${SEAL_LEDGER:-runs/standin_teacher_ref_$TAG/SEALED.md}"
  CAMPAIGN_RUNS="${CAMPAIGN_RUNS:-1}"; CAMPAIGN_SECONDS="${CAMPAIGN_SECONDS:-10}"
fi
JOBS="${JOBS:-4}"; CAMPAIGN_JOBS="${CAMPAIGN_JOBS:-2}"
ts() { date '+%F %T'; }

echo "== [$(ts)] final_eval ($MODE) preflight"
INPUTS="$("$PY" - "$MODE" "$STUDENT_CONFIG" "$TUNED_CONFIG" "$SEALED" "$LEDGER" "$CAMPAIGN_RUNS" "$CAMPAIGN_SECONDS" \
  "$EXPECT_GATE" "$JOBS" "$CAMPAIGN_JOBS" <<'PY'
import hashlib, json, shutil, subprocess, sys
from datetime import datetime
from pathlib import Path
import yaml
mode, student_cfg, tuned_cfg, sealed, ledger, c_runs, c_secs, expect_gate, jobs, cjobs = sys.argv[1:11]
fails: list[str] = []
info: dict = {"mode": mode, "at": datetime.now().astimezone().isoformat(timespec="seconds")}


def git(*a: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *a], capture_output=True, text=True)


def sha256(p: str) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# prompt freeze (same file list as run_baselines.sh) and provenance
from forge.prompts import PROMPT_VERSION as TAG
if git("rev-parse", "-q", "--verify", f"refs/tags/{TAG}").returncode:
    fails.append(f"git tag {TAG} (frozen prompt) missing")
else:
    for f in ("prompts/", "forge/prompts.py", "forge/fewshot.py", "forge/headers.py", "forge/inventory.py",
              "config/models.yaml", "config/inventory.yaml"):
        if Path(f).exists() and git("diff", "--quiet", TAG, "--", f).returncode:
            fails.append(f"{f} differs from the frozen prompt tag {TAG}")
    info["prompt"] = {"version": TAG, "tag_commit": git("rev-parse", f"{TAG}^{{commit}}").stdout.strip()}
info["git_head"] = git("rev-parse", "HEAD").stdout.strip()
info["git_dirty"] = bool(git("status", "--porcelain").stdout.strip())

from forge.gate import GATE_VERSION, MACHINE_ID
if GATE_VERSION != expect_gate:
    fails.append(f"gate is v{GATE_VERSION}; the final eval is rehearsed with gate v{expect_gate} (adopt a new gate deliberately)")
info.update(gate_version=GATE_VERSION, machine_id=MACHINE_ID)

fns = []
if not Path("data/functions.jsonl").is_file():
    fails.append("data/functions.jsonl missing (make inventory)")
else:
    fns = [json.loads(l) for l in open("data/functions.jsonl") if l.strip()]
    held = sorted(r["name"] for r in fns if r["split"] == "heldout")
    want = sorted(n for v in json.load(open("config/heldout_sample.json")).values() for n in v)
    if held != want:
        fails.append("held-out set in data/functions.jsonl is not the frozen 15 (config/heldout_sample.json)")
    split = "heldout" if mode == "heldout" else "dev"
    info["functions"] = {"split": split, "n": sum(r["split"] == split for r in fns)}

g3 = yaml.safe_load(open("config/models.yaml"))["student"]


def model(path: str, role: str) -> dict | None:
    if not Path(path).is_file():
        fails.append(f"{role}: config {path} missing"); return None
    cfg = yaml.safe_load(open(path))
    open_keys = [k for k in ("model_file", "model_sha256") if str(cfg.get(k, "OPEN")).strip().upper() == "OPEN"]
    if open_keys:
        fails.append(f"{role}: {path}: {' and '.join(open_keys)} still OPEN (fill in after training + export)"); return None
    if cfg.get("rehearsal_only"):
        if mode == "heldout":
            fails.append(f"{role}: {path} is rehearsal_only; refused on held-out"); return None
    elif cfg.get("student") != g3["model"]:
        fails.append(f"{role}: {path} student {cfg.get('student')} != G3 student {g3['model']}"); return None
    if not Path(cfg["model_file"]).is_file():
        fails.append(f"{role}: model file {cfg['model_file']} missing"); return None
    h = sha256(cfg["model_file"])
    if h != cfg["model_sha256"]:
        fails.append(f"{role}: {cfg['model_file']} sha256 {h[:16]}… != {path} {cfg['model_sha256'][:16]}…"); return None
    return {"config": path, "model_id": cfg["model_id"], "model_file": cfg["model_file"], "sha256": h}


st, tu = model(student_cfg, "untuned/fewshot"), model(tuned_cfg, "tuned")
if st and tu and (st["sha256"] == tu["sha256"] or st["model_id"] == tu["model_id"]):
    fails.append("tuned: same model file or model_id as the untuned student")
info["models"] = {"untuned_fewshot": st, "tuned": tu}

from forge import sealed as S
p = Path(sealed)
if mode == "heldout":
    rec = S.recorded(p)                          # canonical ledger: docs/DECISIONS.md
    if rec is None:
        fails.append(f"teacher_ref: no SEALED record for {sealed} in docs/DECISIONS.md (405b_day.sh seals it)")
    if not p.is_file():
        fails.append(f"teacher_ref: sealed file {sealed} missing (written on the 405B day)")
    if rec is not None and p.is_file():
        try:
            info["teacher_ref"] = {"sealed": sealed, "sha256": S.verify(p)}
        except SystemExit as e:
            fails.append(f"teacher_ref: {e}")
else:
    lp = Path(ledger)
    if not p.is_file() or not lp.is_file():
        fails.append(f"teacher_ref (rehearsal): {sealed} or its ledger {ledger} missing: run scripts/standin_data.sh")
    else:
        sp = {r["fn_id"]: r["split"] for r in fns}
        bad = [r["fn_id"] for r in map(json.loads, filter(str.strip, open(p))) if sp.get(r["fn_id"]) != "dev"]
        if bad:
            fails.append(f"teacher_ref (rehearsal): {len(bad)} non-dev rows in {sealed} (e.g. {bad[0]})")
        else:
            try:
                info["teacher_ref"] = {"sealed": sealed, "ledger": ledger, "sha256": S.verify(p, decisions=lp)}
            except SystemExit as e:
                fails.append(f"teacher_ref (rehearsal): {e}")

if mode == "heldout" and (int(c_runs), int(c_secs)) != (3, 300):
    fails.append(f"campaign {c_runs} x {c_secs} s: the held-out campaign is 3 x 300 s (SPEC E6); overrides are --dev only")
info["campaign"] = {"runs": int(c_runs), "seconds": int(c_secs), "jobs": int(cjobs)}
for name, v in (("JOBS", jobs), ("CAMPAIGN_JOBS", cjobs)):
    if not 1 <= int(v) <= 4:
        fails.append(f"{name}={v}: 1..4 workers with no model server running (Rule 16)")
if not Path("third_party/llama.cpp/build/bin/llama-server").is_file():
    fails.append("llama-server not built (setup/build_llamacpp.sh)")
if shutil.disk_usage(".").free < 5 * 1024**3:
    fails.append("less than 5 GB free")
if fails:
    for f in fails:
        print(f"final_eval: REFUSED: {f}", file=sys.stderr)
    sys.exit(2)
print(json.dumps(info, sort_keys=True))
PY
)" || { echo "final_eval: REFUSED by the preflight above; nothing was run" >&2; exit 2; }
echo "preflight OK: $INPUTS"
[[ $CHECK == 1 ]] && exit 0

mkdir -p "$OUT" runs/logs
exec > >(tee -a "$OUT/final_eval.log") 2>&1
echo "== [$(ts)] final_eval ($MODE) start: out=$OUT split=$SPLIT tuned=$TUNED_CONFIG teacher_ref=$SEALED"
echo "$INPUTS" >> "$OUT/inputs.jsonl"

echo "== [$(ts)] step 1/5: untuned + fewshot ($STUDENT_CONFIG) -> $OUT/student"
CONFIG="$STUDENT_CONFIG" SPLIT="$SPLIT" OUT="$OUT/student" CONDITIONS="untuned fewshot" JOBS="$JOBS" \
  bash scripts/run_baselines.sh

echo "== [$(ts)] step 2/5: tuned ($TUNED_CONFIG) -> $OUT/tuned"
CONFIG="$TUNED_CONFIG" SPLIT="$SPLIT" OUT="$OUT/tuned" CONDITIONS="tuned" JOBS="$JOBS" bash scripts/run_baselines.sh

echo "== [$(ts)] step 3/5: teacher_ref: verify the seal, then gate -> $OUT/teacher_ref"
bash scripts/serve_local.sh stop >/dev/null 2>&1 || true          # Rule 16: no model server while gating/fuzzing
if [[ $MODE == dev ]]; then
  SEALED="$SEALED" SEAL_LEDGER="$LEDGER" OUT="$OUT/teacher_ref" JOBS="$JOBS" bash scripts/final_eval_teacher_ref.sh --dev
else
  SEALED="$SEALED" OUT="$OUT/teacher_ref" JOBS="$JOBS" bash scripts/final_eval_teacher_ref.sh
fi

G=( "$SEALED" "$OUT/student/gen_untuned.jsonl" "$OUT/student/gen_fewshot.jsonl" "$OUT/tuned/gen_tuned.jsonl" )
Q=( "$OUT/teacher_ref/gate_teacher_ref.jsonl" "$OUT/student/gate_untuned.jsonl" "$OUT/student/gate_fewshot.jsonl"
    "$OUT/tuned/gate_tuned.jsonl" )
C=( teacher_ref untuned fewshot tuned )
GENS=(); GATES=(); CONDS=()
for i in 0 1 2 3; do GENS+=(--gen "${G[$i]}"); GATES+=(--gate "${Q[$i]}"); CONDS+=(--cond "${C[$i]}" "${G[$i]}" "${Q[$i]}"); done

echo "== [$(ts)] step 4/5: campaign ($CAMPAIGN_RUNS x ${CAMPAIGN_SECONDS}s per passing harness, $CAMPAIGN_JOBS parallel, this machine)"
"$PY" - "$CAMPAIGN_RUNS" "$CAMPAIGN_SECONDS" "$CAMPAIGN_JOBS" "$OUT/campaign.jsonl" "${Q[@]}" <<'PY'
import json, sys
from pathlib import Path
runs, secs, jobs, out = int(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), Path(sys.argv[4])
n = sum(json.loads(l)["verdict"] == "pass" for p in sys.argv[5:] for l in open(p) if l.strip())
done = sum(1 for l in out.read_text().splitlines() if l.strip()) if out.exists() else 0
left = max(0, n * runs - done)
print(f"campaign: {n} passing harnesses x {runs} = {n * runs} runs ({done} done); "
      f"~{left * (secs + 15) / jobs / 3600:.2f} h left at {jobs} parallel")
PY
"$PY" -m forge.evaluate campaign "${GENS[@]}" "${GATES[@]}" --out "$OUT/campaign.jsonl" --runs "$CAMPAIGN_RUNS" \
  --seconds "$CAMPAIGN_SECONDS" --jobs "$CAMPAIGN_JOBS" > "$OUT/campaign_summary.json"

echo "== [$(ts)] step 5/5: report (forge.final_eval) -> $OUT/results.md"
"$PY" -m forge.final_eval --out "$OUT" --split "$SPLIT" "${CONDS[@]}" --campaign "$OUT/campaign.jsonl" \
  --campaign-runs "$CAMPAIGN_RUNS" --campaign-seconds "$CAMPAIGN_SECONDS"
"$PY" -m forge.report review "${GENS[@]}" "${GATES[@]}" --out "$OUT/review.md" --per-condition 10 --seed 1
echo "== [$(ts)] final_eval ($MODE) DONE: $OUT/results.md, $OUT/final_metrics.json, $OUT/review.md"
