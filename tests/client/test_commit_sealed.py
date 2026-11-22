"""scripts/commit_sealed.sh (Kirito 2026-11-22): the SEALED line gets its own branch + PR + squash-merge, and the script
refuses safely when anything else changed. Runs against a throwaway local repo with a stub `gh` (no network)."""
import json
import os
import subprocess
from pathlib import Path

import pytest

from forge import sealed

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "commit_sealed.sh"


def sh(*a, cwd=None, env=None, check=True):
    return subprocess.run(list(a), cwd=cwd, env=env, capture_output=True, text=True, check=check)


@pytest.fixture
def repo(tmp_path):
    bare = tmp_path / "origin.git"
    sh("git", "init", "-q", "--bare", "-b", "main", str(bare))
    work = tmp_path / "work"
    sh("git", "clone", "-q", str(bare), str(work))
    for k, v in (("user.name", "test"), ("user.email", "test@localhost"), ("init.defaultBranch", "main")):
        sh("git", "config", k, v, cwd=work)
    (work / "docs").mkdir()
    (work / "docs" / "DECISIONS.md").write_text("# Decisions\n\nsome text\n")
    sh("git", "checkout", "-q", "-b", "main", cwd=work)
    sh("git", "add", "-A", cwd=work)
    sh("git", "commit", "-q", "-m", "init", cwd=work)
    sh("git", "push", "-q", "-u", "origin", "main", cwd=work)
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    log = tmp_path / "gh.log"
    (bin_ / "gh").write_text(f'#!/bin/sh\necho "$@" >> {log}\n'
                             f'case "$2" in create) echo https://example.invalid/pr/1;; esac\n')
    (bin_ / "gh").chmod(0o755)
    env = dict(os.environ, REPO=str(work), PATH=f"{bin_}:{os.environ['PATH']}")
    return work, bare, env, log


def seal_into(work, tmp_path):
    f = tmp_path / "gen_teacher_ref.jsonl"
    f.write_text(json.dumps({"sample_id": "s0"}) + "\n")
    sealed.seal(f, expect_rows=1, decisions=work / "docs" / "DECISIONS.md")


def test_commits_on_own_branch_and_merges(repo, tmp_path):
    work, bare, env, log = repo
    seal_into(work, tmp_path)
    r = sh("bash", str(SCRIPT), env=env, check=False)
    assert r.returncode == 0, r.stderr
    branches = sh("git", "ls-remote", "--heads", str(bare)).stdout
    br = [l.split("refs/heads/")[1] for l in branches.splitlines() if "m405b-sealed-" in l]
    assert len(br) == 1
    diff = sh("git", "diff", "--name-only", "main", br[0], cwd=work).stdout.split()
    assert diff == ["docs/DECISIONS.md"]
    calls = log.read_text()
    assert "pr create --base main --head " + br[0] in calls and "pr merge https://example.invalid/pr/1 --squash" in calls
    assert sh("git", "rev-parse", "--abbrev-ref", "HEAD", cwd=work).stdout.strip() == "main"


def test_refuses_when_other_changes_present(repo, tmp_path):
    work, bare, env, log = repo
    seal_into(work, tmp_path)
    (work / "other.txt").write_text("x")
    r = sh("bash", str(SCRIPT), env=env, check=False)
    assert r.returncode == 2 and "other changes present" in r.stderr
    assert "m405b-sealed-" not in sh("git", "ls-remote", "--heads", str(bare)).stdout and not log.exists()


def test_refuses_non_sealed_additions(repo):
    work, bare, env, log = repo
    with open(work / "docs" / "DECISIONS.md", "a") as f:
        f.write("- an ordinary note\n")
    r = sh("bash", str(SCRIPT), env=env, check=False)
    assert r.returncode == 2 and "non-SEALED additions" in r.stderr


def test_refuses_off_main(repo, tmp_path):
    work, bare, env, log = repo
    sh("git", "checkout", "-q", "-b", "elsewhere", cwd=work)
    seal_into(work, tmp_path)
    r = sh("bash", str(SCRIPT), env=env, check=False)
    assert r.returncode == 2 and "not on main" in r.stderr


def test_405b_day_calls_it_after_sealing():
    s = (ROOT / "scripts" / "405b_day.sh").read_text()
    assert s.index("forge.sealed seal") < s.index("bash scripts/commit_sealed.sh")
