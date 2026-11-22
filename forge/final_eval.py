"""forge.final_eval — the final-eval report over all four conditions (DECISIONS D-2026-11-22-5/-9).

Refuses (exit 2) unless:
  - FORGE_FINAL_EVAL=1 (final eval only);
  - exactly the four conditions teacher_ref, untuned, fewshot, tuned are given;
  - every generation row is a held-out function of its condition, with the frozen prompt_version;
  - every generation row is gated, and ALL gate rows of ALL four conditions carry the same gate_version, equal to the
    current forge.gate.GATE_VERSION (no mixing of gate versions across conditions).
Writes <out>/final_metrics.json (incl. gate_version, prompt_version, toolchain_id) and <out>/final_results.md
(SPEC E6 table + per-condition failure stages incl. "defines target/library symbol").

  FORGE_FINAL_EVAL=1 python -m forge.final_eval --out data/final_eval \
      --cond teacher_ref GEN GATE --cond untuned GEN GATE --cond fewshot GEN GATE --cond tuned GEN GATE
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from forge.evaluate import metrics, read_jsonl
from forge.gate import GATE_VERSION
from forge.prompts import PROMPT_VERSION
from forge.report import table

ROOT = Path(__file__).resolve().parent.parent
CONDITIONS = ("teacher_ref", "untuned", "fewshot", "tuned")


class Refused(Exception):
    pass


def check(runs: dict[str, tuple[list[dict], list[dict]]], functions: list[dict], gate_version: str = GATE_VERSION,
          prompt_version: str = PROMPT_VERSION) -> dict:
    if set(runs) != set(CONDITIONS):
        raise Refused(f"need exactly the four conditions {CONDITIONS}; got {sorted(runs)}")
    held = {f["fn_id"] for f in functions if f["split"] == "heldout"}
    versions: dict[str, set[str]] = {}
    toolchains: set[str] = set()
    for cond, (gen, gate) in runs.items():
        q = {g["sample_id"]: g for g in gate}
        bad = [r["fn_id"] for r in gen if r["fn_id"] not in held]
        if bad:
            raise Refused(f"{cond}: {len(bad)} rows are not held-out functions (e.g. {bad[0]})")
        if any(r["condition"] != cond for r in gen):
            raise Refused(f"{cond}: rows from another condition in its generation file")
        pv = {r["prompt_version"] for r in gen}
        if pv != {prompt_version}:
            raise Refused(f"{cond}: prompt_version {sorted(pv)} != frozen {prompt_version}")
        missing = [r["sample_id"] for r in gen if r["sample_id"] not in q]
        if missing:
            raise Refused(f"{cond}: {len(missing)} harnesses not gated")
        if {r["fn_id"] for r in gen} != held:
            raise Refused(f"{cond}: covers {len({r['fn_id'] for r in gen})} of {len(held)} held-out functions")
        versions[cond] = {q[r["sample_id"]]["gate_version"] for r in gen}
        toolchains |= {q[r["sample_id"]]["toolchain_id"] for r in gen}
    allv = set().union(*versions.values())
    if allv != {gate_version}:
        detail = ", ".join(f"{c}: {sorted(v)}" for c, v in sorted(versions.items()))
        raise Refused(f"all four conditions must be gated with gate v{gate_version} (current); found {detail}")
    return {"gate_version": gate_version, "prompt_version": prompt_version, "toolchain_id": sorted(toolchains)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="forge.final_eval")
    ap.add_argument("--cond", nargs=3, action="append", metavar=("CONDITION", "GEN", "GATE"), required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--functions", default=str(ROOT / "data" / "functions.jsonl"))
    a = ap.parse_args(argv)
    if os.environ.get("FORGE_FINAL_EVAL") != "1":
        print("forge.final_eval: final eval only (set FORGE_FINAL_EVAL=1)", file=sys.stderr)
        return 2
    runs = {c: (read_jsonl([g]), read_jsonl([q])) for c, g, q in a.cond}
    fns = read_jsonl([a.functions])
    try:
        info = check(runs, fns)
    except Refused as e:
        print(f"forge.final_eval: REFUSED: {e}", file=sys.stderr)
        return 2
    gen = [r for g, _ in runs.values() for r in g]
    gate = [q for _, gq in runs.values() for q in gq]
    m = metrics(gen, gate, functions=fns)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "final_metrics.json").write_text(json.dumps({**info, "conditions": m}, indent=2) + "\n")
    label = f"FINAL EVAL, prompt {info['prompt_version']}, gate v{info['gate_version']}"
    md = table(m, label=label)
    spec = "|".join(["final", ",".join(g for _, g, _ in a.cond), ",".join(q for _, _, q in a.cond)])
    stages = subprocess.run([sys.executable, str(ROOT / "scripts" / "compare_runs.py"), "--split", "heldout",
                             "--run", spec], capture_output=True, text=True, check=True).stdout
    (out / "final_results.md").write_text(md + "\n" + stages)
    print(md)
    print(f"gate v{info['gate_version']} for all four conditions; prompt {info['prompt_version']}; wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
