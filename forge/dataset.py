"""forge.dataset — build train.jsonl / val.jsonl from gen.jsonl + gate.jsonl (SPEC E4).

Keeps only gate passes from the `teacher` condition, refuses anything from held-out functions or
other conditions, deduplicates by whitespace-normalised SHA-256 of the harness, and splits by the
function's split in functions.jsonl (train -> train.jsonl, dev -> val.jsonl). The prompt is rebuilt
from the function record with the same prompt version the sample was generated with.

After building it prints the dataset report (Kirito 2026-11-23): rows per library, distinct functions covered, gate pass
rate per library, train/val counts. Thresholds (config/dataset.yaml, D-2026-11-23-3): a build from real (405B) teacher
rows is refused while min_train_rows / min_functions_covered are OPEN, or below them; nothing is written then.
Stand-in builds (every row from the local stand-in endpoint) are labelled PLUMBING and not held to the thresholds;
mixing stand-in and real rows is refused.

  python -m forge.dataset --gen A.jsonl [--gen B.jsonl] --gate A.gate.jsonl [--gate ...] --out-dir data/dataset
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import yaml

from forge.prompts import PROMPT_VERSION, build_messages, prompt_sha256

ROOT = Path(__file__).resolve().parent.parent
STANDIN_ENDPOINT = "local-llamacpp"      # the local stand-in teacher (config/teacher.local.yaml)


def norm_sha(code: str) -> str:
    return hashlib.sha256(re.sub(r"\s+", "", code).encode()).hexdigest()


def read_jsonl(paths: list[str]) -> list[dict]:
    out = []
    for p in paths:
        out += [json.loads(l) for l in Path(p).read_text().splitlines() if l.strip()]
    return out


def build(gen: list[dict], gate: list[dict], functions: list[dict]) -> tuple[list[dict], list[dict], dict]:
    fns = {f["fn_id"]: f for f in functions}
    verdict = {}
    for g in gate:
        verdict[g["sample_id"]] = g
    stats = Counter()
    seen: set[str] = set()
    seen_ids: set[str] = set()
    train, val = [], []
    for r in sorted(gen, key=lambda r: r["sample_id"]):           # deterministic order -> deterministic dedup
        if r["sample_id"] in seen_ids:
            stats["duplicate_sample_id"] += 1; continue           # same record in two input files
        seen_ids.add(r["sample_id"])
        stats["gen"] += 1
        f = fns.get(r["fn_id"])
        if f is None:
            stats["unknown_fn"] += 1; continue
        if f["split"] == "heldout" or r["condition"] != "teacher":
            stats["excluded_heldout_or_eval"] += 1; continue      # Rule 5: never train on held-out / eval outputs
        q = verdict.get(r["sample_id"])
        if not q:
            stats["not_gated"] += 1; continue
        if q["verdict"] != "pass" or not r.get("harness_code"):
            stats["gate_fail"] += 1; continue
        if r["prompt_version"] != PROMPT_VERSION:
            stats["other_prompt_version"] += 1; continue
        msgs = build_messages(f, r["prompt_version"])
        if prompt_sha256(msgs) != r["prompt_sha256"]:
            stats["prompt_mismatch"] += 1; continue              # record changed since generation; skip, don't guess
        h = norm_sha(r["harness_code"])
        if h in seen:
            stats["duplicate"] += 1; continue
        seen.add(h)
        ex = {"messages": [msgs[0], msgs[-1], {"role": "assistant", "content": "```c\n" + r["harness_code"].rstrip("\n") + "\n```"}],
              "fn_id": r["fn_id"], "lib": f["lib"], "sample_id": r["sample_id"], "prompt_version": r["prompt_version"]}
        (train if f["split"] == "train" else val).append(ex)
        stats["kept_" + f["split"]] += 1
    tf, vf = {e["fn_id"] for e in train}, {e["fn_id"] for e in val}
    assert not tf & vf, "fn_id in both train and val"
    return train, val, dict(stats)


def report(gen: list[dict], gate: list[dict], functions: list[dict], train: list[dict], val: list[dict]) -> dict:
    """Per library: teacher rows of train/dev functions, how many were gated and passed (gate pass rate, before
    dedup), rows kept in train/val, and distinct functions covered vs available."""
    fns = {f["fn_id"]: f for f in functions}
    verdict = {g["sample_id"]: g["verdict"] for g in gate}
    libs: dict[str, dict] = defaultdict(lambda: {"teacher_rows": 0, "gated": 0, "passed": 0, "train_rows": 0, "val_rows": 0,
                                                 "train_fns": set(), "val_fns": set(), "train_fns_available": 0,
                                                 "dev_fns_available": 0})
    for f in functions:
        if f["split"] in ("train", "dev"):
            libs[f["lib"]]["train_fns_available" if f["split"] == "train" else "dev_fns_available"] += 1
    seen: set[str] = set()
    endpoints: set[str] = set()
    for r in gen:
        f = fns.get(r["fn_id"])
        if r["sample_id"] in seen or f is None or f["split"] == "heldout" or r["condition"] != "teacher":
            continue
        seen.add(r["sample_id"])
        endpoints.add(str(r.get("endpoint")))
        L = libs[f["lib"]]
        L["teacher_rows"] += 1
        if r["sample_id"] in verdict:
            L["gated"] += 1
            L["passed"] += verdict[r["sample_id"]] == "pass"
    for rows, key in ((train, "train"), (val, "val")):
        for e in rows:
            libs[e["lib"]][f"{key}_rows"] += 1
            libs[e["lib"]][f"{key}_fns"].add(e["fn_id"])
    out = {}
    for lib, L in sorted(libs.items()):
        out[lib] = {**{k: v for k, v in L.items() if not isinstance(v, set)},
                    "train_fns_covered": len(L["train_fns"]), "val_fns_covered": len(L["val_fns"]),
                    "pass_rate": L["passed"] / L["gated"] if L["gated"] else None}
    tot = {k: sum(v[k] for v in out.values()) for k in ("teacher_rows", "gated", "passed", "train_rows", "val_rows",
                                                        "train_fns_covered", "val_fns_covered",
                                                        "train_fns_available", "dev_fns_available")}
    tot["pass_rate"] = tot["passed"] / tot["gated"] if tot["gated"] else None
    real = endpoints - {STANDIN_ENDPOINT}
    source = "mixed" if real and STANDIN_ENDPOINT in endpoints else ("real" if real else "plumbing")
    return {"source": source, "endpoints": sorted(endpoints), "libraries": out, "total": tot,
            "train": len(train), "val": len(val)}


def format_report(rep: dict) -> str:
    t = rep["total"]
    pct = lambda r: "—" if r is None else f"{r:.1%}"                      # noqa: E731
    head = {"plumbing": "PLUMBING (stand-in teacher; numbers mean nothing)", "real": "teacher data",
            "mixed": "MIXED stand-in + real rows (refused)"}[rep["source"]]
    lines = [f"Dataset report: {head}; endpoints {', '.join(rep['endpoints']) or '—'}", "",
             "| library | teacher rows | gated | passed | pass rate | train rows | val rows | train fns covered | val fns covered |",
             "|---|---|---|---|---|---|---|---|---|"]
    for lib, L in list(rep["libraries"].items()) + [("**total**", t)]:
        lines.append(f"| {lib} | {L['teacher_rows']} | {L['gated']} | {L['passed']} | {pct(L['pass_rate'])} | "
                     f"{L['train_rows']} | {L['val_rows']} | {L['train_fns_covered']} / {L['train_fns_available']} | "
                     f"{L['val_fns_covered']} / {L['dev_fns_available']} |")
    lines += ["", f"train.jsonl {rep['train']} rows, val.jsonl {rep['val']} rows; distinct functions covered: "
                   f"train {t['train_fns_covered']} / {t['train_fns_available']}, val {t['val_fns_covered']} / "
                   f"{t['dev_fns_available']}. Pass rate = gate passes / gated teacher rows (before dedup)."]
    return "\n".join(lines)


def check_thresholds(rep: dict, cfg: dict) -> tuple[list[str], str]:
    """(refusal reasons, status line). Real data: refused while OPEN or below a threshold. Plumbing: reported only."""
    if rep["source"] == "mixed":
        return [f"stand-in and real teacher rows mixed (endpoints {rep['endpoints']}); build them separately"], ""
    want = {"min_train_rows": rep["train"], "min_functions_covered": rep["total"]["train_fns_covered"]}
    is_open = [k for k in want if str(cfg.get(k, "OPEN")).strip().upper() == "OPEN"]
    if rep["source"] == "plumbing":
        return [], "thresholds: not applied (PLUMBING build from the stand-in teacher)"
    if is_open:
        return [f"config/dataset.yaml: {', '.join(is_open)} still OPEN (Kirito decides before the 405B day; "
                f"suggestions in DECISIONS D-2026-11-23-3)"], ""
    fails = [f"{k}: {v} < {cfg[k]}" for k, v in want.items() if v < int(cfg[k])]
    status = "thresholds: " + ", ".join(f"{k} {v} >= {cfg[k]}" for k, v in want.items())
    return fails, status


def zero_pass_train_fns(gen: list[dict], gate: list[dict], functions: list[dict]) -> list[str]:
    """TRAIN-split functions the teacher run covered (>= 1 teacher row) with no gate-passing harness: the targets of
    the one extra pass on the 405B day (D-2026-11-23-5)."""
    split = {f["fn_id"]: f["split"] for f in functions}
    passed = {g["sample_id"] for g in gate if g.get("verdict") == "pass"}
    tried, ok = set(), set()
    for r in gen:
        if r.get("condition") != "teacher" or split.get(r["fn_id"]) != "train":
            continue
        tried.add(r["fn_id"])
        if r["sample_id"] in passed:
            ok.add(r["fn_id"])
    return sorted(tried - ok)


def threshold_status(rep: dict, cfg: dict) -> dict:
    """The numbers vs the thresholds, whatever the data source (the fallback decides on these numbers).
    meets_thresholds is None while a threshold is OPEN."""
    vals = {"min_train_rows": rep["train"], "min_functions_covered": rep["total"]["train_fns_covered"]}
    is_open = any(str(cfg.get(k, "OPEN")).strip().upper() == "OPEN" for k in vals)
    return {"values": vals, "thresholds": {k: cfg.get(k, "OPEN") for k in vals},
            "meets_thresholds": None if is_open else all(v >= int(cfg[k]) for k, v in vals.items())}


def validate(rows: list[dict]) -> None:
    import jsonschema
    schema = json.loads((ROOT / "schemas" / "train.schema.json").read_text())
    for r in rows:
        jsonschema.validate(r, schema)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="forge.dataset")
    ap.add_argument("--gen", action="append", required=True)
    ap.add_argument("--gate", action="append", required=True)
    ap.add_argument("--functions", default=str(ROOT / "data" / "functions.jsonl"))
    ap.add_argument("--out-dir", default=str(ROOT / "data" / "dataset"))
    ap.add_argument("--thresholds", default=str(ROOT / "config" / "dataset.yaml"))
    ap.add_argument("--status-json", help="always write the threshold status + zero-pass train functions here "
                                          "(scripts/dataset_fallback.sh reads it)")
    a = ap.parse_args(argv)
    gen, gate, functions = read_jsonl(a.gen), read_jsonl(a.gate), read_jsonl([a.functions])
    train, val, stats = build(gen, gate, functions)
    validate(train + val)
    rep = report(gen, gate, functions, train, val)
    print(format_report(rep))
    cfg = yaml.safe_load(Path(a.thresholds).read_text()) or {}
    refusals, status = check_thresholds(rep, cfg)
    if a.status_json:
        Path(a.status_json).write_text(json.dumps(
            {**threshold_status(rep, cfg), "source": rep["source"], "train": rep["train"], "val": rep["val"],
             "written": not refusals, "refusals": refusals,
             "zero_pass_train_fns": zero_pass_train_fns(gen, gate, functions)}, indent=2) + "\n")
    if refusals:
        for r in refusals:
            print(f"forge.dataset: REFUSED: {r}", file=sys.stderr)
        print(f"forge.dataset: nothing written; {a.out_dir} still holds the previous build", file=sys.stderr)
        return 2
    print(status)
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for name, rows in (("train.jsonl", train), ("val.jsonl", val)):
        (out / name).write_text("".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows))
    (out / "stats.json").write_text(json.dumps({**stats, "source": rep["source"]}, indent=2) + "\n")
    (out / "report.json").write_text(json.dumps(rep, indent=2) + "\n")
    print(json.dumps({"train": len(train), "val": len(val), **stats}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
