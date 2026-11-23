"""405B-day backup (Kirito 2026-11-23, DECISIONS D-2026-11-23-4): tar.gz of data/405b/ + SHA-256 + a reminder."""
import subprocess
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_backup_writes_archive_and_checksum(tmp_path):
    src = tmp_path / "405b"
    (src / "sealed").mkdir(parents=True)
    (src / "gen_teacher.jsonl").write_text('{"a": 1}\n')
    (src / "sealed" / "gen_teacher_ref.jsonl").write_text('{"b": 2}\n')
    dest = tmp_path / "backups"
    r = subprocess.run(["bash", str(ROOT / "scripts" / "backup_405b.sh"), str(src), str(dest)], cwd=ROOT,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    tgz = sorted(dest.glob("forge-mini-405b-*.tar.gz"))
    assert len(tgz) == 1 and (dest / (tgz[0].name + ".sha256")).exists()
    assert subprocess.run(["sha256sum", "-c", tgz[0].name + ".sha256"], cwd=dest).returncode == 0
    with tarfile.open(tgz[0]) as t:
        names = set(t.getnames())
    assert {"405b/gen_teacher.jsonl", "405b/sealed/gen_teacher_ref.jsonl"} <= names
    assert "copy BOTH files OFF THE LAPTOP" in r.stdout and not list(dest.glob(".*.part"))


def test_backup_refuses_missing_source(tmp_path):
    r = subprocess.run(["bash", str(ROOT / "scripts" / "backup_405b.sh"), str(tmp_path / "nope"), str(tmp_path / "b")],
                       cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert r.returncode == 2 and not (tmp_path / "b").exists()


def test_405b_day_backs_up_at_the_end():
    s = (ROOT / "scripts" / "405b_day.sh").read_text()
    assert 'bash scripts/backup_405b.sh "$OUT" "$BACKUP_DIR"' in s and '$HOME/forge-mini-backups' in s
    assert s.index('tee "$OUT/summary_$c.md"') < s.index('bash scripts/backup_405b.sh "$OUT"') < s.index('echo "== done')


def test_standin_teacher_ref_is_dev_only_and_sealed_into_its_own_ledger():
    s = (ROOT / "scripts" / "standin_data.sh").read_text()
    assert "--condition teacher_ref --split dev" in s and "heldout" not in s
    assert '--decisions "$RF/SEALED.md"' in s
