"""M7 eval tests on synthetic data with known answers (+ one tiny real campaign run on a fixture)."""
import json
import math
from pathlib import Path

import pytest

from forge import evaluate, report
from forge.wilson import wilson_interval

ROOT = Path(__file__).resolve().parents[2]


def bisect_bound(k, n, z, lower):
    """Independent check: Wilson bounds are the roots of (p - k/n)^2 = z^2 p (1-p) / n."""
    phat = k / n
    f = lambda p: (p - phat) ** 2 - z * z * p * (1 - p) / n
    lo, hi = (0.0, phat) if lower else (phat, 1.0)
    if lower and k == 0:
        return 0.0
    if not lower and k == n:
        return 1.0
    for _ in range(200):
        mid = (lo + hi) / 2
        if (f(mid) > 0) == lower:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


@pytest.mark.parametrize("k,n,ref", [
    (14, 40, (0.2213, 0.5049)),      # MASTER M7 example
    (0, 10, (0.0, 0.2775)),
    (10, 10, (0.7225, 1.0)),
    (1, 15, (0.0119, 0.2982)),
    (7, 15, (0.2481, 0.6988)),
])
def test_wilson_reference(k, n, ref):
    lo, hi = wilson_interval(k, n)
    assert lo == pytest.approx(ref[0], abs=1e-4) and hi == pytest.approx(ref[1], abs=1e-4)
    z = 1.959963984540054
    assert lo == pytest.approx(bisect_bound(k, n, z, True), abs=1e-9)
    assert hi == pytest.approx(bisect_bound(k, n, z, False), abs=1e-9)


def test_wilson_edges():
    assert wilson_interval(0, 0) == (0.0, 1.0)
    with pytest.raises(ValueError):
        wilson_interval(5, 4)


def G(sid, fn, cond, code="int LLVMFuzzerTestOneInput(){return 0;}", temp=0.0, idx=0):
    return {"sample_id": sid, "fn_id": fn, "condition": cond, "harness_code": code, "temperature": temp, "sample_idx": idx}


def Q(sid, verdict, built=True, gain=0):
    return {"sample_id": sid, "verdict": verdict, "build": {"ok": built}, "coverage": {"gain": gain}}


FNS = [{"fn_id": f"h:f{i}", "split": "heldout"} for i in range(4)] + [{"fn_id": "t:x", "split": "train"}]


def protocol_rows(cond, spec):
    """spec: {fn: [(verdict|None, built, gain) for sample_idx 0..5]}; idx 0 is greedy (T=0), 1..5 are T=0.8.
    verdict None = no gate row (ungated)."""
    gen, gate = [], []
    for fn, rows in spec.items():
        for idx, (verdict, built, gain) in enumerate(rows):
            sid = f"{cond}-{fn}-{idx}"
            gen.append(G(sid, fn, cond, temp=0.0 if idx == 0 else 0.8, idx=idx))
            if verdict is not None:
                gate.append(Q(sid, verdict, built, gain))
    return gen, gate


P, F, N = "pass", "fail", None
UNTUNED = {   # greedy 1/4; sampled passes f0 3 + f1 1 = 4/20; >=1 pass: f0, f1
    "h:f0": [(P, True, 100)] + [(P, True, 50)] * 3 + [(F, True, 10)] * 2,
    "h:f1": [(F, False, 0), (P, True, 40)] + [(F, False, 0)] * 4,
    "h:f2": [(F, True, 0)] * 6,
    "h:f3": [(F, False, 0)] * 6,
}
FEWSHOT = {   # greedy 2/4 (f3 greedy ungated); sampled 5 + 2 = 7/20; >=1 pass: f0, f1; 2 ungated
    "h:f0": [(P, True, 30)] * 6,
    "h:f1": [(P, True, 30)] * 3 + [(F, True, 5)] * 3,
    "h:f2": [(F, True, 5)] * 6,
    "h:f3": [(N, False, 0), (N, False, 0)] + [(F, False, 0)] * 4,
}


def known_answer_data():
    gu, qu = protocol_rows("untuned", UNTUNED)
    gf, qf = protocol_rows("fewshot", FEWSHOT)
    gx = [G("tx", "t:x", "untuned")]               # non-held-out: excluded
    qx = [Q("tx", "pass", gain=999)]
    return gu + gf + gx, qu + qf + qx


