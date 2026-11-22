"""Sealed held-out outputs (DECISIONS D-2026-11-22-6): seal records SHA-256 + rows; verify refuses any change."""
import json
import os
import subprocess
from pathlib import Path

import pytest

from forge import sealed

ROOT = Path(__file__).resolve().parents[2]


def _setup(tmp_path, rows=3):
    f = tmp_path / "gen_teacher_ref.jsonl"
    f.write_text("".join(json.dumps({"sample_id": f"s{i}", "fn_id": "x:y"}) + "\n" for i in range(rows)))
    d = tmp_path / "DECISIONS.md"
    d.write_text("# Decisions\n")
    return f, d


def test_seal_then_verify(tmp_path):
    f, d = _setup(tmp_path)
    sha = sealed.seal(f, expect_rows=3, decisions=d)
    assert sha == sealed.sha256_file(f) and f"sha256 {sha} rows 3" in d.read_text()
    assert sealed.HEADER in d.read_text()
    assert sealed.verify(f, decisions=d) == sha
    sealed.seal(f, expect_rows=3, decisions=d)                       # re-seal of an unchanged file: no new line
    assert d.read_text().count("- SEALED") == 1


def test_verify_refuses_tampering_and_missing_record(tmp_path):
    f, d = _setup(tmp_path)
    with pytest.raises(SystemExit, match="no SEALED record"):
        sealed.verify(f, decisions=d)
    sealed.seal(f, expect_rows=3, decisions=d)
    f.write_text(f.read_text() + json.dumps({"sample_id": "extra"}) + "\n")
    with pytest.raises(SystemExit, match="REFUSED"):
        sealed.verify(f, decisions=d)
    with pytest.raises(SystemExit, match="different hash"):           # cannot silently re-seal a changed file
        sealed.seal(f, decisions=d)


def test_incomplete_generation_is_not_sealed(tmp_path):
    f, d = _setup(tmp_path, rows=2)
    with pytest.raises(SystemExit, match="not sealed"):
        sealed.seal(f, expect_rows=90, decisions=d)
    assert "- SEALED" not in d.read_text()


def test_final_eval_script_requires_flag():
    env = {k: v for k, v in os.environ.items() if k != "FORGE_FINAL_EVAL"}
    r = subprocess.run(["bash", str(ROOT / "scripts" / "final_eval_teacher_ref.sh")], cwd=ROOT, env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 2 and "final eval only" in r.stderr
    s = (ROOT / "scripts" / "final_eval_teacher_ref.sh").read_text()
    assert s.index("forge.sealed verify") < s.index("forge.gate batch")   # verify BEFORE gating


def test_405b_day_seals_teacher_ref():
    s = (ROOT / "scripts" / "405b_day.sh").read_text()
    assert 'forge.sealed seal "$OUT/sealed/gen_teacher_ref.jsonl" --expect-rows "$N_REF"' in s
