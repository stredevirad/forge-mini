#!/usr/bin/env python3
"""Per-function MIN_GAIN table (SPEC E3 changed v1.2; Kirito 2026-11-22). Same rule for every library.

For each library: build the empty harness linked with the WHOLE instrumented archive inside the sandbox, run it once
with -print_coverage=1, and read libFuzzer's `COVERED_FUNC: hits: H edges: A/E <name> ...` lines. E is the number of
instrumented edges in that function. MIN_GAIN(fn) = min(10, ceil(0.5 * E)). The table covers every inventory
function (train, dev, held-out) and is written once to config/min_gain.json, then frozen (tests check it).
Mechanical build output only: no library source is opened.

  .venv/bin/python scripts/compute_min_gain.py            # writes config/min_gain.json
  .venv/bin/python scripts/compute_min_gain.py --check    # recompute and compare with the frozen table
"""
from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import yaml  # noqa: E402

from forge import gate as G  # noqa: E402

CAP = 10
RULE = "min(10, ceil(0.5 * E)); E = instrumented edges in the target function (libFuzzer COVERED_FUNC, whole archive)"


def min_gain(edges: int) -> int:
    return min(CAP, math.ceil(0.5 * edges))


def lib_edges(lib: str) -> dict[str, int]:
    job = ROOT / "runs" / "min_gain" / lib
    shutil.rmtree(job, ignore_errors=True)
    (job / "corpus").mkdir(parents=True)
    (job / "corpus" / "empty").write_bytes(b"")
    (job / "empty.c").write_text("#include <stdint.h>\n#include <stddef.h>\n"
                                 "int LLVMFuzzerTestOneInput(const uint8_t *d, size_t n){(void)d;(void)n;return 0;}\n")
    b = G.sb(job, 120, "/bin/sh", "-c",
             f"{G.CC} {' '.join(G.HF)} -c empty.c -o empty.o && "
             f"{G.CC} {' '.join(G.LINK)} empty.o -Wl,--whole-archive /deps/{lib}/lib{lib}.a -Wl,--no-whole-archive -o h")
    if b.returncode != 0:
        raise RuntimeError(f"{lib}: whole-archive build failed: {b.stderr[-800:]}")
    r = G.sb(job, 120, "./h", "-runs=1", "-print_coverage=1", "corpus")
    (job / "run.log").write_text(r.stderr)
    edges: dict[str, int] = {}
    for e, name in re.findall(r"^(?:UN)?COVERED_FUNC: hits: \d+ edges: \d+/(\d+) (\S+)", r.stderr, re.M):
        edges[name] = max(edges.get(name, 0), int(e))   # a name listed twice (should not happen for public functions)
    if not edges:
        raise RuntimeError(f"{lib}: no COVERED_FUNC lines (rc={r.returncode}): {r.stderr[-800:]}")
    return edges


def compute() -> dict:
    recs = [json.loads(l) for l in (ROOT / "data" / "functions.jsonl").read_text().splitlines() if l.strip()]
    exp = yaml.safe_load((ROOT / "tests" / "gate" / "expected.yaml").read_text())
    wanted: dict[str, set[str]] = {}
    for r in recs:
        wanted.setdefault(r["lib"], set()).add(r["name"])
    for lib, target in exp["targets"].items():        # gate fixtures' targets (already inventory functions)
        wanted.setdefault(lib, set()).add(target)
    table, missing = {}, []
    for lib in sorted(wanted):
        e = lib_edges(lib)
        for name in sorted(wanted[lib]):
            if name not in e:
                missing.append(f"{lib}:{name}")
                continue
            table[f"{lib}:{name}"] = {"edges": e[name], "min_gain": min_gain(e[name])}
    if missing:
        raise RuntimeError(f"no instrumented-edge count for {missing}")
    return {"rule": RULE, "cap": CAP, "toolchain_id": G.toolchain_id(), "computed": str(date.today()),
            "status": "FROZEN", "functions": table}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    out = ROOT / "config" / "min_gain.json"
    new = compute()
    if a.check:
        old = json.loads(out.read_text())
        same = old["functions"] == new["functions"]
        print("min_gain table reproduces" if same else "min_gain table DIFFERS from the frozen config")
        return 0 if same else 1
    out.write_text(json.dumps(new, indent=1, sort_keys=True) + "\n")
    t = new["functions"]
    print(f"wrote {out}: {len(t)} functions; min_gain < 10 for {sum(v['min_gain'] < 10 for v in t.values())}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
