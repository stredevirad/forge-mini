"""scripts/final_eval.sh (D-2026-11-23-1): one command; held-out refuses without FORGE_FINAL_EVAL=1, while the tuned
GGUF is OPEN, without a SEALED record in docs/DECISIONS.md, with a rehearsal-only tuned config, or with a non-SPEC
campaign. Every test here uses --check (preflight only), so nothing can ever be generated, gated or fuzzed."""
import hashlib
import json
import os
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
SH = ROOT / "scripts" / "final_eval.sh"


def sh(*args, tmp_path, **env):
    e = {k: v for k, v in os.environ.items() if k not in ("FORGE_FINAL_EVAL", "TUNED_CONFIG", "SEALED", "OUT",
                                                           "CAMPAIGN_RUNS", "CAMPAIGN_SECONDS", "SEAL_LEDGER")}
    e.update(OUT=str(tmp_path / "out"), **env)
    return subprocess.run(["bash", str(SH), *args], cwd=ROOT, env=e, capture_output=True, text=True, timeout=180)


def tuned_cfg(tmp_path, **over):
    gguf = tmp_path / "tuned.gguf"
    gguf.write_bytes(b"not a real model")
    cfg = yaml.safe_load((ROOT / "config" / "student.tuned.yaml").read_text())
    cfg.update({"model_file": str(gguf), "model_sha256": hashlib.sha256(gguf.read_bytes()).hexdigest(), **over})
    p = tmp_path / "tuned.yaml"
    p.write_text(yaml.safe_dump(cfg))
    return p


def unsealed(tmp_path):
    p = tmp_path / "gen_teacher_ref.jsonl"
    p.write_text(json.dumps({"sample_id": "s", "fn_id": "libcsv:csv_parse"}) + "\n")
    return p


def test_heldout_refuses_without_final_eval_flag(tmp_path):
    r = sh("--check", tmp_path=tmp_path)
    assert r.returncode == 2 and "set FORGE_FINAL_EVAL=1" in r.stderr
    r = sh(tmp_path=tmp_path)                                    # also without --check: refuses before anything runs
    assert r.returncode == 2 and "set FORGE_FINAL_EVAL=1" in r.stderr and not (tmp_path / "out").exists()


def test_heldout_refuses_open_tuned_and_missing_seal_listing_both(tmp_path):
    cfg = yaml.safe_load((ROOT / "config" / "student.tuned.yaml").read_text())
    cfg.update(model_file="OPEN", model_sha256="OPEN")
    p = tmp_path / "open.yaml"
    p.write_text(yaml.safe_dump(cfg))
    r = sh("--check", tmp_path=tmp_path, FORGE_FINAL_EVAL="1", TUNED_CONFIG=str(p), SEALED=str(unsealed(tmp_path)))
    assert r.returncode == 2, r.stdout + r.stderr
    assert "model_file and model_sha256 still OPEN" in r.stderr
    assert "no SEALED record" in r.stderr and "docs/DECISIONS.md" in r.stderr
    assert "nothing was run" in r.stderr and not (tmp_path / "out").exists()


def test_heldout_refuses_without_seal_even_when_tuned_is_filled(tmp_path):
    r = sh("--check", tmp_path=tmp_path, FORGE_FINAL_EVAL="1", TUNED_CONFIG=str(tuned_cfg(tmp_path)),
           SEALED=str(unsealed(tmp_path)))
    assert r.returncode == 2 and "no SEALED record" in r.stderr
    assert "tuned:" not in r.stderr                                  # the filled tuned config itself passes


def test_heldout_refuses_rehearsal_config_wrong_hash_and_short_campaign(tmp_path):
    r = sh("--check", tmp_path=tmp_path, FORGE_FINAL_EVAL="1", TUNED_CONFIG="config/student.tuned.rehearsal.yaml",
           SEALED=str(unsealed(tmp_path)), CAMPAIGN_RUNS="1", CAMPAIGN_SECONDS="10")
    assert r.returncode == 2
    assert "rehearsal_only; refused on held-out" in r.stderr and "3 x 300 s (SPEC E6)" in r.stderr
    r = sh("--check", tmp_path=tmp_path, FORGE_FINAL_EVAL="1", TUNED_CONFIG=str(tuned_cfg(tmp_path, model_sha256="0" * 64)),
           SEALED=str(unsealed(tmp_path)))
    assert r.returncode == 2 and "sha256" in r.stderr and "!= " in r.stderr


