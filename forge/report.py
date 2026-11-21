"""forge.report — markdown results table and the hand-review sheet (SPEC E6).

  python -m forge.report table --metrics metrics.json [--campaign campaign.jsonl] [--label "laptop CPU, prompt v1"]
  python -m forge.report review --gen G.jsonl ... --gate Q.jsonl ... --out review.md [--per-condition 10] [--seed 1]
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

from forge.evaluate import read_jsonl, summarize_campaign

CLAIM_NOTE = ("Small pilot study. The primary metric is the greedy working-harness rate with a Wilson 95% interval; "
              "no significance testing, and no bugs-found claims unless reproduced and confirmed by Kirito.")
DEFS_NOTE = ("Eval protocol v1.1 (SPEC E4/E6, see DECISIONS): per function, 1 greedy sample (T=0) + 5 samples at T=0.8, "
             "seed = base + sample_idx. **Greedy working** = functions whose greedy harness passes the gate / functions. "
             "**Sampled pass rate** = passing T=0.8 harnesses / T=0.8 harnesses (no CI: samples are clustered within "
             "functions). **Fns with ≥ 1 pass** = functions with at least one passing harness among all samples. "
             "**Compile rate** and **edge gain** are over all harnesses (greedy + sampled).")


def table(metrics: dict, campaign: dict | None = None, label: str = "") -> str:
    lines = [f"### Results{f' ({label})' if label else ''}", "",
             "| condition | greedy working | greedy rate | 95% CI (Wilson) | sampled pass rate (T=0.8) | fns with ≥ 1 pass "
             "| compile rate (all) | mean edge gain (built) |" + (" campaign cov mean (min–max) |" if campaign else ""),
             "|---|---|---|---|---|---|---|---|" + ("---|" if campaign else "")]
    warnings = []
    for cond, m in metrics.items():
        g, s = m["greedy"], m["sampled"]
        lo, hi = g["wilson95"]
        gain = "—" if m["mean_gain_built"] is None else f"{m['mean_gain_built']:.1f}"
        srate = "—" if s["mean_pass_rate"] is None else f"{s['passing']} / {s['harnesses']} ({s['mean_pass_rate']:.1%})"
        row = (f"| {cond} | {g['passing']} / {g['functions']} | {g['rate']:.1%} | {lo:.1%}–{hi:.1%} | {srate} | "
               f"{m['functions_any_pass']} / {m['functions_attempted']} | "
               f"{m['built']} / {m['harnesses']} ({m['compile_rate']:.0%}) | {gain} |")
        if campaign:
            c = campaign.get(cond)
            row += f" {c['mean_cov']:.1f} ({c['min_cov']}–{c['max_cov']}) |" if c else " — |"
        lines.append(row)
        if m["ungated"]:
            warnings.append(f"{cond}: {m['ungated']} harness(es) not gated (counted as not passing)")
        if g["functions_without_greedy"]:
            warnings.append(f"{cond}: {g['functions_without_greedy']} function(s) have no greedy sample")
        if not s["balanced"]:
            warnings.append(f"{cond}: unequal T=0.8 samples per function "
                            f"({s['per_function_min']}–{s['per_function_max']}); sampled pass rate is pooled")
    lines += ["", DEFS_NOTE, ""]
    if warnings:
        lines += ["**Warnings:**"] + [f"- {w}" for w in warnings] + [""]
    lines += [CLAIM_NOTE, ""]
    return "\n".join(lines)


def review_sheet(gen: list[dict], gate: list[dict], per_condition: int = 10, seed: int = 1) -> str:
    q = {r["sample_id"]: r for r in gate}
    by: dict[str, list[dict]] = {}
    for r in sorted(gen, key=lambda r: r["sample_id"]):
        if r.get("harness_code"):
            by.setdefault(r["condition"], []).append(r)
    rng = random.Random(seed)
    out = ["# Hand-review sheet", "",
           f"{per_condition} random harnesses per condition (seed {seed}). Score each 0/1/2:",
           "**args** = arguments derived from fuzz bytes correctly; **nul** = NUL termination where needed;",
           "**cleanup** = everything allocated is freed. Gate verdict is shown for context only.", ""]
    for cond in sorted(by):
        pool = by[cond]
        pick = rng.sample(pool, min(per_condition, len(pool)))
        out += [f"## {cond}", "", "| # | fn_id | sample | gate | args | nul | cleanup | notes |", "|---|---|---|---|---|---|---|---|"]
        for i, r in enumerate(pick, 1):
            v = q.get(r["sample_id"], {}).get("verdict", "ungated")
            out.append(f"| {i} | {r['fn_id']} | {r['sample_id'][:12]} | {v} |  |  |  |  |")
        out.append("")
        for i, r in enumerate(pick, 1):
            out += [f"<details><summary>{cond} #{i} — {r['fn_id']}</summary>", "", "```c", r["harness_code"].rstrip(), "```",
                    "</details>", ""]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="forge.report")
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("table")
    t.add_argument("--metrics", required=True)
    t.add_argument("--campaign")
    t.add_argument("--label", default="")
    r = sub.add_parser("review")
    r.add_argument("--gen", action="append", required=True)
    r.add_argument("--gate", action="append", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--per-condition", type=int, default=10)
    r.add_argument("--seed", type=int, default=1)
    a = ap.parse_args(argv)
    if a.cmd == "table":
        camp = summarize_campaign(read_jsonl([a.campaign])) if a.campaign else None
        print(table(json.loads(Path(a.metrics).read_text()), camp, a.label))
        return 0
    Path(a.out).write_text(review_sheet(read_jsonl(a.gen), read_jsonl(a.gate), a.per_condition, a.seed))
    print(f"wrote {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
