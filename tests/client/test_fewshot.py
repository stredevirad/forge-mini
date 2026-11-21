"""M8 few-shot examples: training-library good.c fixtures only, frozen, and wired into the `fewshot` condition."""
import json
from pathlib import Path

import pytest

from forge import client, fewshot
from forge.prompts import build_messages, prompt_sha256

ROOT = Path(__file__).resolve().parents[2]
FUNCS = ROOT / "data" / "functions.jsonl"
SAMPLING = {"base_seed": 1, "teacher": {"samples_per_fn": 1, "temperature": 0.8, "top_p": 0.95, "max_tokens": 64},
            "eval": {"greedy": {"samples_per_fn": 1, "temperature": 0.0, "top_p": 1.0, "max_tokens": 64},
                     "sampled": {"samples_per_fn": 5, "temperature": 0.8, "top_p": 0.95, "max_tokens": 64}}}


def records():
    if not FUNCS.exists():
        pytest.skip("data/functions.jsonl missing (run make inventory)")
    return [json.loads(l) for l in FUNCS.read_text().splitlines() if l.strip()]


def test_examples_frozen_and_training_only():
    recs = records()
    built = fewshot.build(recs)
    committed = json.loads((ROOT / "prompts" / "fewshot_v1" / "examples.json").read_text())
    assert committed == built and len(built) == 3          # MASTER M8: 2-3 examples
    held = [r for r in recs if r["split"] == "heldout"]
    for ex in committed:
        lib = ex["fn_id"].split(":")[0]
        assert lib in fewshot.training_libs() and lib not in {r["lib"] for r in held}
        assert ex["fixture"] == f"fixtures/{lib}/good.c"
        assert ex["assistant"] == "```c\n" + (ROOT / ex["fixture"]).read_text().rstrip("\n") + "\n```"
        text = ex["user"] + ex["assistant"]
        assert not any(r["name"] in text or r["header"] in text for r in held)   # nothing held-out leaks in


def test_fewshot_plan_messages():
    recs = records()
    held = next(r for r in recs if r["split"] == "heldout")
    exs = fewshot.load()
    fs = client.plan([held], "fewshot", SAMPLING, {"model_id": "m"}, None, exs)
    un = client.plan([held], "untuned", SAMPLING, {"model_id": "m"}, None)
    m = fs[0]["messages"]
    assert [x["role"] for x in m] == ["system"] + ["user", "assistant"] * len(exs) + ["user"]
    assert m[-1] == un[0]["messages"][-1] and m[0] == un[0]["messages"][0]     # same task text as untuned
    assert fs[0]["prompt_sha256"] == prompt_sha256(build_messages(held, fewshot=exs)) != un[0]["prompt_sha256"]
    assert [j["params"] for j in fs] == [j["params"] for j in un]               # identical sampling
    with pytest.raises(ValueError):
        client.plan([held], "untuned", SAMPLING, {"model_id": "m"}, None, exs)
    with pytest.raises(ValueError):
        client.plan([held], "fewshot", SAMPLING, {"model_id": "m"}, None)


def test_load_refuses_heldout_example(tmp_path, monkeypatch):
    bad = [{"fn_id": "libcsv:csv_parse", "fixture": "fixtures/libcsv/good.c", "user": "u", "assistant": "a"}]
    (tmp_path / "examples.json").write_text(json.dumps(bad))
    monkeypatch.setattr(fewshot, "DIR", tmp_path)
    with pytest.raises(PermissionError):
        fewshot.load()


def test_build_refuses_non_good_fixture(tmp_path, monkeypatch):
    recs = records()
    (tmp_path / "manifest.yaml").write_text('examples:\n  - {fn_id: "cjson:cJSON_Parse", fixture: fixtures/cjson/crash.c}\n')
    monkeypatch.setattr(fewshot, "DIR", tmp_path)
    with pytest.raises(ValueError):
        fewshot.build(recs)
