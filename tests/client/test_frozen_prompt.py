"""Frozen eval/teacher prompt (Kirito 2026-11-22, DECISIONS D-2026-11-22-5): harness_v2 for every condition,
pinned to git tag harness_v2; held-out runs only at the final eval."""
import json
import os
import subprocess
from pathlib import Path

import pytest
import yaml

from forge import client
from forge.prompts import PROMPT_VERSION, build_messages, prompt_sha256

ROOT = Path(__file__).resolve().parents[2]
FROZEN = ["prompts/", "forge/prompts.py", "forge/headers.py", "forge/inventory.py", "forge/fewshot.py",
          "config/inventory.yaml", "config/models.yaml"]


def test_prompt_version_is_frozen_v2():
    assert PROMPT_VERSION == "harness_v2"


def test_prompt_files_match_the_freeze_tag():
    r = subprocess.run(["git", "rev-parse", "-q", "--verify", f"refs/tags/{PROMPT_VERSION}"], cwd=ROOT,
                       capture_output=True, text=True)
    if r.returncode != 0:
        pytest.skip("tag not present in this clone")
    d = subprocess.run(["git", "diff", "--quiet", PROMPT_VERSION, "--", *FROZEN], cwd=ROOT)
    assert d.returncode == 0, f"prompt files differ from tag {PROMPT_VERSION}: a prompt change needs a new version"


def test_teacher_configs_do_not_override_the_prompt():
    for name in ("teacher.local.yaml", "teacher.405b.yaml", "student.local.yaml"):
        cfg = yaml.safe_load((ROOT / "config" / name).read_text())
        assert not {"prompt", "prompt_version", "system", "template", "messages"} & set(cfg), name


def test_every_condition_uses_the_frozen_builder():
    recs = [json.loads(l) for l in (ROOT / "data" / "functions.jsonl").read_text().splitlines() if l.strip()]
    rec = next(r for r in recs if r["split"] == "dev")
    sampling = yaml.safe_load((ROOT / "config" / "models.yaml").read_text())["sampling"]
    for cond in ("teacher", "teacher_ref", "untuned"):
        jobs = client.plan([rec], cond, sampling, {"model_id": "m"}, None)
        assert jobs[0]["messages"] == build_messages(rec)
        assert jobs[0]["prompt_sha256"] == prompt_sha256(build_messages(rec))


def test_405b_day_checks_freeze_and_seals_heldout():
    s = (ROOT / "scripts" / "405b_day.sh").read_text()
    assert 'git diff --quiet "$TAG"' in s and "PROMPT_VERSION" in s
    assert "--split heldout --out \"$OUT/sealed/gen_teacher_ref.jsonl\"" in s
    assert 'CONDS=teacher; [[ $DRY == 1 ]] && CONDS="teacher teacher_ref"' in s   # held-out teacher_ref never gated here


def test_run_baselines_refuses_heldout_before_final_eval():
    env = {k: v for k, v in os.environ.items() if k != "FORGE_FINAL_EVAL"}
    env["SPLIT"] = "heldout"
    r = subprocess.run(["bash", str(ROOT / "scripts" / "run_baselines.sh")], cwd=ROOT, env=env, capture_output=True,
                       text=True, timeout=60)
    assert r.returncode == 2 and "reserved for the final eval" in r.stderr
