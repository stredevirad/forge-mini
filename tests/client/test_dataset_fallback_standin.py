"""The 405B-day dataset fallback (D-2026-11-23-5) end to end with the local STAND-IN teacher: a 2-function teacher run
(4 samples at T=0.8 each) is far under 100 rows / 30 functions, so dataset_fallback.sh must run exactly one extra pass
(sample_idx 4-7 only for the functions with 0 passing harnesses), gate it, rebuild the dataset, then stop and report
(exit 4). A rerun must not start a second pass. The thresholds (config/dataset.yaml) and the gate are the real ones.
Skipped when the stand-in model or llama-server is missing, or a model server is already running (never disturbs it)."""
import json
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PY = str(ROOT / ".venv" / "bin" / "python")
FNS = ["cjson:cJSON_CreateRaw", "inih:ini_parse_string_length"]   # stand-in failed both at build in the v2 stand-in run
MODEL = ROOT / "models" / "Qwen2.5-Coder-1.5B-Instruct-GGUF" / "qwen2.5-coder-1.5b-instruct-q4_k_m.gguf"


@pytest.fixture(scope="module")
def standin():
    if not MODEL.exists() or not (ROOT / "third_party/llama.cpp/build/bin/llama-server").exists():
        pytest.skip("stand-in model or llama-server not available")
    if subprocess.run(["systemctl", "--user", "is-active", "--quiet", "forge-llama-server"]).returncode == 0:
        pytest.skip("a model server is already running; not disturbing it")
    subprocess.run(["bash", "scripts/serve_local.sh", "start"], cwd=ROOT, check=True, capture_output=True, timeout=180)
    yield
    subprocess.run(["bash", "scripts/serve_local.sh", "stop"], cwd=ROOT, capture_output=True, timeout=60)


def rows(p):
    return [json.loads(l) for l in Path(p).read_text().splitlines() if l.strip()]


def test_fallback_with_standin(tmp_path, standin):
    recs = {r["fn_id"]: r for r in rows(ROOT / "data" / "functions.jsonl")}
    fns = tmp_path / "fns.jsonl"
    fns.write_text("".join(json.dumps(recs[f]) + "\n" for f in FNS))
    gen, gate = tmp_path / "gen_teacher.jsonl", tmp_path / "gate_teacher.jsonl"
    # the "405B run" stand-in: teacher default (4 @ T=0.8), then gate
    subprocess.run([PY, "-m", "forge.client", "--config", "config/teacher.local.yaml", "--functions", str(fns),
                    "--condition", "teacher", "--out", str(gen)], cwd=ROOT, check=True, capture_output=True, timeout=900)
    subprocess.run([PY, "-m", "forge.gate", "batch", "--in", str(gen), "--out", str(gate), "--jobs", "3"], cwd=ROOT,
                   check=True, capture_output=True, timeout=900)
    assert sorted(r["sample_idx"] for r in rows(gen)) == [0, 0, 1, 1, 2, 2, 3, 3]
    passing = {g["sample_id"] for g in rows(gate) if g["verdict"] == "pass"}
    zero = sorted({r["fn_id"] for r in rows(gen)} - {r["fn_id"] for r in rows(gen) if r["sample_id"] in passing})
    if not zero:
        pytest.skip("the stand-in passed both functions; the extra pass would have nothing to do")
    cfg_before = subprocess.run(["git", "diff", "--stat", "HEAD", "--", "config/"], cwd=ROOT, capture_output=True, text=True).stdout

    cmd = ["bash", "scripts/dataset_fallback.sh", "--config", "config/teacher.local.yaml", "--out", str(tmp_path),
           "--dataset-out", str(tmp_path / "ds"), "--functions", str(fns)]
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=1800)
    assert r.returncode == 4, r.stdout[-3000:] + r.stderr[-3000:]
    assert "UNDER THRESHOLDS" in r.stdout and "EXTRA PASS (one only)" in r.stdout and "STOP: still under" in r.stdout
    after = rows(gen)
    for f in FNS:      # 4 more samples (idx 4-7, T=0.8) only for the functions with 0 passing harnesses
        want = list(range(8)) if f in zero else list(range(4))
        assert sorted(x["sample_idx"] for x in after if x["fn_id"] == f) == want, f
    assert all(x["temperature"] == 0.8 and x["condition"] == "teacher" for x in after)
    assert {x["sample_id"] for x in after} <= {g["sample_id"] for g in rows(gate)}          # extra pass gated
    ep = json.loads((tmp_path / "extra_pass.json").read_text())
    assert ep["functions"] == zero and ep["sample_idx"] == [4, 7] and all(v == 4 for v in ep["written"].values())
    st = json.loads((tmp_path / "dataset_status_after.json").read_text())
    assert st["meets_thresholds"] is False and st["thresholds"] == {"min_train_rows": 100, "min_functions_covered": 30}
    assert (tmp_path / "ds" / "train.jsonl").exists()        # dataset rebuilt (plumbing build: written)

    r2 = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=900)   # rerun: no second pass
    assert r2.returncode == 4 and len(rows(gen)) == len(after)
    assert subprocess.run(["git", "diff", "--stat", "HEAD", "--", "config/"], cwd=ROOT, capture_output=True,
                          text=True).stdout == cfg_before                              # thresholds/gate untouched
