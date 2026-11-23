"""M6 dataset builder tests on synthetic stand-in data."""
import json
from pathlib import Path

import pytest

from forge import dataset
from forge.prompts import PROMPT_VERSION, build_messages, prompt_sha256

ROOT = Path(__file__).resolve().parents[2]


def fn(fn_id, split):
    lib, name = fn_id.split(":")
    return {"fn_id": fn_id, "lib": lib, "lib_commit": "0" * 40, "split": split, "name": name,
            "signature": f"int {name}(const char *s)", "header": f"{lib}.h", "header_excerpt": f"int {name}(const char *s);",
            "fuzzable_reason": "c_string", "needs_nul_termination": True}


FNS = [fn("a:f1", "train"), fn("a:f2", "train"), fn("a:f3", "dev"), fn("h:g1", "heldout")]
CODE = "int LLVMFuzzerTestOneInput(const unsigned char *d, unsigned long n) {\n  return 0;\n}\n"


def gen(sid, fn_id, code=CODE, cond="teacher", fns=FNS):
    f = next(x for x in fns if x["fn_id"] == fn_id)
    return {"sample_id": sid, "fn_id": fn_id, "condition": cond, "prompt_version": PROMPT_VERSION,
            "prompt_sha256": prompt_sha256(build_messages(f)), "harness_code": code}


def gate(sid, v="pass"):
    return {"sample_id": sid, "verdict": v}


def test_build_rules():
    g = [gen("s1", "a:f1"),
         gen("s2", "a:f1", code=CODE.replace("  return", "    return")),    # whitespace-only duplicate
         gen("s3", "a:f2", code=CODE + "/* other */\n"),
         gen("s4", "a:f2"),                                                 # gate fail
         gen("s5", "a:f3", code=CODE + "// dev\n"),
         gen("s6", "h:g1", cond="teacher_ref"),                             # held-out: never kept
         gen("s7", "a:f2", code=CODE + "// ungated\n")]
    q = [gate("s1"), gate("s2"), gate("s3"), gate("s4", "fail"), gate("s5"), gate("s6")]
    train, val, st = dataset.build(g, q, FNS)
    assert [e["sample_id"] for e in train] == ["s1", "s3"]
    assert [e["sample_id"] for e in val] == ["s5"]
    assert st["duplicate"] == 1 and st["gate_fail"] == 1 and st["excluded_heldout_or_eval"] == 1 and st["not_gated"] == 1
    dataset.validate(train + val)
    msgs = train[0]["messages"]
    assert [m["role"] for m in msgs] == ["system", "user", "assistant"]
    assert msgs[2]["content"].startswith("```c\n") and msgs[2]["content"].endswith("\n```")


def test_prompt_mismatch_skipped():
    g = [dict(gen("s1", "a:f1"), prompt_sha256="0" * 64)]
    train, val, st = dataset.build(g, [gate("s1")], FNS)
    assert not train and st["prompt_mismatch"] == 1


def test_deterministic():
    g = [gen(f"s{i}", "a:f1", code=CODE + f"// {i % 3}\n") for i in range(9)]
    q = [gate(f"s{i}") for i in range(9)]
    a = dataset.build(g, q, FNS)[0]
    b = dataset.build(list(reversed(g)), q, FNS)[0]
    assert [e["sample_id"] for e in a] == [e["sample_id"] for e in b] and len(a) == 3


def test_same_sample_in_two_files_counted_once():
    g = [gen("s1", "a:f1"), gen("s1", "a:f1")]
    train, val, st = dataset.build(g, [gate("s1")], FNS)
    assert len(train) == 1 and st["gen"] == 1 and st["duplicate_sample_id"] == 1


# ---------------------------------------------------------------- dataset report + thresholds (D-2026-11-23-3)
FNS2 = FNS + [fn("b:k1", "train")]


def _report_case(endpoint="405b"):
    g = [dict(gen("s1", "a:f1"), endpoint=endpoint), dict(gen("s2", "a:f1", code=CODE + "// 2\n"), endpoint=endpoint),
         dict(gen("s3", "a:f2"), endpoint=endpoint), dict(gen("s4", "a:f3", code=CODE + "// dev\n"), endpoint=endpoint),
         dict(gen("s5", "b:k1", code=CODE + "// b\n", fns=FNS2), endpoint=endpoint),
         dict(gen("s6", "h:g1", cond="teacher_ref"), endpoint=endpoint)]             # held-out: not in the report
    q = [gate("s1"), gate("s2"), gate("s3", "fail"), gate("s4"), gate("s5", "fail")]
    train, val, _ = dataset.build(g, q, FNS2)
    return dataset.report(g, q, FNS2, train, val)


def test_report_rows_functions_pass_rate_per_library():
    rep = _report_case()
    a, b, t = rep["libraries"]["a"], rep["libraries"]["b"], rep["total"]
    assert (a["teacher_rows"], a["gated"], a["passed"], a["train_rows"], a["val_rows"]) == (4, 4, 3, 2, 1)
    assert a["pass_rate"] == 0.75 and a["train_fns_covered"] == 1 and a["train_fns_available"] == 2
    assert a["val_fns_covered"] == 1 and a["dev_fns_available"] == 1
    assert (b["passed"], b["pass_rate"], b["train_fns_covered"]) == (0, 0.0, 0)
    assert (rep["train"], rep["val"], t["train_fns_covered"], t["train_fns_available"]) == (2, 1, 1, 3)
    assert rep["source"] == "real" and "h" not in rep["libraries"]
    txt = dataset.format_report(rep)
    assert "| a | 4 | 4 | 3 | 75.0% | 2 | 1 | 1 / 2 | 1 / 1 |" in txt and "train 1 / 3" in txt


