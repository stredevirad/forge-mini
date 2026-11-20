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


def G(sid, fn, cond, code="int LLVMFuzzerTestOneInput(){return 0;}"):
    return {"sample_id": sid, "fn_id": fn, "condition": cond, "harness_code": code}


def Q(sid, verdict, built=True, gain=0):
    return {"sample_id": sid, "verdict": verdict, "build": {"ok": built}, "coverage": {"gain": gain}}


FNS = [{"fn_id": f"h:f{i}", "split": "heldout"} for i in range(4)] + [{"fn_id": "t:x", "split": "train"}]


def test_metrics_known_answer():
    gen = [G("u0", "h:f0", "untuned"), G("u1", "h:f1", "untuned"), G("u2", "h:f2", "untuned"), G("u3", "h:f3", "untuned"),
           G("f0", "h:f0", "fewshot"), G("f1", "h:f1", "fewshot"), G("f2", "h:f2", "fewshot"), G("f3", "h:f3", "fewshot"),
           G("tx", "t:x", "untuned")]                         # non-held-out: excluded
    gate = [Q("u0", "pass", gain=100), Q("u1", "fail", built=False), Q("u2", "fail", gain=20), Q("u3", "fail", built=False),
            Q("f0", "pass", gain=50), Q("f1", "pass", gain=30), Q("f2", "fail", gain=10), Q("tx", "pass", gain=999)]
    m = evaluate.metrics(gen, gate, functions=FNS)
    u, f = m["untuned"], m["fewshot"]
    assert (u["functions_passing"], u["functions_attempted"]) == (1, 4)
    assert (u["built"], u["harnesses"]) == (2, 4) and u["mean_gain_built"] == 60
    assert (f["functions_passing"], f["functions_attempted"]) == (2, 4)
    assert f["ungated"] == 1 and f["built"] == 3 and f["mean_gain_built"] == 30
    assert u["wilson95"] == pytest.approx(list(wilson_interval(1, 4)))
    md = report.table(m, label="synthetic")
    assert "| untuned | 1 / 4 | 25.0% |" in md and "| fewshot | 2 / 4 | 50.0% |" in md
    assert "Wilson" in md and "no bugs-found claims" in md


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
