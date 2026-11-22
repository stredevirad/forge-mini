"""Read-only soundness audit (Kirito 2026-11-22, item 3). For every gated harness so far: does it define the target
or another symbol the library exports, and what did the gate do with it? Passing harnesses are checked exactly
(compile to an object in the sandbox + llvm-nm); all others by a source-level definition scan."""
import json, re, subprocess, sys, collections
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent   # scripts/ -> repo root
sys.path.insert(0, str(ROOT))
from forge import gate as G

def exported(lib):
    out = subprocess.run(["llvm-nm-23", "--defined-only", "--extern-only", str(ROOT / "third_party/build" / lib / f"lib{lib}.a")],
                         capture_output=True, text=True).stdout
    return {p[2] for p in (l.split() for l in out.splitlines()) if len(p) == 3 and p[1] in "TDBRVWCGS" and not p[2].startswith(("__", ".", "asan.", "sancov."))}
EXP = {}
DEF = re.compile(r"^[ \t]*(?!(?:if|for|while|switch|return|else)\b)([A-Za-z_][\w \t\*]*?)\b([A-Za-z_]\w*)\s*\(([^;{}]*)\)\s*\{", re.M)
def src_defs(code):
    code = G.strip_comments(code or "")
    out = []
    for m in DEF.finditer(code):
        pre, name = m.group(1), m.group(2)
        out.append((name, "static" in pre.split()))
    return out

RUNS = [("fixtures", None, None)]
for d in ["data/dev_harness_v2", "data/m8", "data/m8_harness_v2"]:
    for c in ("untuned", "fewshot"):
        RUNS.append((f"{d}:{c}", f"{d}/gen_{c}.jsonl", f"{d}/gate_{c}.jsonl"))
for c in ("untuned", "fewshot"):
    RUNS.append((f"data/m8_regate_v12:{c}", f"data/m8/gen_{c}.jsonl", f"data/m8_regate_v12/gate_{c}.jsonl"))
for d in ["runs/standin_train", "runs/gen_smoke", "runs/standin_train_harness_v2", "runs/gen_smoke_harness_v2", "runs/batchtest"]:
    RUNS.append((d, f"{d}/gen.jsonl", f"{d}/gate.jsonl"))
for d in ["runs/405b_dryrun", "runs/405b_dryrun_prev"]:
    for c in ("teacher", "teacher_ref"):
        RUNS.append((f"{d}:{c}", f"{d}/gen_{c}.jsonl", f"{d}/gate_{c}.jsonl"))

summary = collections.Counter(); outcomes = collections.Counter(); passing_checked = 0; passing_bad = []
per_run = {}
for label, gp, qp in RUNS:
    if label == "fixtures":
        import yaml
        exp = yaml.safe_load((ROOT / "tests/gate/expected.yaml").read_text())
        items = []
        for lib, target in exp["targets"].items():
            for f in sorted((ROOT / "fixtures" / lib).glob("*.c")):
                items.append(({"sample_id": f"fx-{lib}-{f.stem}", "fn_id": f"{lib}:{target}", "harness_code": f.read_text()},
                              {"verdict": exp["expected"][f.stem], "fail_reason": None if exp["expected"][f.stem] == "pass" else "fixture", "build": {"stderr_tail": ""}}))
    else:
        if not (ROOT / gp).exists() or not (ROOT / qp).exists():
            continue
        gen = {json.loads(l)["sample_id"]: json.loads(l) for l in open(ROOT / gp)}
        items = [(gen[q["sample_id"]], q) for q in (json.loads(l) for l in open(ROOT / qp)) if q["sample_id"] in gen]
    n = bad = 0
    for g, q in items:
        lib, target = g["fn_id"].split(":", 1)
        if lib not in EXP: EXP[lib] = exported(lib)
        code = g.get("harness_code")
        if not code: continue
        n += 1
        defs = [(nm, st) for nm, st in src_defs(code) if nm in EXP[lib]]
        if defs:
            bad += 1
            kind = "defines TARGET" if any(nm == target for nm, _ in defs) else "defines other lib symbol"
            tail = q["build"].get("stderr_tail", "") if isinstance(q.get("build"), dict) else ""
            how = ("PASS" if q["verdict"] == "pass" else
                   "link: duplicate symbol" if "duplicate symbol" in tail else
                   "compile: static/conflicting decl" if re.search(r"static declaration|conflicting types|redefinition", tail) else
                   (q.get("fail_reason") or "?").split(",")[0] if not (q.get("fail_reason") or "").startswith("build") else "build: other error")
            outcomes[(kind, how)] += 1
        if q["verdict"] == "pass":   # exact check: compile in the sandbox, list defined extern symbols
            job = ROOT / "runs" / "audit_symbols" / g["sample_id"][:24]
            job.mkdir(parents=True, exist_ok=True)
            (job / "harness.c").write_text(code)
            r = G.sb(job, 90, "/bin/sh", "-c", f"{G.CC} {' '.join(G.HF)} -I/deps/{lib}/include -c harness.c -o harness.o && "
                     "llvm-nm --defined-only --extern-only harness.o")
            syms = {p[2] for p in (l.split() for l in r.stdout.splitlines()) if len(p) == 3}
            passing_checked += 1
            hit = syms & EXP[lib]
            if hit or r.returncode != 0:
                passing_bad.append((label, g["fn_id"], sorted(hit), r.returncode))
    per_run[label] = (n, bad)
for k, v in per_run.items(): print(f"{k:38s} harnesses {v[0]:4d} | define target/lib symbol (source scan) {v[1]:3d}")
print("\noutcomes of harnesses that define target/lib symbols:")
for (kind, how), v in sorted(outcomes.items()): print(f"  {kind:26s} -> {how:36s} {v}")
print(f"\npassing harnesses checked exactly (sandbox compile + nm): {passing_checked}; defining a library symbol: {len(passing_bad)}", passing_bad[:5])
