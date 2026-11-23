"""forge.final_eval — the final-eval report over all four conditions (DECISIONS D-2026-11-22-5/-9, D-2026-11-23-1).

Normally run by scripts/final_eval.sh (its last step). Refuses (exit 2) unless:
  - FORGE_FINAL_EVAL=1 (final eval only) — not needed for `--split dev`, the rehearsal on the 13 dev functions;
  - exactly the four conditions teacher_ref, untuned, fewshot, tuned are given;
  - every generation row is a function of the split (held-out; dev for the rehearsal) of its condition, with the
    frozen prompt_version, and every condition covers all functions of that split;
  - every generation row is gated, and ALL gate rows of ALL four conditions carry the same gate_version, equal to the
    current forge.gate.GATE_VERSION (no mixing of gate versions across conditions);
  - with --campaign: every passing harness of every condition has exactly R runs of S seconds, all on ONE machine
    (SPEC E6: R=3, S=300 on held-out; the rehearsal may use a shorter campaign).
Writes <out>/final_metrics.json (incl. gate_version, prompt_version, toolchain_id, models, campaign) and
<out>/results.md (SPEC E6 table + per-condition failure stages incl. "defines target/library symbol" + campaign table).

  FORGE_FINAL_EVAL=1 python -m forge.final_eval --out data/final_eval \
      --cond teacher_ref GEN GATE --cond untuned GEN GATE --cond fewshot GEN GATE --cond tuned GEN GATE \
      --campaign data/final_eval/campaign.jsonl
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
from pathlib import Path

from forge.evaluate import metrics, read_jsonl
from forge.gate import GATE_VERSION
from forge.prompts import PROMPT_VERSION
from forge.report import table

ROOT = Path(__file__).resolve().parent.parent
CONDITIONS = ("teacher_ref", "untuned", "fewshot", "tuned")
SPEC_CAMPAIGN = (3, 300)          # SPEC E6: each passing harness, 3 runs x 5 min, all conditions on the same machine


class Refused(Exception):
    pass


def check(runs: dict[str, tuple[list[dict], list[dict]]], functions: list[dict], gate_version: str = GATE_VERSION,
          prompt_version: str = PROMPT_VERSION, split: str = "heldout") -> dict:
    if set(runs) != set(CONDITIONS):
        raise Refused(f"need exactly the four conditions {CONDITIONS}; got {sorted(runs)}")
    want = {f["fn_id"] for f in functions if f["split"] == split}
    label = "held-out" if split == "heldout" else split
    if not want:
        raise Refused(f"no {label} functions in the inventory")
    versions: dict[str, set[str]] = {}
    toolchains: set[str] = set()
    models: dict[str, list[str]] = {}
    for cond, (gen, gate) in runs.items():
        q = {g["sample_id"]: g for g in gate}
        bad = [r["fn_id"] for r in gen if r["fn_id"] not in want]
        if bad:
            raise Refused(f"{cond}: {len(bad)} rows are not {label} functions (e.g. {bad[0]})")
        if any(r["condition"] != cond for r in gen):
            raise Refused(f"{cond}: rows from another condition in its generation file")
        pv = {r["prompt_version"] for r in gen}
        if pv != {prompt_version}:
            raise Refused(f"{cond}: prompt_version {sorted(pv)} != frozen {prompt_version}")
        missing = [r["sample_id"] for r in gen if r["sample_id"] not in q]
        if missing:
            raise Refused(f"{cond}: {len(missing)} harnesses not gated")
        if {r["fn_id"] for r in gen} != want:
            raise Refused(f"{cond}: covers {len({r['fn_id'] for r in gen})} of {len(want)} {label} functions")
        versions[cond] = {q[r["sample_id"]]["gate_version"] for r in gen}
        toolchains |= {q[r["sample_id"]]["toolchain_id"] for r in gen}
        models[cond] = sorted({str(r.get("model_id")) for r in gen})
    allv = set().union(*versions.values())
    if allv != {gate_version}:
        detail = ", ".join(f"{c}: {sorted(v)}" for c, v in sorted(versions.items()))
        raise Refused(f"all four conditions must be gated with gate v{gate_version} (current); found {detail}")
    return {"gate_version": gate_version, "prompt_version": prompt_version, "toolchain_id": sorted(toolchains),
            "split": split, "models": models}


def check_campaign(runs: dict[str, tuple[list[dict], list[dict]]], rows: list[dict], n_runs: int, seconds: int) -> dict:
    """Every passing harness of every condition has runs 0..n_runs-1 of `seconds` each, all on one machine."""
    passing: dict[str, str] = {}
    for cond, (gen, gate) in runs.items():
        q = {g["sample_id"]: g for g in gate}
        passing.update({r["sample_id"]: cond for r in gen if q[r["sample_id"]]["verdict"] == "pass"})
    seen: dict[tuple[str, int], dict] = {}
    dup = 0
    for r in rows:
        if r["sample_id"] not in passing:
            raise Refused(f"campaign row for {r['sample_id'][:12]}…, which is not a passing harness of these runs")
        if r["seconds"] != seconds:
            raise Refused(f"campaign run of {r['seconds']} s; every run must be {seconds} s")
        if not 0 <= r["run"] < n_runs:
            raise Refused(f"campaign run index {r['run']} outside 0..{n_runs - 1}")
        if (r["sample_id"], r["run"]) in seen:
            dup += 1
            continue
        seen[(r["sample_id"], r["run"])] = r
    missing = len(passing) * n_runs - len(seen)
    if missing:
        raise Refused(f"campaign incomplete: {missing} of {len(passing) * n_runs} runs missing (rerun to resume)")
    machines = sorted({r["machine_id"] for r in seen.values()})
    if len(machines) > 1:
        raise Refused(f"campaign ran on several machines {machines}; all conditions must run on the same machine")
    per = {}
    for cond in CONDITIONS:
        rs = [r for (sid, _), r in seen.items() if passing[sid] == cond]
        ok = [r for r in rs if r.get("ok")]
        covs = [r["final_cov"] for r in ok]
        per[cond] = {"harnesses": sum(c == cond for c in passing.values()), "runs": len(rs), "runs_ok": len(ok),
                     "build_failed": len(rs) - len(ok), "runs_with_crash": sum(bool(r.get("crashed")) for r in ok),
                     "mean_cov": statistics.fmean(covs) if covs else None,
                     "min_cov": min(covs) if covs else None, "max_cov": max(covs) if covs else None}
    return {"runs_per_harness": n_runs, "seconds": seconds, "machine_id": machines[0] if machines else None,
            "duplicate_rows": dup, "conditions": per}


def campaign_table(c: dict) -> str:
    out = [f"Fuzz campaign (SPEC E6): every passing harness × {c['runs_per_harness']} run(s) × {c['seconds']} s, "
           f"all conditions on one machine ({c['machine_id'] or 'no passing harness'}). Coverage = libFuzzer final cov.",
           "", "| condition | passing harnesses | runs | mean final cov | min–max | runs with a crash* |",
           "|---|---|---|---|---|---|"]
    for cond in CONDITIONS:
        p = c["conditions"][cond]
        mean = f"{p['mean_cov']:.1f}" if p["mean_cov"] is not None else "—"
        rng = f"{p['min_cov']}–{p['max_cov']}" if p["min_cov"] is not None else "—"
        bf = f" ({p['build_failed']} build failed)" if p["build_failed"] else ""
        out.append(f"| {cond} | {p['harnesses']} | {p['runs']}{bf} | {mean} | {rng} | {p['runs_with_crash']} |")
    out += ["", "*Crash inputs are kept for manual triage; they are not bugs found (SPEC E6). Coverage depends on which "
            "functions a condition passes on, so compare conditions with care."]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="forge.final_eval")
    ap.add_argument("--cond", nargs=3, action="append", metavar=("CONDITION", "GEN", "GATE"), required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--functions", default=str(ROOT / "data" / "functions.jsonl"))
    ap.add_argument("--split", choices=["heldout", "dev"], default="heldout",
                    help="dev = the final-eval REHEARSAL on the dev functions (no FORGE_FINAL_EVAL needed)")
    ap.add_argument("--campaign", help="campaign.jsonl from `forge.evaluate campaign` over all four conditions")
    ap.add_argument("--campaign-runs", type=int, default=SPEC_CAMPAIGN[0])
    ap.add_argument("--campaign-seconds", type=int, default=SPEC_CAMPAIGN[1])
    a = ap.parse_args(argv)
    rehearsal = a.split == "dev"
    if not rehearsal and os.environ.get("FORGE_FINAL_EVAL") != "1":
        print("forge.final_eval: final eval only (set FORGE_FINAL_EVAL=1)", file=sys.stderr)
        return 2
    if not rehearsal and a.campaign and (a.campaign_runs, a.campaign_seconds) != SPEC_CAMPAIGN:
        print(f"forge.final_eval: REFUSED: the held-out campaign is {SPEC_CAMPAIGN[0]} × {SPEC_CAMPAIGN[1]} s (SPEC E6)",
              file=sys.stderr)
        return 2
    runs = {c: (read_jsonl([g]), read_jsonl([q])) for c, g, q in a.cond}
    fns = read_jsonl([a.functions])
    try:
        info = check(runs, fns, split=a.split)
        camp = (check_campaign(runs, read_jsonl([a.campaign]), a.campaign_runs, a.campaign_seconds)
                if a.campaign else None)
    except Refused as e:
        print(f"forge.final_eval: REFUSED: {e}", file=sys.stderr)
        return 2
    gen = [r for g, _ in runs.values() for r in g]
    gate = [q for _, gq in runs.values() for q in gq]
    m = metrics(gen, gate, heldout_only=not rehearsal, functions=fns)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "final_metrics.json").write_text(json.dumps({**info, "rehearsal": rehearsal, "conditions": m,
                                                         "campaign": camp}, indent=2) + "\n")
    label = (f"REHEARSAL on the {len({f['fn_id'] for f in fns if f['split'] == 'dev'})} dev functions — plumbing only, "
             f"NOT results" if rehearsal else "FINAL EVAL") + f", prompt {info['prompt_version']}, gate v{info['gate_version']}"
    md = table(m, label=label, campaign={c: v for c, v in camp["conditions"].items() if v["mean_cov"] is not None}
               if camp else None)
    spec = "|".join(["final", ",".join(g for _, g, _ in a.cond), ",".join(q for _, _, q in a.cond)])
    stages = subprocess.run([sys.executable, str(ROOT / "scripts" / "compare_runs.py"), "--split", a.split,
                             "--run", spec], capture_output=True, text=True, check=True).stdout
    models = "Models: " + "; ".join(f"{c} = {', '.join(v)}" for c, v in info["models"].items())
    parts = [md, models, stages] + ([campaign_table(camp)] if camp else ["Fuzz campaign: not run."])
    (out / "results.md").write_text("\n\n".join(p.rstrip("\n") for p in parts) + "\n")
    print(md)
    print(f"gate v{info['gate_version']} for all four conditions; prompt {info['prompt_version']}; wrote {out}/results.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