def test_metrics_known_answer_v11():
    gen, gate = known_answer_data()
    m = evaluate.metrics(gen, gate, functions=FNS)
    u, f = m["untuned"], m["fewshot"]
    # primary: greedy working-harness rate + Wilson CI
    assert (u["greedy"]["passing"], u["greedy"]["functions"]) == (1, 4) and u["greedy"]["rate"] == 0.25
    assert (f["greedy"]["passing"], f["greedy"]["functions"]) == (2, 4) and f["greedy"]["rate"] == 0.5
    assert u["greedy"]["wilson95"] == pytest.approx(list(wilson_interval(1, 4)))
    assert f["greedy"]["wilson95"] == pytest.approx([0.1500, 0.8500], abs=1e-4)     # Wilson 2/4 reference
    # sampled mean pass rate (pooled over T=0.8 harnesses)
    assert (u["sampled"]["passing"], u["sampled"]["harnesses"]) == (4, 20) and u["sampled"]["mean_pass_rate"] == 0.2
    assert (f["sampled"]["passing"], f["sampled"]["harnesses"]) == (7, 20) and f["sampled"]["mean_pass_rate"] == 0.35
    assert u["sampled"]["balanced"] and f["sampled"]["balanced"]
    # functions with >= 1 passing harness (any sample)
    assert u["functions_any_pass"] == 2 and f["functions_any_pass"] == 2
    assert u["functions_attempted"] == f["functions_attempted"] == 4
    # secondary: compile rate and mean gain over all harnesses that build; ungated never dropped
    assert (u["built"], u["harnesses"], u["ungated"]) == (13, 24, 0)
    assert u["mean_gain_built"] == pytest.approx(310 / 13)
    assert (f["built"], f["harnesses"], f["ungated"]) == (18, 24, 2)
    assert f["mean_gain_built"] == pytest.approx(17.5)
    md = report.table(m, label="synthetic")
    assert "| untuned | 1 / 4 | 25.0% | 4.6%\u201369.9% | 4 / 20 (20.0%) | 2 / 4 | 13 / 24 (54%) | 23.8 |" in md
    assert "| fewshot | 2 / 4 | 50.0% | 15.0%\u201385.0% | 7 / 20 (35.0%) | 2 / 4 | 18 / 24 (75%) | 17.5 |" in md
    assert "fewshot: 2 harness(es) not gated" in md and "untuned: " not in md.split("**Warnings:**")[1]
    assert "Wilson" in md and "no bugs-found claims" in md and "1 greedy sample (T=0) + 5 samples at T=0.8" in md


def test_metrics_input_order_and_duplicates():
    gen, gate = known_answer_data()
    a = evaluate.metrics(gen, gate, functions=FNS)
    b = evaluate.metrics(list(reversed(gen)) + gen[:5], list(reversed(gate)), functions=FNS)  # dup rows counted once
    assert a == b


def test_metrics_unbalanced_sampled_is_pooled():
    gen = [G("a0", "h:f0", "tuned"), G("b0", "h:f1", "tuned")]
    gen += [G(f"a{i}", "h:f0", "tuned", temp=0.8, idx=i) for i in range(1, 6)]     # 5 sampled, 1 passes
    gen += [G(f"b{i}", "h:f1", "tuned", temp=0.8, idx=i) for i in range(1, 4)]     # 3 sampled, 3 pass
    gate = [Q(r["sample_id"], "fail") for r in gen]
    for sid in ("a1", "b1", "b2", "b3"):
        gate.append(Q(sid, "pass"))
    gate = list({r["sample_id"]: r for r in gate}.values())   # last verdict wins per sample_id
    m = evaluate.metrics(gen, gate, functions=FNS)["tuned"]
    s = m["sampled"]
    assert (s["passing"], s["harnesses"]) == (4, 8) and s["mean_pass_rate"] == 0.5   # pooled, not (0.2 + 1.0) / 2
    assert not s["balanced"] and (s["per_function_min"], s["per_function_max"]) == (3, 5)
    assert m["greedy"]["passing"] == 0 and m["functions_any_pass"] == 2
    assert "unequal T=0.8 samples per function (3\u20135)" in report.table({"tuned": m})


def test_metrics_greedy_only_and_missing_greedy():
    m = evaluate.metrics([G("g0", "h:f0", "untuned"), G("s1", "h:f1", "untuned", temp=0.8, idx=1)],
                         [Q("g0", "pass"), Q("s1", "pass")], functions=FNS)["untuned"]
    assert m["greedy"]["functions"] == 1 and m["greedy"]["functions_without_greedy"] == 1
    assert m["functions_any_pass"] == 2 and m["functions_attempted"] == 2
    only = evaluate.metrics([G("g0", "h:f0", "untuned")], [Q("g0", "pass")], functions=FNS)["untuned"]
    assert only["sampled"]["mean_pass_rate"] is None and only["sampled"]["harnesses"] == 0
    md = report.table({"untuned": only})
    assert "| untuned | 1 / 1 | 100.0% |" in md and "| \u2014 | 1 / 1 |" in md


