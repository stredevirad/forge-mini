"""scripts/dataset_fallback.sh (Kirito 2026-11-23, D-2026-11-23-5): under the dataset thresholds with access time left,
ONE extra pass (4 more samples at T=0.8 for train functions with 0 passing harnesses) -> gate -> rebuild; still under ->
stop and report (exit 4). Never lowers the thresholds or loosens the gate.
Fast tests here need no model; the real stand-in run is in test_dataset_fallback_standin.py."""
import json
import os
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
FB = ROOT / "scripts" / "dataset_fallback.sh"
FNS = ["cjson:cJSON_CreateRaw", "inih:ini_parse_string_length"]


def setup(tmp_path, **cfg_over):
    recs = {r["fn_id"]: r for r in map(json.loads, (ROOT / "data" / "functions.jsonl").read_text().splitlines())}
    (tmp_path / "fns.jsonl").write_text("".join(json.dumps(recs[f]) + "\n" for f in FNS))
    gen = [{"sample_id": f"s{i}-{f}", "fn_id": f, "condition": "teacher", "prompt_version": "harness_v2",
            "prompt_sha256": "0" * 64, "harness_code": "int x;", "endpoint": "405b", "latency_s": 20.0, "sample_idx": i,
            "temperature": 0.8} for f in FNS for i in range(4)]
    (tmp_path / "gen_teacher.jsonl").write_text("".join(json.dumps(r) + "\n" for r in gen))
    (tmp_path / "gate_teacher.jsonl").write_text(
        "".join(json.dumps({"sample_id": r["sample_id"], "verdict": "fail", "fail_reason": "build_error"}) + "\n" for r in gen))
    cfg = yaml.safe_load((ROOT / "config" / "teacher.local.yaml").read_text())
    cfg.update(cfg_over)
    (tmp_path / "cfg.yaml").write_text(yaml.safe_dump(cfg))
    return tmp_path


def run(tmp_path, *extra):
    r = subprocess.run(["bash", str(FB), "--config", str(tmp_path / "cfg.yaml"), "--out", str(tmp_path), "--dataset-out",
                        str(tmp_path / "ds"), "--functions", str(tmp_path / "fns.jsonl"), *extra], cwd=ROOT,
                       env=dict(os.environ, JOBS="1"), capture_output=True, text=True, timeout=300)
    return r, len((tmp_path / "gen_teacher.jsonl").read_text().splitlines())


def test_dry_run_reports_and_never_runs_the_pass(tmp_path):
    r, n = run(setup(tmp_path), "--dry-run")
    assert r.returncode == 0, r.stderr
    assert "UNDER THRESHOLDS: train rows 0 (min 100)" in r.stdout and "extra pass is not run" in r.stdout and n == 8
    st = json.loads((tmp_path / "dataset_status_before.json").read_text())
    assert st["zero_pass_train_fns"] == sorted(FNS) and st["thresholds"] == {"min_train_rows": 100, "min_functions_covered": 30}


def test_no_access_time_left_stops_without_generating(tmp_path):
    r, n = run(setup(tmp_path, access_ends="2020-01-01T00:00:00+00:00"))
    assert r.returncode == 4 and "no access time left" in r.stdout and "STOP" in r.stdout and n == 8
    assert not (tmp_path / "extra_pass.json").exists()


def test_unreachable_endpoint_stops_without_generating(tmp_path):
    r, n = run(setup(tmp_path, base_url="http://127.0.0.1:9/v1"))
    assert r.returncode == 4 and "no access time for the extra pass" in r.stdout and n == 8


def test_never_lowers_thresholds_or_loosens_gate():
    s = FB.read_text()
    assert "THRESHOLDS=config/dataset.yaml" in s and '--thresholds "$THRESHOLDS"' in s
    assert "${THRESHOLDS:-" not in s and "FORGE_" not in s.split("set -euo pipefail")[1]     # no env override
    gate_calls = [l for l in s.splitlines() if "forge.gate batch" in l]
    assert gate_calls and all("--config" not in l for l in gate_calls)                     # always config/gate.yaml
    assert 'git diff --quiet HEAD -- "$f"' in s and "config/gate.yaml config/min_gain.json" in s
    assert "EXTRA=4" in s and "exit 4" in s


def test_405b_day_runs_fallback_then_backs_up_then_stops():
    s = (ROOT / "scripts" / "405b_day.sh").read_text()
    i_gate, i_fb = s.index('"$PY" -m forge.gate batch --in "$OUT/gen_$c.jsonl"'), s.index("bash scripts/dataset_fallback.sh")
    i_bk, i_exit = s.index('bash scripts/backup_405b.sh "$OUT"'), s.index('exit "$ds_rc"')
    assert i_gate < i_fb < i_bk < i_exit
    assert "--dataset-out data/dataset)" in s and '--dataset-out "$OUT/dataset" --dry-run' in s
