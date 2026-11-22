"""SPEC E3 changed v1.2: MIN_GAIN(fn) = min(10, ceil(0.5 * instrumented edges of fn)), frozen per function."""
import json
import math
from pathlib import Path

from forge import gate as G

ROOT = Path(__file__).resolve().parents[2]
TABLE = json.loads((ROOT / "config" / "min_gain.json").read_text())


def test_table_frozen_and_complete():
    assert TABLE["status"] == "FROZEN" and TABLE["cap"] == 10
    t = TABLE["functions"]
    recs = [json.loads(l) for l in (ROOT / "data" / "functions.jsonl").read_text().splitlines() if l.strip()]
    assert {r["fn_id"] for r in recs} <= set(t)                          # every split, every library
    for k, v in t.items():
        assert v["min_gain"] == min(10, math.ceil(0.5 * v["edges"])), k


def test_gate_uses_per_function_value_with_cap_fallback():
    cfg = G.load_config()
    assert cfg["MIN_GAIN"] == 10
    for k, v in TABLE["functions"].items():
        lib, fn = k.split(":", 1)
        assert G.min_gain_for(lib, fn, cfg) == v["min_gain"]
    assert G.min_gain_for("cjson", "not_a_function", cfg) == 10        # unknown target -> the v1 floor (cap)


def test_known_answers():
    assert [min(10, math.ceil(0.5 * e)) for e in (0, 1, 2, 3, 14, 19, 20, 21, 171)] == [0, 1, 1, 2, 7, 10, 10, 10, 10]
