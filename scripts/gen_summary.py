#!/usr/bin/env python3
"""Per-library counts for a gen.jsonl (+ optional gate.jsonl): generated, extracted, built, passed."""
import json, sys
from collections import defaultdict
from pathlib import Path

def main(gen: str, gate: str | None = None, title: str = "") -> None:
    g = [json.loads(l) for l in Path(gen).read_text().splitlines()]
    q = {}
    if gate and Path(gate).exists():
        q = {r["sample_id"]: r for r in (json.loads(l) for l in Path(gate).read_text().splitlines())}
    t = defaultdict(lambda: defaultdict(int))
    for r in g:
        lib = r["fn_id"].split(":")[0]
        for key in (lib, "TOTAL"):
            t[key]["generated"] += 1
            t[key]["extracted"] += int(r["extract_ok"])
            qq = q.get(r["sample_id"])
            if qq:
                t[key]["gated"] += 1
                t[key]["built"] += int(qq["build"]["ok"])
                t[key]["passed"] += int(qq["verdict"] == "pass")
    if title:
        print(f"## {title}")
    print("| lib | generated | extracted | gated | built | passed |\n|---|---|---|---|---|---|")
    for lib in sorted(k for k in t if k != "TOTAL") + ["TOTAL"]:
        c = t[lib]
        print(f"| {lib} | {c['generated']} | {c['extracted']} | {c['gated']} | {c['built']} | {c['passed']} |")
    toks = sum(r["tokens_out"] for r in g); secs = sum(r["latency_s"] for r in g)
    print(f"\ntokens_out={toks}, summed request time={secs:.0f}s, per-request tokens/s={toks / secs if secs else 0:.1f}")

if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None, sys.argv[3] if len(sys.argv) > 3 else "")
