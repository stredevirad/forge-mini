#!/usr/bin/env python3
"""Compute empty_cov per library under SPEC E3 settings (3 repeats) -> data/baselines.json.

Everything is compiled and run inside tools/sandbox_run. The empty harness is the GLOSSARY one.
"""
from __future__ import annotations

import json
import re
import shutil
import statistics
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SB = str(ROOT / "tools" / "sandbox_run")
LIBS = ["cjson", "inih", "libyaml", "lz4", "zlib", "miniz", "cmp", "libcsv"]
REPEATS = 3
EMPTY = "#include <stddef.h>\n#include <stdint.h>\nint LLVMFuzzerTestOneInput(const uint8_t *d, size_t n){(void)d;(void)n;return 0;}\n"
HF = ["-fsanitize=address,undefined", "-fno-sanitize-recover=undefined", "-g", "-O1"]


def gate_cfg() -> dict:
    cfg = {}
    for line in (ROOT / "config" / "gate.yaml").read_text().splitlines():
        m = re.match(r"^(\w+):\s*([^#\s]+)", line)
        if m:
            cfg[m.group(1)] = m.group(2)
    return cfg


def sb(job: Path, timeout: int, *cmd: str) -> subprocess.CompletedProcess:
    return subprocess.run([SB, "--job", str(job), "--timeout", str(timeout), "--", *cmd],
                          capture_output=True, text=True)


def run_once(lib: str, rep: int, cfg: dict, whole_archive: bool = False) -> dict:
    job = ROOT / "runs" / "baselines" / lib / (f"rep{rep}" + ("-whole" if whole_archive else ""))
    shutil.rmtree(job, ignore_errors=True)
    job.mkdir(parents=True)
    (job / "empty.c").write_text(EMPTY)
    shutil.copytree(ROOT / "corpus" / "seed" / lib, job / "corpus")
    cc = "clang-23"
    b = sb(job, int(cfg["build_timeout_s"]), cc, *HF, f"-I/deps/{lib}/include", "-c", "empty.c", "-o", "empty.o")
    if b.returncode != 0:
        raise SystemExit(f"{lib}: harness compile failed\n{b.stderr[-2000:]}")
    archive = [f"/deps/{lib}/lib{lib}.a"]
    if whole_archive:  # informational cross-check only; the gate uses the SPEC E1 link line
        archive = ["-Wl,--whole-archive", *archive, "-Wl,--no-whole-archive"]
    b = sb(job, int(cfg["build_timeout_s"]), cc, "-fsanitize=fuzzer,address,undefined", "empty.o",
           *archive, "-o", "h")
    if b.returncode != 0:
        raise SystemExit(f"{lib}: link failed\n{b.stderr[-2000:]}")
    mtt = int(cfg["max_total_time_s"])
    r = sb(job, mtt + 30, "./h", f"-runs={cfg['N_RUN']}", "-seed=1", f"-max_len={cfg['max_len']}",
           f"-timeout={cfg['per_input_timeout_s']}", f"-rss_limit_mb={cfg['rss_limit_mb']}",
           f"-max_total_time={mtt}", "-print_final_stats=1", "corpus")
    (job / "run.log").write_text(r.stderr)
    done = re.findall(r"^#(\d+)\s+DONE\s+cov: (\d+)", r.stderr, re.M)
    inited = re.findall(r"INITED cov: (\d+)", r.stderr)
    execs = re.findall(r"stat::number_of_executed_units:\s*(\d+)", r.stderr)
    done_any = re.findall(r"^#(\d+)\s+DONE\b", r.stderr, re.M)
    if r.returncode != 0 or not done_any:
        raise SystemExit(f"{lib} rep{rep}: run failed rc={r.returncode}\n{r.stderr[-2000:]}")
    # libFuzzer omits "cov:" when no instrumented code is linked/executed -> 0 edges.
    no_cov = not done and "no interesting inputs were found" in r.stderr
    if not done and not no_cov:
        raise SystemExit(f"{lib} rep{rep}: cannot parse cov\n{r.stderr[-2000:]}")
    return {"rep": rep, "final_cov": int(done[-1][1]) if done else 0, "cov_line_absent": no_cov, "inited_cov": int(inited[-1]) if inited else None,
            "execs": int(execs[-1]) if execs else None, "rc": r.returncode}


def main() -> int:
    cfg = gate_cfg()
    tc = re.search(r"^toolchain_id:\s*(\S+)", (ROOT / "docs" / "TOOLCHAIN.lock").read_text(), re.M)
    out = {"gate_version": "1", "toolchain_id": tc.group(1) if tc else None, "machine_id": "laptop-125h",
           "settings": {k: cfg[k] for k in ("N_RUN", "max_len", "per_input_timeout_s", "rss_limit_mb", "max_total_time_s")},
           "libs": {}}
    for lib in LIBS:
        reps = [run_once(lib, i, cfg) for i in range(REPEATS)]
        covs = [r["final_cov"] for r in reps]
        wa = [run_once(lib, i, cfg, whole_archive=True)["final_cov"] for i in range(REPEATS)]
        out["libs"][lib] = {"empty_cov": covs[0], "repeats": reps, "stable": len(set(covs)) == 1,
                            "variance": statistics.pvariance(covs),
                            "xcheck_whole_archive_cov": wa}
        print(f"{lib:8s} empty_cov={covs} execs={[r['execs'] for r in reps]} stable={len(set(covs)) == 1} whole-archive cov={wa}")
    (ROOT / "data").mkdir(exist_ok=True)
    (ROOT / "data" / "baselines.json").write_text(json.dumps(out, indent=2) + "\n")
    print("wrote data/baselines.json")
    return 0 if all(v["stable"] for v in out["libs"].values()) else 1


if __name__ == "__main__":
    sys.exit(main())
