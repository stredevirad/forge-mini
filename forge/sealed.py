"""forge.sealed — sealed held-out outputs (Kirito 2026-11-22, DECISIONS D-2026-11-22-6).

teacher_ref is generated on the 405B day (the only time the 405B is available) but must not be gated, summarised or
opened until the final eval. On the 405B day, `seal` records the file's SHA-256 and row count in docs/DECISIONS.md (one
line per seal). At final eval, `verify` recomputes the hash and refuses unless it matches the LAST recorded seal for that
file, so any change between the 405B day and the final eval is caught before gating.

  python -m forge.sealed seal   data/405b/sealed/gen_teacher_ref.jsonl --expect-rows 90
  python -m forge.sealed verify data/405b/sealed/gen_teacher_ref.jsonl
"""
from __future__ import annotations

import argparse
import hashlib
import re
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DECISIONS = ROOT / "docs" / "DECISIONS.md"
HEADER = "### Sealed held-out outputs (SHA-256 recorded when written; verified before gating at final eval)"
LINE = re.compile(r"^- SEALED `(?P<path>[^`]+)` sha256 (?P<sha>[0-9a-f]{64}) rows (?P<rows>\d+) ")


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _rel(p: Path) -> str:
    p = p.resolve()
    return str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p)


def recorded(path: Path, decisions: Path = DECISIONS) -> tuple[str, int] | None:
    want, last = _rel(path), None
    for line in decisions.read_text().splitlines():
        m = LINE.match(line)
        if m and m.group("path") == want:
            last = (m.group("sha"), int(m.group("rows")))
    return last


def seal(path: Path, expect_rows: int | None = None, decisions: Path = DECISIONS) -> str:
    rows = sum(1 for l in path.read_text().splitlines() if l.strip())
    if expect_rows is not None and rows != expect_rows:
        raise SystemExit(f"not sealed: {path} has {rows} rows, expected {expect_rows} (generation incomplete; rerun to resume)")
    sha = sha256_file(path)
    prev = recorded(path, decisions)
    if prev == (sha, rows):
        return sha                                   # already sealed (e.g. a resumed run that changed nothing)
    if prev is not None:
        raise SystemExit(f"REFUSED: {path} was already sealed with a different hash {prev[0][:16]}…; investigate")
    text = decisions.read_text()
    if HEADER not in text:
        text = text.rstrip("\n") + "\n\n" + HEADER + "\n"
    stamp = datetime.now().astimezone().isoformat(timespec="seconds")
    text = text.rstrip("\n") + f"\n- SEALED `{_rel(path)}` sha256 {sha} rows {rows} at {stamp}\n"
    decisions.write_text(text)
    return sha


def verify(path: Path, decisions: Path = DECISIONS) -> str:
    rec = recorded(path, decisions)
    if rec is None:
        raise SystemExit(f"REFUSED: no SEALED record for {_rel(path)} in {decisions}")
    sha = sha256_file(path)
    if sha != rec[0]:
        raise SystemExit(f"REFUSED: {path} sha256 {sha[:16]}… != sealed {rec[0][:16]}… — the sealed file changed")
    rows = sum(1 for l in path.read_text().splitlines() if l.strip())
    if rows != rec[1]:
        raise SystemExit(f"REFUSED: {path} has {rows} rows, sealed with {rec[1]}")
    return sha


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="forge.sealed")
    ap.add_argument("cmd", choices=["seal", "verify"])
    ap.add_argument("path")
    ap.add_argument("--expect-rows", type=int)
    ap.add_argument("--decisions", default=str(DECISIONS))
    a = ap.parse_args(argv)
    p, d = Path(a.path), Path(a.decisions)
    if a.cmd == "seal":
        sha = seal(p, a.expect_rows, d)
        print(f"SEALED {p} sha256 {sha} (recorded in {d}; commit it)")
    else:
        sha = verify(p, d)
        print(f"sealed file verified: {p} sha256 {sha}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
