"""Final eval refuses unless all four conditions are gated with the same, current gate version (D-2026-11-22-9);
the dev rehearsal and the campaign checks (D-2026-11-23-1)."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from forge import final_eval as FE
from forge.gate import GATE_VERSION
from forge.prompts import PROMPT_VERSION

ROOT = Path(__file__).resolve().parents[2]
FNS = [{"fn_id": f"h:f{i}", "split": "heldout"} for i in range(2)] + [{"fn_id": "t:x", "split": "train"}]


def run(cond, gv=GATE_VERSION, pv=PROMPT_VERSION, gate_all=True, fns=("h:f0", "h:f1")):
    gen, gate = [], []
    for fn in fns:
        for idx in range(2):
            sid = f"{cond}-{fn}-{idx}"
            gen.append({"sample_id": sid, "fn_id": fn, "condition": cond, "prompt_version": pv,
                        "temperature": 0.0 if idx == 0 else 0.8, "sample_idx": idx, "harness_code": "x", "raw_text": "x"})
            if gate_all or idx == 0:
                gate.append({"sample_id": sid, "fn_id": fn, "gate_version": gv, "toolchain_id": "clang-23.1.6",
                             "verdict": "pass" if idx == 0 else "fail", "fail_reason": None if idx == 0 else "build_error",
                             "build": {"ok": idx == 0, "stderr_tail": ""}, "coverage": {"gain": 5}})
    return gen, gate


def all_runs(**over):
    runs = {c: run(c) for c in FE.CONDITIONS}
    runs.update(over)
    return runs


def test_accepts_same_current_gate_version_and_records_it():
    info = FE.check(all_runs(), FNS)
    assert info["gate_version"] == GATE_VERSION == "3" and info["prompt_version"] == PROMPT_VERSION


@pytest.mark.parametrize("over,msg", [
    ({"tuned": run("tuned", gv="2")}, "must be gated with gate v3"),             # one condition on an older gate
    ({"teacher_ref": run("teacher_ref", gv="2"), "tuned": run("tuned", gv="2")}, "must be gated with gate v3"),
    ({"fewshot": run("fewshot", gate_all=False)}, "not gated"),
    ({"untuned": run("untuned", pv="harness_v1")}, "prompt_version"),
    ({"tuned": run("tuned", fns=("h:f0",))}, "covers 1 of 2"),
    ({"untuned": run("untuned", fns=("h:f0", "t:x"))}, "not held-out"),
])
def test_refusals(over, msg):
    with pytest.raises(FE.Refused, match=msg):
        FE.check(all_runs(**over), FNS)


def test_all_old_version_also_refused():
    runs = {c: run(c, gv="2") for c in FE.CONDITIONS}
    with pytest.raises(FE.Refused, match="gate v3"):
        FE.check(runs, FNS)


def test_missing_condition_refused():
    runs = all_runs()
    runs.pop("teacher_ref")
    with pytest.raises(FE.Refused, match="exactly the four"):
        FE.check(runs, FNS)


def test_cli_requires_final_eval_flag(tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "FORGE_FINAL_EVAL"}
    r = subprocess.run([sys.executable, "-m", "forge.final_eval", "--out", str(tmp_path), "--cond", "untuned", "a", "b"],
                       cwd=ROOT, env=env, capture_output=True, text=True)
    assert r.returncode == 2 and "final eval only" in r.stderr


def test_cli_end_to_end(tmp_path):
    fns = tmp_path / "functions.jsonl"
    fns.write_text("".join(json.dumps(f) + "\n" for f in FNS))
    args = []
    for c in FE.CONDITIONS:
        gen, gate = run(c)
        (tmp_path / f"gen_{c}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in gen))
        (tmp_path / f"gate_{c}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in gate))
        args += ["--cond", c, str(tmp_path / f"gen_{c}.jsonl"), str(tmp_path / f"gate_{c}.jsonl")]
    env = dict(os.environ, FORGE_FINAL_EVAL="1")
    r = subprocess.run([sys.executable, "-m", "forge.final_eval", "--out", str(tmp_path / "out"), "--functions", str(fns),
                        *args], cwd=ROOT, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    m = json.loads((tmp_path / "out" / "final_metrics.json").read_text())
    assert m["gate_version"] == GATE_VERSION and set(m["conditions"]) == set(FE.CONDITIONS)
    md = (tmp_path / "out" / "results.md").read_text()
    assert f"gate v{GATE_VERSION}" in md and "First failing gate stage" in md and "Fuzz campaign: not run" in md


# ---------------------------------------------------------------- dev rehearsal (D-2026-11-23-1)
DEV_FNS = FNS + [{"fn_id": f"d:f{i}", "split": "dev"} for i in range(2)]


def test_dev_rehearsal_checks_dev_functions_and_refuses_heldout_rows():
    runs = {c: run(c, fns=("d:f0", "d:f1")) for c in FE.CONDITIONS}
    assert FE.check(runs, DEV_FNS, split="dev")["split"] == "dev"
    runs["tuned"] = run("tuned", fns=("d:f0", "h:f0"))
    with pytest.raises(FE.Refused, match="not dev functions"):
        FE.check(runs, DEV_FNS, split="dev")
    with pytest.raises(FE.Refused, match="not held-out"):        # and dev rows are refused on held-out
        FE.check({c: run(c, fns=("d:f0", "d:f1")) for c in FE.CONDITIONS}, DEV_FNS)


# ---------------------------------------------------------------- campaign checks
def camp_rows(runs, n_runs=3, seconds=300, machine="laptop-125h", skip=0):
    rows = []
    for c, (gen, gate) in runs.items():
        q = {g["sample_id"]: g for g in gate}
        for r in gen:
            if q[r["sample_id"]]["verdict"] == "pass":
                rows += [{"sample_id": r["sample_id"], "fn_id": r["fn_id"], "condition": c, "run": i, "seconds": seconds,
                          "machine_id": machine, "ok": True, "final_cov": 10 + i, "execs": 5, "crashed": i == 2,
                          "artifacts": 0} for i in range(n_runs)]
    return rows[skip:]


def test_campaign_complete_same_machine():
    runs = all_runs()
    c = FE.check_campaign(runs, camp_rows(runs), 3, 300)
    assert c["machine_id"] == "laptop-125h" and c["conditions"]["tuned"]["harnesses"] == 2
    assert c["conditions"]["tuned"] == {"harnesses": 2, "runs": 6, "runs_ok": 6, "build_failed": 0,
                                            "runs_with_crash": 2, "mean_cov": 11.0, "min_cov": 10, "max_cov": 12}
    assert "| tuned | 2 | 6 | 11.0 | 10–12 | 2 |" in FE.campaign_table(c)


def test_campaign_refusals():
    runs = all_runs()
    with pytest.raises(FE.Refused, match="campaign incomplete: 1 of 24"):
        FE.check_campaign(runs, camp_rows(runs, skip=1), 3, 300)
    rows = camp_rows(runs)
    rows[0] = dict(rows[0], machine_id="gpu-pc")
    with pytest.raises(FE.Refused, match="several machines"):
        FE.check_campaign(runs, rows, 3, 300)
    with pytest.raises(FE.Refused, match="every run must be 300 s"):
        FE.check_campaign(runs, camp_rows(runs, seconds=10), 3, 300)
    rows = camp_rows(runs) + [dict(camp_rows(runs)[0], sample_id="tuned-h:f0-1")]   # a failing harness
    with pytest.raises(FE.Refused, match="not a passing harness"):
        FE.check_campaign(runs, rows, 3, 300)


def _write_runs(tmp_path, runs, fns):
    (tmp_path / "functions.jsonl").write_text("".join(json.dumps(f) + "\n" for f in fns))
    args = []
    for c, (gen, gate) in runs.items():
        (tmp_path / f"gen_{c}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in gen))
        (tmp_path / f"gate_{c}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in gate))
        args += ["--cond", c, str(tmp_path / f"gen_{c}.jsonl"), str(tmp_path / f"gate_{c}.jsonl")]
    return args + ["--functions", str(tmp_path / "functions.jsonl")]


def test_cli_dev_rehearsal_needs_no_flag_and_writes_results_md(tmp_path):
    runs = {c: run(c, fns=("d:f0", "d:f1")) for c in FE.CONDITIONS}
    args = _write_runs(tmp_path, runs, DEV_FNS)
    (tmp_path / "camp.jsonl").write_text("".join(json.dumps(r) + "\n" for r in camp_rows(runs, 1, 10)))
    env = {k: v for k, v in os.environ.items() if k != "FORGE_FINAL_EVAL"}
    r = subprocess.run([sys.executable, "-m", "forge.final_eval", "--out", str(tmp_path / "out"), "--split", "dev", *args,
                        "--campaign", str(tmp_path / "camp.jsonl"), "--campaign-runs", "1", "--campaign-seconds", "10"],
                       cwd=ROOT, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    md = (tmp_path / "out" / "results.md").read_text()
    assert "REHEARSAL" in md and "NOT results" in md and "Fuzz campaign (SPEC E6)" in md
    m = json.loads((tmp_path / "out" / "final_metrics.json").read_text())
    assert m["rehearsal"] is True and m["split"] == "dev" and m["campaign"]["runs_per_harness"] == 1


def test_cli_heldout_campaign_must_be_spec(tmp_path):
    runs = all_runs()
    args = _write_runs(tmp_path, runs, FNS)
    (tmp_path / "camp.jsonl").write_text("".join(json.dumps(r) + "\n" for r in camp_rows(runs, 1, 10)))
    r = subprocess.run([sys.executable, "-m", "forge.final_eval", "--out", str(tmp_path / "out"), *args, "--campaign",
                        str(tmp_path / "camp.jsonl"), "--campaign-runs", "1", "--campaign-seconds", "10"],
                       cwd=ROOT, env=dict(os.environ, FORGE_FINAL_EVAL="1"), capture_output=True, text=True)
    assert r.returncode == 2 and "3 × 300 s" in r.stderr and not (tmp_path / "out").exists()
