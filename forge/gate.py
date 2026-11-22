"""forge.gate — the harness gate (SPEC E3) behind the frozen CLI contract (SPEC E5).

    harness-gate check --lib <lib> --target <fn> --harness <file.c> [--config config/gate.yaml]
    harness-gate batch --in gen.jsonl --out gate.jsonl --jobs <N> [--config ...]

Exit codes: 0 pass, 1 fail, 2 infrastructure error. Every compile/run goes through tools/sandbox_run.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import sys
import threading
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
SB = str(ROOT / "tools" / "sandbox_run")
GATE_VERSION = "3"   # v2: per-function MIN_GAIN (SPEC v1.2); v3: check 0, no library symbol defined (SPEC v1.3)
MACHINE_ID = os.environ.get("FORGE_MACHINE_ID", "laptop-125h")
CC = "clang-23"
HF = ["-fsanitize=address,undefined", "-fno-sanitize-recover=undefined", "-g", "-O1"]
LINK = ["-fsanitize=fuzzer,address,undefined"]


class InfraError(Exception):
    """The sandbox/machine broke, not the harness (exit code 2)."""


# ---------------------------------------------------------------- helpers
def load_config(path: str | Path | None = None) -> dict:
    p = Path(path) if path else ROOT / "config" / "gate.yaml"
    cfg = yaml.safe_load(p.read_text())
    for k in ("N_RUN", "MIN_EXECS", "MIN_GAIN", "max_len", "per_input_timeout_s", "rss_limit_mb",
              "max_total_time_s", "build_timeout_s"):
        cfg[k] = int(cfg[k])
    return cfg


_EXPORTS: dict[str, frozenset[str]] = {}
NM = "llvm-nm"                     # from the sandbox PATH (/usr/lib/llvm-N/bin)
_SYM_TYPES = set("TDBRVWCGSI")     # defined, externally visible symbol kinds in `nm` output


def parse_nm(text: str) -> set[str]:
    """Defined external symbol names from `llvm-nm --defined-only --extern-only` output."""
    out = set()
    for line in text.splitlines():
        p = line.split()
        if len(p) == 3 and p[1] in _SYM_TYPES:
            out.add(p[2])
    return out


_EXPORTS_LOCK = threading.Lock()


def library_exports(lib: str) -> frozenset[str]:
    """Symbols the instrumented archive defines and exports (sanitizer/coverage internals excluded), via the sandbox.
    Thread-safe within a process (lock) and across processes (a fresh scratch dir per lookup): parallel gate workers
    and concurrent gate runs must not share a job directory."""
    with _EXPORTS_LOCK:
        if lib not in _EXPORTS:
            base = ROOT / "runs" / "gate_exports"
            base.mkdir(parents=True, exist_ok=True)
            job = Path(tempfile.mkdtemp(prefix=f"{lib}-", dir=base))
            try:
                r = sb(job, 90, NM, "--defined-only", "--extern-only", f"/deps/{lib}/lib{lib}.a")
            finally:
                shutil.rmtree(job, ignore_errors=True)
            if r.returncode != 0:
                raise InfraError(f"nm on lib{lib}.a failed: {r.stderr[-300:]}")
            ex = frozenset(n for n in parse_nm(r.stdout) if not n.startswith(("__", ".", "asan.", "sancov.")))
            if not ex:
                raise InfraError(f"no exported symbols found in lib{lib}.a")
            _EXPORTS[lib] = ex
        return _EXPORTS[lib]


_MIN_GAIN_TABLE: dict | None = None


def min_gain_for(lib: str, target: str, cfg: dict) -> int:
    """SPEC E3 v1.2: MIN_GAIN(fn) = min(10, ceil(0.5 * instrumented edges of fn)), frozen in config/min_gain.json
    (scripts/compute_min_gain.py). A target missing from the table falls back to the global cap cfg["MIN_GAIN"]."""
    global _MIN_GAIN_TABLE
    if _MIN_GAIN_TABLE is None:
        p = ROOT / str(cfg.get("min_gain_table", "config/min_gain.json"))
        _MIN_GAIN_TABLE = json.loads(p.read_text())["functions"] if p.exists() else {}
    ent = _MIN_GAIN_TABLE.get(f"{lib}:{target}")
    return int(ent["min_gain"]) if ent else int(cfg["MIN_GAIN"])


def toolchain_id() -> str:
    m = re.search(r"^toolchain_id:\s*(\S+)", (ROOT / "docs" / "TOOLCHAIN.lock").read_text(), re.M)
    return m.group(1) if m else "unknown"


def empty_cov(lib: str) -> int:
    data = json.loads((ROOT / "data" / "baselines.json").read_text())
    return int(data["libs"][lib]["empty_cov"])


def strip_comments(src: str) -> str:
    src = re.sub(r"/\*.*?\*/", " ", src, flags=re.S)
    return re.sub(r"//[^\n]*", " ", src)


def sha256(s: str | bytes) -> str:
    return hashlib.sha256(s.encode() if isinstance(s, str) else s).hexdigest()


def sb(job: Path, timeout: int, *cmd: str) -> subprocess.CompletedProcess:
    r = subprocess.run([SB, "--job", str(job), "--timeout", str(timeout), "--", *cmd],
                       capture_output=True, text=True, errors="replace")
    if r.returncode == 125:
        raise InfraError(f"sandbox setup error: {r.stderr[-500:]}")
    return r


def last_int(pattern: str, text: str) -> int | None:
    m = re.findall(pattern, text, re.M)
    return int(m[-1]) if m else None


# ---------------------------------------------------------------- libFuzzer output parsing
CRASH_MARKERS = ("ERROR: AddressSanitizer", "ERROR: LeakSanitizer", "runtime error:",
                 "ERROR: libFuzzer: deadly signal", "ERROR: libFuzzer: fuzz target exited",
                 "ERROR: UndefinedBehaviorSanitizer", "SUMMARY: UndefinedBehaviorSanitizer")
TIMEOUT_MARKER = "ERROR: libFuzzer: timeout"
OOM_MARKERS = ("ERROR: libFuzzer: out-of-memory", "out-of-memory (malloc(")


def parse_run(out: str, rc: int) -> dict:
    execs = last_int(r"stat::number_of_executed_units:\s*(\d+)", out)
    if execs is None:
        execs = last_int(r"^#(\d+)\s", out) or 0
    if TIMEOUT_MARKER in out:
        kind = "timeout"
    elif any(m in out for m in OOM_MARKERS):
        kind = "oom"
    elif any(m in out for m in CRASH_MARKERS):
        kind = "crash"
    elif rc in (137, 143) and not re.search(r"^#\d+\s+DONE", out, re.M):
        kind = "oom"            # killed by the 2G scope (memcg OOM -> SIGKILL/SIGTERM), see DECISIONS M1
    elif rc == 124:
        kind = "outer_timeout"
    elif rc != 0:
        kind = "crash"
    else:
        kind = None
    final_cov = last_int(r"^#\d+\s+DONE\s+cov:\s*(\d+)", out)
    if final_cov is None:
        final_cov = last_int(r"^#\d+\s+\w+\s+cov:\s*(\d+)", out)
    covered = set(re.findall(r"^COVERED_FUNC: hits: \d+ edges: \d+/\d+ (\S+)", out, re.M))
    artifact = re.findall(r"Test unit written to (\S+)", out)
    return {"kind": kind, "execs": execs, "final_cov": final_cov, "covered": covered,
            "artifact": artifact[-1] if artifact else None,
            "done": bool(re.search(r"^#\d+\s+DONE", out, re.M))}


# ---------------------------------------------------------------- the gate
def check(lib: str, target: str, harness_src: str, cfg: dict, job: Path,
          sample_id: str | None = None, fn_id: str | None = None) -> tuple[dict, int]:
    hsha = sha256(harness_src)
    rec: dict = {"sample_id": sample_id or hsha, "harness_sha256": hsha, "fn_id": fn_id or f"{lib}:{target}",
                 "gate_version": GATE_VERSION, "toolchain_id": toolchain_id(), "machine_id": MACHINE_ID,
                 "build": {"ok": False, "seconds": 0.0, "stderr_tail": ""},
                 "run": {"ok": False, "outcome": "no_exec", "execs": 0, "late_crash": False, "artifact": None},
                 "coverage": {"final_cov": 0, "empty_cov": empty_cov(lib), "first_input_cov": 0, "gain": 0,
                              "target_in_source": False, "target_covered": False, "target_method": "print_coverage"},
                 "verdict": "fail", "fail_reason": None}
    shutil.rmtree(job, ignore_errors=True)
    job.mkdir(parents=True)
    (job / "harness.c").write_text(harness_src)

    # Check 1 — build (compile + link inside the sandbox, ≤ build_timeout_s), with
    # Check 0 (SPEC E3 changed v1.3) between compile and link: the harness object must not define any symbol the
    # library archive exports (the target or anything else); it could otherwise replace library code.
    t0 = time.monotonic()
    b = sb(job, 90, "/bin/sh", "-c",
           f"{CC} {' '.join(HF)} -I/deps/{lib}/include -c harness.c -o harness.o && "
           f"{NM} --defined-only --extern-only harness.o > harness.syms")
    clash: list[str] = []
    if b.returncode == 0:
        clash = sorted(parse_nm((job / "harness.syms").read_text()) & library_exports(lib))
        if not clash:
            b2 = sb(job, 90, "/bin/sh", "-c", f"{CC} {' '.join(LINK)} harness.o /deps/{lib}/lib{lib}.a -o h")
            b = subprocess.CompletedProcess(b2.args, b2.returncode, b.stdout + b2.stdout, (b.stderr or "") + (b2.stderr or ""))
    secs = round(time.monotonic() - t0, 2)
    tail = (b.stderr or "")
    if clash:
        tail += f"\ncheck0: harness defines symbol(s) exported by lib{lib}.a: {', '.join(clash)}\n"
    rec["build"] = {"ok": b.returncode == 0 and not clash and secs <= cfg["build_timeout_s"], "seconds": secs,
                    "stderr_tail": tail[-1500:]}
    if not rec["build"]["ok"]:
        rec["fail_reason"] = ("defines_library_symbol" if clash else
                              "build_timeout" if secs > cfg["build_timeout_s"] else "build_error")
        return rec, 1

    # Check 2 — run with fixed executions and seed
    seeds = sorted(p for p in (ROOT / "corpus" / "seed" / lib).iterdir() if p.is_file())
    shutil.copytree(ROOT / "corpus" / "seed" / lib, job / "corpus")
    (job / "first").mkdir()
    shutil.copy(seeds[0], job / "first" / seeds[0].name)
    (job / "artifacts").mkdir()
    mtt = cfg["max_total_time_s"]
    args = ["./h", f"-runs={cfg['N_RUN']}", "-seed=1", f"-max_len={cfg['max_len']}",
            f"-timeout={cfg['per_input_timeout_s']}", f"-rss_limit_mb={cfg['rss_limit_mb']}",
            f"-max_total_time={mtt}", "-print_final_stats=1", "-print_coverage=1",
            "-artifact_prefix=/work/artifacts/"]
    r = sb(job, mtt + 30, *args, "corpus")
    (job / "run.log").write_text(r.stderr)
    p = parse_run(r.stderr, r.returncode)
    rec["run"]["execs"] = p["execs"]
    if p["kind"] == "outer_timeout":
        raise InfraError("outer timeout hit without a libFuzzer verdict")
    if p["kind"] is not None:
        if p["execs"] < cfg["MIN_EXECS"]:
            rec["run"].update(outcome=f"early_{p['kind']}", artifact=p["artifact"])
            rec["fail_reason"] = f"early_{p['kind']}"
            return rec, 1
        rec["run"].update(ok=True, outcome="ok", late_crash=True, artifact=p["artifact"])
        if p["artifact"]:
            keep = ROOT / "runs" / "late_crashes" / hsha[:16]
            keep.mkdir(parents=True, exist_ok=True)
            src = job / "artifacts" / Path(p["artifact"]).name
            if src.exists():
                shutil.copy(src, keep / src.name)
    else:
        if p["execs"] == 0:
            rec["fail_reason"] = "no_exec"
            return rec, 1
        if p["execs"] < cfg["N_RUN"]:
            raise InfraError(f"time cap hit before N_RUN ({p['execs']} < {cfg['N_RUN']} execs)")
        rec["run"].update(ok=True, outcome="ok")

    # Check 3 — coverage
    final_cov = p["final_cov"] or 0
    if p["kind"] is not None:  # late crash: libFuzzer printed no DONE line; take coverage from a crash-free replay
        final_cov = p["final_cov"] or 0
    r1 = sb(job, 60, "./h", "-runs=0", "first")
    first_cov = last_int(r"INITED\s+cov:\s*(\d+)", r1.stderr) or 0
    in_src = re.search(rf"\b{re.escape(target)}\b", strip_comments(harness_src)) is not None
    covered = target in p["covered"]
    gain = final_cov - rec["coverage"]["empty_cov"]
    mg = min_gain_for(lib, target, cfg)
    rec["coverage"].update(final_cov=final_cov, first_input_cov=first_cov, gain=gain, min_gain=mg,
                           target_in_source=in_src, target_covered=covered)
    reasons = []
    if gain < mg:
        reasons.append("low_gain")
    if not in_src:
        reasons.append("target_not_in_source")
    if not covered:
        reasons.append("target_not_covered")
    if cfg.get("input_sensitivity_check", True) and not final_cov > first_cov:
        reasons.append("input_insensitive")
    if reasons:
        rec["fail_reason"] = ",".join(reasons)
        return rec, 1
    rec["verdict"] = "pass"
    return rec, 0


def job_dir(key: str) -> Path:
    """Scratch dir per gated sample. FORGE_GATE_JOB_ROOT lets a re-gate keep earlier job logs untouched."""
    return Path(os.environ.get("FORGE_GATE_JOB_ROOT", str(ROOT / "runs" / "gate"))) / key[:24]


# ---------------------------------------------------------------- batch (resumable)
def batch(inp: Path, out: Path, jobs: int, cfg: dict) -> int:
    done: set[str] = set()
    if out.exists():
        for line in out.read_text().splitlines():
            try:
                done.add(json.loads(line)["sample_id"])
            except (json.JSONDecodeError, KeyError):
                continue      # a torn last line from a kill is ignored and the sample re-gated
        # drop a torn trailing line so appends stay valid JSONL
        lines = [l for l in out.read_text().splitlines() if l.strip()]
        good = []
        for l in lines:
            try:
                json.loads(l); good.append(l)
            except json.JSONDecodeError:
                pass
        out.write_text("".join(l + "\n" for l in good))
    todo = []
    seen = set()
    for line in inp.read_text().splitlines():
        g = json.loads(line)
        if g["sample_id"] in done or g["sample_id"] in seen:
            continue
        seen.add(g["sample_id"])
        todo.append(g)
    lock = threading.Lock()
    infra = 0

    def one(g: dict) -> None:
        nonlocal infra
        lib, target = g["fn_id"].split(":", 1)
        if not g.get("harness_code"):
            rec = {"sample_id": g["sample_id"], "harness_sha256": None, "fn_id": g["fn_id"],
                   "gate_version": GATE_VERSION, "toolchain_id": toolchain_id(), "machine_id": MACHINE_ID,
                   "build": {"ok": False, "seconds": 0.0, "stderr_tail": ""},
                   "run": {"ok": False, "outcome": "no_exec", "execs": 0, "late_crash": False, "artifact": None},
                   "coverage": {"final_cov": 0, "empty_cov": empty_cov(lib), "first_input_cov": 0, "gain": 0,
                                "target_in_source": False, "target_covered": False, "target_method": "print_coverage"},
                   "verdict": "fail", "fail_reason": "no_harness_extracted"}
        else:
            try:
                rec, _ = check(lib, target, g["harness_code"], cfg, job_dir(g["sample_id"]), g["sample_id"], g["fn_id"])
            except InfraError as e:
                try:  # SPEC E3: retry once (with fewer parallel workers in effect: this retry runs serially under the lock)
                    with lock:
                        rec, _ = check(lib, target, g["harness_code"], cfg, job_dir(g["sample_id"]), g["sample_id"], g["fn_id"])
                except InfraError as e2:
                    print(f"infra error on {g['sample_id']}: {e2}", file=sys.stderr)
                    infra += 1
                    return
        line = json.dumps(rec, sort_keys=True) + "\n"
        with lock:
            with open(out, "a") as f:
                f.write(line)
                f.flush()
                os.fsync(f.fileno())

    with cf.ThreadPoolExecutor(max_workers=max(1, jobs)) as ex:
        list(ex.map(one, todo))
    print(f"batch: {len(todo)} gated, {len(done)} skipped (already in {out.name}), {infra} infra errors", file=sys.stderr)
    return 2 if infra else 0


# ---------------------------------------------------------------- CLI
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="harness-gate")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--lib", required=True)
    c.add_argument("--target", required=True)
    c.add_argument("--harness", required=True)
    c.add_argument("--config")
    b = sub.add_parser("batch")
    b.add_argument("--in", dest="inp", required=True)
    b.add_argument("--out", required=True)
    b.add_argument("--jobs", type=int, default=2)
    b.add_argument("--config")
    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    try:
        if a.cmd == "check":
            src = Path(a.harness).read_text()
            rec, code = check(a.lib, a.target, src, cfg, job_dir(sha256(src + a.lib + a.target)))
            print(json.dumps(rec, sort_keys=True))
            return code
        return batch(Path(a.inp), Path(a.out), a.jobs, cfg)
    except InfraError as e:
        print(f"harness-gate: infrastructure error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
