"""forge.evaluate — per-condition metrics (SPEC E6, changed v1.1) and the eval fuzz-campaign runner.

Eval protocol v1.1 (SPEC E4): per function and condition, 1 greedy sample (T=0, sample_idx 0) + 5 samples at T=0.8.
A gen row is "greedy" iff its temperature is 0. Metrics per condition, over the held-out functions attempted:
  greedy working-harness rate = functions whose greedy harness passes / functions with a greedy sample
                                (primary; Wilson 95% CI, raw counts)
  sampled mean pass rate      = passing sampled (T>0) harnesses / sampled harnesses generated (pooled; no CI,
                                because samples are clustered within functions)
  functions with >= 1 pass    = functions with at least one passing harness (greedy or sampled) / functions attempted
  compile rate                = harnesses that build / harnesses generated (greedy + sampled)
  mean edge gain              = mean coverage.gain over harnesses that build
Ungated rows are counted in the denominators (as not passing) and reported as `ungated`, never silently dropped.
Campaign: every passing harness, R runs × T seconds each (default 3 × 300 s), sandboxed, resumable,
all conditions on the same machine; reports mean and min–max final coverage per condition.

  python -m forge.evaluate metrics --gen G.jsonl ... --gate Q.jsonl ... [--json out.json]
  python -m forge.evaluate campaign --gen G.jsonl ... --gate Q.jsonl ... --out campaign.jsonl [--runs 3] [--seconds 300] [--jobs 2]
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import os
import re
import shutil
import statistics
import sys
import threading
from collections import defaultdict
from pathlib import Path

from forge import gate as G
from forge.wilson import wilson_interval

ROOT = Path(__file__).resolve().parent.parent


def read_jsonl(paths: list[str]) -> list[dict]:
    rows = []
    for p in paths:
        rows += [json.loads(l) for l in Path(p).read_text().splitlines() if l.strip()]
    return rows


_FN_DEF = re.compile(r"^[ \t]*(?!(?:if|for|while|switch|return|else|do)\b)([A-Za-z_][\w \t\*]*?)\b([A-Za-z_]\w*)\s*"
                     r"\(([^;{}]*)\)\s*\{", re.M)


def defined_functions(code: str | None) -> set[str]:
    """Names of functions DEFINED (with a body) in C source; calls such as `if (f(x)) {` are not definitions.
    Source-level only: used for replies that never reach the gate (no harness extracted). Gated harnesses are checked
    exactly by gate check 0 (nm on the compiled object)."""
    from forge.gate import strip_comments
    return {m.group(2) for m in _FN_DEF.finditer(strip_comments(code or ""))}


def reply_code(row: dict) -> str:
    raw = row.get("raw_text") or ""
    blocks = re.findall(r"```[a-zA-Z+]*\n(.*?)```", raw, re.S)
    return "\n".join(blocks) if blocks else (row.get("harness_code") or raw)


def is_greedy(row: dict) -> bool:
    """Eval protocol v1.1: the greedy sample is the one at temperature 0 (sample_idx 0)."""
    return float(row["temperature"]) == 0.0


def metrics(gen: list[dict], gate: list[dict], heldout_only: bool = True, functions: list[dict] | None = None) -> dict:
    q = {r["sample_id"]: r for r in gate}
    held = None
    if heldout_only and functions is not None:
        held = {f["fn_id"] for f in functions if f["split"] == "heldout"}
    by_cond: dict[str, dict] = defaultdict(lambda: {"fns": set(), "greedy": {}, "sampled": defaultdict(lambda: [0, 0]),
                                                    "fn_any_pass": set(), "harnesses": 0, "built": 0,
                                                    "gains": [], "ungated": 0})
    seen: set[str] = set()
    for r in gen:
        if held is not None and r["fn_id"] not in held:
            continue
        if r["sample_id"] in seen:          # the same record passed in twice (e.g. two copies of a file)
            continue
        seen.add(r["sample_id"])
        fn = r["fn_id"]
        c = by_cond[r["condition"]]
        c["fns"].add(fn)
        c["harnesses"] += 1
        g = q.get(r["sample_id"])
        passed = g is not None and g["verdict"] == "pass"
        if is_greedy(r):
            if fn in c["greedy"]:
                raise ValueError(f"two different greedy samples for {r['condition']} {fn}: mixed runs? "
                                 f"({c['greedy'][fn][0][:12]} vs {r['sample_id'][:12]})")
            c["greedy"][fn] = (r["sample_id"], passed)
        else:
            c["sampled"][fn][0] += 1
            c["sampled"][fn][1] += int(passed)
        if g is None:
            c["ungated"] += 1
            continue
        if g["build"]["ok"]:
            c["built"] += 1
            c["gains"].append(g["coverage"]["gain"])
        if passed:
            c["fn_any_pass"].add(fn)
    out = {}
    for cond, c in sorted(by_cond.items()):
        ng = len(c["greedy"])
        kg = sum(p for _, p in c["greedy"].values())
        lo, hi = wilson_interval(kg, ng)
        ns = sum(v[0] for v in c["sampled"].values())
        ks = sum(v[1] for v in c["sampled"].values())
        per_fn = sorted(v[0] for v in c["sampled"].values())
        out[cond] = {
            "functions_attempted": len(c["fns"]),
            "greedy": {"functions": ng, "passing": kg, "rate": kg / ng if ng else 0.0, "wilson95": [lo, hi],
                       "functions_without_greedy": len(c["fns"]) - ng},
            "sampled": {"harnesses": ns, "passing": ks, "mean_pass_rate": ks / ns if ns else None,
                        "functions": len(per_fn), "per_function_min": per_fn[0] if per_fn else 0,
                        "per_function_max": per_fn[-1] if per_fn else 0,
                        "balanced": len(set(per_fn)) <= 1 and len(per_fn) in (0, len(c["fns"]))},
            "functions_any_pass": len(c["fn_any_pass"]),
            "harnesses": c["harnesses"], "built": c["built"],
            "compile_rate": c["built"] / c["harnesses"] if c["harnesses"] else 0.0,
            "mean_gain_built": statistics.fmean(c["gains"]) if c["gains"] else None,
            "ungated": c["ungated"]}
    return out


# ------------------------------------------------------------------ campaign
def _campaign_one(g: dict, rec_gate: dict, run_idx: int, seconds: int, cfg: dict) -> dict:
    lib, target = g["fn_id"].split(":", 1)
    job = ROOT / "runs" / "campaign" / f"{g['sample_id'][:20]}-r{run_idx}"
    shutil.rmtree(job, ignore_errors=True)
    job.mkdir(parents=True)
    (job / "harness.c").write_text(g["harness_code"])
    b = G.sb(job, 90, "/bin/sh", "-c",
             f"{G.CC} {' '.join(G.HF)} -I/deps/{lib}/include -c harness.c -o harness.o && "
             f"{G.CC} {' '.join(G.LINK)} harness.o /deps/{lib}/lib{lib}.a -o h")
    if b.returncode != 0:
        return {"ok": False, "error": "build_failed"}
    shutil.copytree(ROOT / "corpus" / "seed" / lib, job / "corpus")
    (job / "artifacts").mkdir()
    r = G.sb(job, seconds + 60, "./h", f"-max_total_time={seconds}", f"-seed={run_idx + 1}",
             f"-max_len={cfg['max_len']}", f"-timeout={cfg['per_input_timeout_s']}",
             f"-rss_limit_mb={cfg['rss_limit_mb']}", "-print_final_stats=1", "-artifact_prefix=/work/artifacts/", "corpus")
    p = G.parse_run(r.stderr, r.returncode)
    crashes = len(list((job / "artifacts").glob("*")))
    return {"ok": True, "final_cov": p["final_cov"] or 0, "execs": p["execs"], "crashed": p["kind"] is not None,
            "artifacts": crashes}


def campaign(gen: list[dict], gate: list[dict], out: Path, runs: int, seconds: int, jobs: int) -> dict:
    cfg = G.load_config()
    q = {r["sample_id"]: r for r in gate}
    done = set()
    if out.exists():
        for l in out.read_text().splitlines():
            try:
                d = json.loads(l); done.add((d["sample_id"], d["run"]))
            except (json.JSONDecodeError, KeyError):
                pass
    tasks = [(g, r) for g in gen if q.get(g["sample_id"], {}).get("verdict") == "pass" for r in range(runs)
             if (g["sample_id"], r) not in done]
    # Interleave conditions (D-2026-11-23-1): all first runs before any second run, and within a run the order is by
    # sample_id (a hash), not by condition, so no condition gets a systematically cooler/quieter machine.
    tasks.sort(key=lambda t: (t[1], t[0]["sample_id"]))
    lock = threading.Lock()

    def one(t):
        g, run_idx = t
        res = _campaign_one(g, q[g["sample_id"]], run_idx, seconds, cfg)
        row = {"sample_id": g["sample_id"], "fn_id": g["fn_id"], "condition": g["condition"], "run": run_idx,
               "seconds": seconds, "machine_id": G.MACHINE_ID, **res}
        with lock, open(out, "a") as f:
            f.write(json.dumps(row, sort_keys=True) + "\n"); f.flush(); os.fsync(f.fileno())

    out.parent.mkdir(parents=True, exist_ok=True)
    with cf.ThreadPoolExecutor(max_workers=max(1, jobs)) as ex:
        list(ex.map(one, tasks))
    return summarize_campaign([json.loads(l) for l in out.read_text().splitlines()] if out.exists() else [])


def summarize_campaign(rows: list[dict]) -> dict:
    by: dict[str, list[int]] = defaultdict(list)
    for r in rows:
        if r.get("ok"):
            by[r["condition"]].append(r["final_cov"])
    return {c: {"runs": len(v), "mean_cov": statistics.fmean(v), "min_cov": min(v), "max_cov": max(v)}
            for c, v in sorted(by.items())}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="forge.evaluate")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("metrics", "campaign"):
        s = sub.add_parser(name)
        s.add_argument("--gen", action="append", required=True)
        s.add_argument("--gate", action="append", required=True)
        s.add_argument("--functions", default=str(ROOT / "data" / "functions.jsonl"))
    sub.choices["metrics"].add_argument("--json")
    sub.choices["metrics"].add_argument("--all-splits", action="store_true")
    c = sub.choices["campaign"]
    c.add_argument("--out", required=True)
    c.add_argument("--runs", type=int, default=3)
    c.add_argument("--seconds", type=int, default=300)
    c.add_argument("--jobs", type=int, default=2)
    a = ap.parse_args(argv)
    gen, gate = read_jsonl(a.gen), read_jsonl(a.gate)
    if a.cmd == "metrics":
        fns = read_jsonl([a.functions]) if Path(a.functions).exists() else None
        m = metrics(gen, gate, heldout_only=not a.all_splits, functions=fns)
        txt = json.dumps(m, indent=2)
        if a.json:
            Path(a.json).write_text(txt + "\n")
        print(txt)
        return 0
    print(json.dumps(campaign(gen, gate, Path(a.out), a.runs, a.seconds, a.jobs), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