def test_dev_rehearsal_refuses_heldout_rows_in_teacher_ref(tmp_path):
    ledger = tmp_path / "SEALED.md"
    ledger.write_text("")
    r = sh("--dev", "--check", tmp_path=tmp_path, SEALED=str(unsealed(tmp_path)), SEAL_LEDGER=str(ledger))
    assert r.returncode == 2 and "non-dev rows" in r.stderr


def test_teacher_ref_script_dev_mode_refuses_heldout_rows_and_needs_ledger(tmp_path):
    t = ROOT / "scripts" / "final_eval_teacher_ref.sh"
    e = {k: v for k, v in os.environ.items() if k not in ("FORGE_FINAL_EVAL", "SEAL_LEDGER")}
    e.update(SEALED=str(unsealed(tmp_path)), OUT=str(tmp_path / "o"))
    r = subprocess.run(["bash", str(t), "--dev"], cwd=ROOT, env=e, capture_output=True, text=True, timeout=60)
    assert r.returncode == 2 and "SEAL_LEDGER" in r.stderr
    (tmp_path / "L.md").write_text("")
    r = subprocess.run(["bash", str(t), "--dev"], cwd=ROOT, env=dict(e, SEAL_LEDGER=str(tmp_path / "L.md")),
                       capture_output=True, text=True, timeout=60)
    assert r.returncode != 0 and "non-dev rows" in r.stderr and not (tmp_path / "o").exists()


def test_script_wiring():
    s = SH.read_text()
    # held-out defaults: the tuned config, the sealed 405B-day file, the canonical ledger, the SPEC campaign
    for want in ('TUNED_CONFIG="${TUNED_CONFIG:-config/student.tuned.yaml}"',
                 'SEALED="${SEALED:-data/405b/sealed/gen_teacher_ref.jsonl}"', "LEDGER=docs/DECISIONS.md",
                 'CAMPAIGN_RUNS="${CAMPAIGN_RUNS:-3}"; CAMPAIGN_SECONDS="${CAMPAIGN_SECONDS:-300}"',
                 'OUT="${OUT:-data/final_eval}"', 'OUT="${OUT:-runs/final_eval_rehearsal}"', "EXPECT_GATE=3"):
        assert want in s, want
    # order: preflight -> untuned/fewshot -> tuned -> teacher_ref (verify, then gate) -> campaign -> report
    steps = ['echo "== [$(ts)] final_eval ($MODE) preflight"', "[[ $CHECK == 1 ]] && exit 0",
             'CONDITIONS="untuned fewshot"', 'CONDITIONS="tuned"', "bash scripts/final_eval_teacher_ref.sh",
             '"$PY" -m forge.evaluate campaign', '"$PY" -m forge.final_eval']
    idx = [s.index(x) for x in steps]
    assert idx == sorted(idx)
    rb = (ROOT / "scripts" / "run_baselines.sh").read_text()
    assert "rehearsal_only; refused on held-out" in rb and "still OPEN" in rb


def test_tuned_configs():
    t = yaml.safe_load((ROOT / "config" / "student.tuned.yaml").read_text())
    s = yaml.safe_load((ROOT / "config" / "student.local.yaml").read_text())
    assert t["student"] == s["student"] and t["model_id"] != s["model_id"] and not t.get("rehearsal_only")
    assert {"model_file", "model_sha256"} <= set(t)
    r = yaml.safe_load((ROOT / "config" / "student.tuned.rehearsal.yaml").read_text())
    assert r["rehearsal_only"] is True and "0.5B" in r["student"]
    for cfg in (t, r):
        assert not {"prompt", "prompt_version", "system", "template", "messages"} & set(cfg)
