"""forge.dataset — build train.jsonl / val.jsonl from gen.jsonl + gate.jsonl (SPEC E4).

Keeps only gate passes from the `teacher` condition, refuses anything from held-out functions or
other conditions, deduplicates by whitespace-normalised SHA-256 of the harness, and splits by the
function's split in functions.jsonl (train -> train.jsonl, dev -> val.jsonl). The prompt is rebuilt
from the function record with the same prompt version the sample was generated with.

  python -m forge.dataset --gen A.jsonl [--gen B.jsonl] --gate A.gate.jsonl [--gate ...] --out-dir data/dataset
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

from forge.prompts import PROMPT_VERSION, build_messages, prompt_sha256

ROOT = Path(__file__).resolve().parent.parent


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
    a = ap.parse_args(argv)
    train, val, stats = build(read_jsonl(a.gen), read_jsonl(a.gate), read_jsonl([a.functions]))
    validate(train + val)
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for name, rows in (("train.jsonl", train), ("val.jsonl", val)):
        (out / name).write_text("".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows))
    (out / "stats.json").write_text(json.dumps(stats, indent=2) + "\n")
    print(json.dumps({"train": len(train), "val": len(val), **stats}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