def test_thresholds_real_data_refused_while_open_or_below():
    rep = _report_case()
    fails, _ = dataset.check_thresholds(rep, {"min_train_rows": "OPEN", "min_functions_covered": "OPEN"})
    assert fails and "still OPEN" in fails[0]
    fails, _ = dataset.check_thresholds(rep, {"min_train_rows": 3, "min_functions_covered": 1})
    assert fails == ["min_train_rows: 2 < 3"]
    fails, status = dataset.check_thresholds(rep, {"min_train_rows": 2, "min_functions_covered": 1})
    assert not fails and "min_train_rows 2 >= 2" in status


def test_thresholds_plumbing_reported_only_and_mixed_refused():
    rep = _report_case("local-llamacpp")
    assert rep["source"] == "plumbing"
    fails, status = dataset.check_thresholds(rep, {"min_train_rows": "OPEN", "min_functions_covered": "OPEN"})
    assert not fails and "PLUMBING" in status
    rep = dict(_report_case(), source="mixed", endpoints=["405b", "local-llamacpp"])
    assert "mixed" in dataset.check_thresholds(rep, {"min_train_rows": 1, "min_functions_covered": 1})[0][0]


def test_main_refuses_real_rows_while_open_and_writes_nothing(tmp_path, capsys):
    g = [dict(gen("s1", "a:f1"), endpoint="405b")]
    for name, rows in (("gen.jsonl", g), ("gate.jsonl", [gate("s1")]), ("fns.jsonl", FNS)):
        (tmp_path / name).write_text("".join(json.dumps(r) + "\n" for r in rows))
    (tmp_path / "t.yaml").write_text("min_train_rows: OPEN\nmin_functions_covered: OPEN\n")
    args = ["--gen", str(tmp_path / "gen.jsonl"), "--gate", str(tmp_path / "gate.jsonl"), "--functions",
            str(tmp_path / "fns.jsonl"), "--out-dir", str(tmp_path / "out"), "--thresholds", str(tmp_path / "t.yaml")]
    assert dataset.main(args) == 2 and not (tmp_path / "out").exists()
    out = capsys.readouterr()
    assert "Dataset report: teacher data" in out.out and "still OPEN" in out.err
    (tmp_path / "t.yaml").write_text("min_train_rows: 1\nmin_functions_covered: 1\n")
    assert dataset.main(args) == 0 and (tmp_path / "out" / "train.jsonl").exists()
    assert json.loads((tmp_path / "out" / "stats.json").read_text())["source"] == "real"


def test_repo_threshold_config_has_both_keys():
    import yaml
    cfg = yaml.safe_load((ROOT / "config" / "dataset.yaml").read_text())
    assert {"min_train_rows", "min_functions_covered"} <= set(cfg)


# ---------------------------------------------------------------- thresholds DECIDED + fallback inputs (D-2026-11-23-5)
def test_thresholds_decided_and_pinned():
    """Kirito 2026-11-23, before any 405B data: 100 rows / 30 train functions. Never lowered to get past them."""
    import yaml
    cfg = yaml.safe_load((ROOT / "config" / "dataset.yaml").read_text())
    assert cfg["status"] == "DECIDED" and cfg["min_train_rows"] == 100 and cfg["min_functions_covered"] == 30


def test_zero_pass_train_fns_and_threshold_status():
    fns = FNS + [fn("b:k1", "train"), fn("b:k2", "train")]
    g = [gen("s1", "a:f1"), gen("s2", "a:f2"), gen("s3", "a:f2", code=CODE + "// x\n"), gen("s4", "a:f3"),
         gen("s5", "b:k1", fns=fns), gen("s6", "h:g1", cond="teacher_ref")]
    q = [gate("s1"), gate("s2", "fail"), gate("s3", "fail"), gate("s4", "fail"), gate("s5", "fail")]
    # a:f1 passes; a:f2 and b:k1 are train with 0 passes; a:f3 is dev; b:k2 was never attempted; h:g1 held-out
    assert dataset.zero_pass_train_fns(g, q, fns) == ["a:f2", "b:k1"]
    train, val, _ = dataset.build(g, q, fns)
    rep = dataset.report(g, q, fns, train, val)
    st = dataset.threshold_status(rep, {"min_train_rows": 100, "min_functions_covered": 30})
    assert st["values"] == {"min_train_rows": 1, "min_functions_covered": 1} and st["meets_thresholds"] is False
    assert dataset.threshold_status(rep, {"min_train_rows": 1, "min_functions_covered": 1})["meets_thresholds"] is True
    assert dataset.threshold_status(rep, {"min_train_rows": "OPEN", "min_functions_covered": 1})["meets_thresholds"] is None


def test_status_json_written_even_when_refused(tmp_path):
    g = [dict(gen("s1", "a:f1"), endpoint="405b"), dict(gen("s2", "a:f2"), endpoint="405b")]
    for name, rows in (("gen.jsonl", g), ("gate.jsonl", [gate("s1"), gate("s2", "fail")]), ("fns.jsonl", FNS)):
        (tmp_path / name).write_text("".join(json.dumps(r) + "\n" for r in rows))
    rc = dataset.main(["--gen", str(tmp_path / "gen.jsonl"), "--gate", str(tmp_path / "gate.jsonl"), "--functions",
                       str(tmp_path / "fns.jsonl"), "--out-dir", str(tmp_path / "out"),
                       "--status-json", str(tmp_path / "st.json")])          # real config/dataset.yaml: 100 / 30
    st = json.loads((tmp_path / "st.json").read_text())
    assert rc == 2 and not (tmp_path / "out").exists()
    assert st["meets_thresholds"] is False and st["written"] is False and st["zero_pass_train_fns"] == ["a:f2"]