def test_metrics_two_greedy_samples_rejected():
    gen = [G("g0", "h:f0", "untuned"), G("g0b", "h:f0", "untuned")]   # e.g. two model runs mixed in one condition
    with pytest.raises(ValueError, match="two different greedy samples"):
        evaluate.metrics(gen, [], functions=FNS)


def test_summarize_campaign():
    rows = [{"condition": "untuned", "final_cov": c, "ok": True} for c in (10, 20, 30)] + \
           [{"condition": "fewshot", "final_cov": 5, "ok": True}, {"condition": "fewshot", "ok": False}]
    s = evaluate.summarize_campaign(rows)
    assert s["untuned"] == {"runs": 3, "mean_cov": 20, "min_cov": 10, "max_cov": 30}
    assert s["fewshot"]["runs"] == 1


def test_review_sheet_fixed_seed():
    gen = [G(f"s{i:02d}", f"h:f{i % 4}", "untuned", code=f"// {i}\nint x;") for i in range(25)]
    a = report.review_sheet(gen, [], per_condition=10, seed=1)
    b = report.review_sheet(list(reversed(gen)), [], per_condition=10, seed=1)
    assert a == b and a.count("<details>") == 10
    assert "| args | nul | cleanup |" in a


def test_campaign_tiny_real(tmp_path):
    """One passing fixture, 2 runs x 2 s, resumable (no duplicate rows on rerun)."""
    src = (ROOT / "fixtures" / "cjson" / "good.c").read_text()
    gen = [{"sample_id": "a" * 64, "fn_id": "cjson:cJSON_Parse", "condition": "untuned", "harness_code": src}]
    gate = [{"sample_id": "a" * 64, "verdict": "pass"}]
    out = tmp_path / "campaign.jsonl"
    s = evaluate.campaign(gen, gate, out, runs=2, seconds=2, jobs=2)
    assert s["untuned"]["runs"] == 2 and s["untuned"]["min_cov"] > 0
    evaluate.campaign(gen, gate, out, runs=2, seconds=2, jobs=2)
    assert len(out.read_text().splitlines()) == 2


def test_defined_functions_not_calls():
    code = ("static int h(void *u) { return 0; }\nint cJSON_Parse(const char *v) {\n return 0; }\n"
            "int LLVMFuzzerTestOneInput(const uint8_t *d, size_t n) {\n  if (cJSON_Parse(x)) {\n  }\n"
            "  while (f(y)) { }\n  return 0;\n}\n// int commented(void) {\n")
    assert evaluate.defined_functions(code) == {"h", "cJSON_Parse", "LLVMFuzzerTestOneInput"}


def test_final_eval_defines_category(monkeypatch):
    import importlib.util
    spec = importlib.util.spec_from_file_location("compare_runs", ROOT / "scripts" / "compare_runs.py")
    cr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cr)
    monkeypatch.setattr(cr, "exports", lambda lib: frozenset({"lib_other"}))
    row = lambda raw: {"fn_id": "h:tgt", "raw_text": raw, "harness_code": None}
    nh = {"verdict": "fail", "fail_reason": "no_harness_extracted"}
    assert cr.stage({"verdict": "fail", "fail_reason": "defines_library_symbol"}) == cr.DEFINES
    assert cr.stage(nh, row("```c\nint tgt(int x) {\n return x; }\n```")) == cr.DEFINES          # defines the target
    assert cr.stage(nh, row("```c\nvoid lib_other(void) {\n}\n```")) == cr.DEFINES              # another lib symbol
    assert cr.stage(nh, row("```c\nint main(void) {\n if (tgt(1)) {\n }\n}\n```")) == "no harness"   # only calls it
    assert cr.STAGES[0] == cr.DEFINES


def test_campaign_interleaves_conditions(tmp_path, monkeypatch):
    """D-2026-11-23-1: every first run before any second run; within a run ordered by sample_id, not by condition."""
    calls = []
    monkeypatch.setattr(evaluate, "_campaign_one",
                        lambda g, q, run_idx, s, cfg: calls.append((run_idx, g["sample_id"])) or
                        {"ok": True, "final_cov": 1, "execs": 1, "crashed": False, "artifacts": 0})
    gen = [{"sample_id": sid, "fn_id": "cjson:cJSON_Parse", "condition": c, "harness_code": "x"}
           for c, sid in (("untuned", "c1"), ("untuned", "a1"), ("tuned", "b1"), ("tuned", "d1"))]
    gate = [{"sample_id": g["sample_id"], "verdict": "pass"} for g in gen]
    evaluate.campaign(gen, gate, tmp_path / "c.jsonl", runs=2, seconds=1, jobs=1)
    assert calls == [(0, "a1"), (0, "b1"), (0, "c1"), (0, "d1"), (1, "a1"), (1, "b1"), (1, "c1"), (1, "d1")]
