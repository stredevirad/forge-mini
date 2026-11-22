#!/usr/bin/env python3
"""Side-by-side eval table for several runs (e.g. M8 v1 vs v2). Uses forge.evaluate.metrics (SPEC E6 v1.1 metrics).

  .venv/bin/python scripts/compare_runs.py --split heldout \
      --run "v1|data/m8/gen_untuned.jsonl,data/m8/gen_fewshot.jsonl|data/m8/gate_untuned.jsonl,data/m8/gate_fewshot.jsonl" \
      --run "v2|...|..."  > table.md
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from forge.evaluate import defined_functions, metrics, read_jsonl, reply_code  # noqa: E402

DEFINES = "defines target/library symbol"
_EXPORTS: dict[str, frozenset[str]] = {}


def exports(lib: str) -> frozenset[str]:
    if lib not in _EXPORTS:
        try:
            from forge.gate import library_exports
            _EXPORTS[lib] = library_exports(lib)
        except Exception:   # noqa: BLE001 — no sandbox: fall back to the target name only
            _EXPORTS[lib] = frozenset()
    return _EXPORTS[lib]


def stage(g: dict | None, row: dict | None = None) -> str:
    """First failing gate stage. Final-eval category (Kirito 2026-11-22): a harness rejected by gate check 0, or a
    reply that never became a harness but defines the target / another library-exported function, is counted as
    DEFINES for every condition."""
    if g is None:
        return "ungated"
    fr = g["fail_reason"] or ""
    if g["verdict"] == "pass":
        return "pass"
    if fr == "defines_library_symbol":
        return DEFINES
    if fr == "no_harness_extracted":
        if row is not None:
            lib, target = row["fn_id"].split(":", 1)
            if defined_functions(reply_code(row)) & ({target} | exports(lib)):
                return DEFINES
        return "no harness"
    if fr.startswith("build"):
        return "build fail"
    if fr.startswith("early_") or fr == "no_exec":
        return "crash < MIN_EXECS"
    r = fr.split(",")
    if "low_gain" in r:
        return "gain < MIN_GAIN"
    if any(x.startswith("target") for x in r):
        return "target not reached"
    return "input-insensitive"


STAGES = [DEFINES, "no harness", "build fail", "crash < MIN_EXECS", "gain < MIN_GAIN", "target not reached",
          "input-insensitive", "pass", "ungated"]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", action="append", required=True, help="label|gen1,gen2|gate1,gate2")
    ap.add_argument("--split", default="heldout")
    a = ap.parse_args(argv)
    fns = read_jsonl([str(ROOT / "data" / "functions.jsonl")])
    split_fns = {f["fn_id"] for f in fns if f["split"] == a.split}
    runs = []
    for spec in a.run:
        label, gens, gates = spec.split("|")
        gen = [r for r in read_jsonl(gens.split(",")) if r["fn_id"] in split_fns]
        gate = read_jsonl(gates.split(","))
        m = metrics(gen, gate, heldout_only=False)
        q = {g["sample_id"]: g for g in gate}
        st = collections.defaultdict(collections.Counter)
        passing = collections.defaultdict(set)
        for r in gen:
            s = stage(q.get(r["sample_id"]), r)
            st[r["condition"]][s] += 1
            if s == "pass":
                passing[r["condition"]].add(r["fn_id"])
        runs.append((label, m, st, passing))
    conds = sorted({c for _, m, _, _ in runs for c in m}, key=lambda c: ["untuned", "fewshot", "tuned", "teacher_ref"].index(c)
                   if c in ("untuned", "fewshot", "tuned", "teacher_ref") else 9)
    out = [f"| condition | metric | " + " | ".join(l for l, *_ in runs) + " |", "|---|---|" + "---|" * len(runs)]
    for c in conds:
        rows = {
            "greedy working (Wilson 95%)": lambda m: (f"{m['greedy']['passing']} / {m['greedy']['functions']} "
                                                     f"({m['greedy']['wilson95'][0]:.1%}–{m['greedy']['wilson95'][1]:.1%})"),
            "sampled pass rate (T=0.8)": lambda m: (f"{m['sampled']['passing']} / {m['sampled']['harnesses']} "
                                                   f"({(m['sampled']['mean_pass_rate'] or 0):.1%})"),
            "fns with ≥ 1 pass": lambda m: f"{m['functions_any_pass']} / {m['functions_attempted']}",
            "compile rate (all)": lambda m: f"{m['built']} / {m['harnesses']} ({m['compile_rate']:.0%})",
            "harnesses gated": lambda m: f"{m['harnesses'] - m['ungated']} / {m['harnesses']}",
        }
        for name, f in rows.items():
            out.append(f"| {c} | {name} | " + " | ".join(f(m[c]) if c in m else "—" for _, m, _, _ in runs) + " |")
    out += ["", "First failing gate stage (harnesses):", "",
            "| condition | stage | " + " | ".join(l for l, *_ in runs) + " |", "|---|---|" + "---|" * len(runs)]
    for c in conds:
        for s in STAGES:
            vals = [st[c][s] for _, _, st, _ in runs]
            if any(vals):
                out.append(f"| {c} | {s} | " + " | ".join(str(v) for v in vals) + " |")
    out += ["", "Functions with ≥ 1 passing harness:", ""]
    for c in conds:
        for label, _, _, passing in runs:
            names = ", ".join(sorted(passing[c])) or "none"
            out.append(f"- {c} · {label}: {names}")
    print("\n".join(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
