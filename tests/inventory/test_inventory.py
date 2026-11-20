"""M3 inventory tests: classifier rules on synthetic signatures + properties of data/functions.jsonl."""
import json
from pathlib import Path

import pytest

from forge.inventory import Param, classify, load_cfg, build_records, validate

ROOT = Path(__file__).resolve().parents[2]


def P(*types):
    return tuple(Param(t, f"a{i}") for i, t in enumerate(types))


@pytest.mark.parametrize("params,expected", [
    (P("const char *", "size_t"), ("buffer+length", False)),
    (P("const unsigned char *", "int"), ("buffer+length", False)),
    (P("const uint8_t *", "size_t"), ("buffer+length", False)),
    (P("struct x *", "const void *", "size_t", "int"), ("buffer+length", False)),
    (P("const char *"), ("c_string", True)),
    (P("char const *", "int *"), ("c_string", True)),
    (P("char *", "int"), (None, False)),          # output buffer, not input
    (P("int", "double"), (None, False)),
    (P("struct x *"), (None, False)),
])
def test_classify(params, expected):
    assert classify(params, "f", [], []) == expected


def test_classify_context():
    assert classify(P("cmp_ctx_t *", "int8_t *"), "cmp_read_char", ["cmp_ctx_t"], ["cmp_read_"]) == ("other", False)
    assert classify(P("cmp_ctx_t *", "int8_t"), "cmp_write_s8", ["cmp_ctx_t"], ["cmp_read_"]) == (None, False)


@pytest.fixture(scope="module")
def records():
    path = ROOT / "data" / "functions.jsonl"
    if not path.exists():
        pytest.skip("run `make inventory` first")
    return [json.loads(l) for l in path.read_text().splitlines()]


def test_schema_and_unique(records):
    validate(records)


def test_splits(records):
    inv, libs = load_cfg()
    training = {e["name"] for e in libs["training"]}
    heldout = {e["name"] for e in libs["heldout"]}
    for r in records:
        if r["lib"] in training:
            assert r["split"] in ("train", "dev")
        else:
            assert r["lib"] in heldout and r["split"] == "heldout"
    for lib in training:
        assert any(r["lib"] == lib and r["split"] == "dev" for r in records), lib


def test_deterministic(records):
    inv, libs = load_cfg()
    again, _ = build_records(inv, libs)
    assert [r["fn_id"] + r["split"] for r in again] == [r["fn_id"] + r["split"] for r in records]


def test_heldout_balance(records):
    n_csv = sum(1 for r in records if r["lib"] == "libcsv")
    n_cmp = sum(1 for r in records if r["lib"] == "cmp")
    assert n_cmp <= 25 and n_cmp <= 2 * n_csv
    assert n_csv >= 1


def test_frozen_cmp_sample(records):
    """The sample recorded in DECISIONS.md must match the data (frozen)."""
    frozen = ROOT / "config" / "heldout_sample.json"
    if not frozen.exists():
        pytest.skip("sample not frozen yet")
    want = json.loads(frozen.read_text())
    for lib, names in want.items():
        got = sorted(r["name"] for r in records if r["lib"] == lib)
        assert got == sorted(names)


def test_pre_m3b_split_frozen(records):
    """Kirito 2026-11-20: M3b must not change any existing train/dev/heldout assignment."""
    frozen = json.loads((ROOT / "config" / "split_frozen_m3.json").read_text())
    got = {r["fn_id"]: r["split"] for r in records}
    for fn_id, split in frozen.items():
        assert got.get(fn_id) == split, fn_id


def test_training_pool_goal(records):
    assert sum(1 for r in records if r["split"] in ("train", "dev")) >= 80


def test_canonical_fallback_only_when_enabled():
    p = (Param("const Bytef *", "b", "const unsigned char *"), Param("uInt", "n", "unsigned int"))
    assert classify(p, "f", [], [], canonical=False) == (None, False)
    assert classify(p, "f", [], [], canonical=True) == ("buffer+length", False)
