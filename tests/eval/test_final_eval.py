"""Final eval refuses unless all four conditions are gated with the same, current gate version (D-2026-11-22-9)."""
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
    md = (tmp_path / "out" / "final_results.md").read_text()
    assert f"gate v{GATE_VERSION}" in md and "First failing gate stage" in md
