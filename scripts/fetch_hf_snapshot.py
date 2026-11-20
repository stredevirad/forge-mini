#!/usr/bin/env python3
"""Download a pinned snapshot of an official Qwen HF repo (MASTER Rule 11) and verify every file.

LFS files are checked against their SHA-256, other files against their git blob SHA-1, both from the HF tree API
for the pinned revision. Size limits: ≤ 5 GB per file, ≤ 12 GB in total.
Usage: fetch_hf_snapshot.py <Qwen/repo> <revision> [file ...]   (default: every file except README/LICENSE/.gitattributes)
"""
import hashlib, json, os, sys, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def git_blob_sha1(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def main() -> int:
    repo, rev, *want = sys.argv[1:]
    if not repo.startswith("Qwen/"):
        print("only the official Qwen org is allowed", file=sys.stderr); return 1
    tree = json.load(urllib.request.urlopen(f"https://huggingface.co/api/models/{repo}/tree/{rev}"))
    files = [f for f in tree if f["type"] == "file" and (f["path"] in want if want else f["path"] not in (".gitattributes", "README.md"))]
    total = sum(f["size"] for f in files)
    assert all(f["size"] <= 5 << 30 for f in files) and total <= 12 << 30, "size limit"
    out = ROOT / "models" / repo.split("/", 1)[1]
    out.mkdir(parents=True, exist_ok=True)
    for f in files:
        dst = out / f["path"]
        lfs = f.get("lfs")
        def ok(p: Path) -> bool:
            if not p.exists() or p.stat().st_size != f["size"]:
                return False
            if lfs:
                h = hashlib.sha256()
                with open(p, "rb") as fh:
                    for chunk in iter(lambda: fh.read(1 << 20), b""):
                        h.update(chunk)
                return h.hexdigest() == lfs["oid"]
            return git_blob_sha1(p.read_bytes()) == f["oid"]
        if ok(dst):
            print(f"ok (cached) {f['path']}"); continue
        tmp = dst.with_suffix(dst.suffix + ".part")
        rc = os.system(f"curl -fsSL --retry 5 --retry-delay 5 -o '{tmp}' 'https://huggingface.co/{repo}/resolve/{rev}/{f['path']}'")
        if rc != 0:
            print(f"download failed: {f['path']}", file=sys.stderr); return 1
        tmp.rename(dst)
        if not ok(dst):
            print(f"VERIFY FAILED: {f['path']}", file=sys.stderr); dst.unlink(); return 1
        print(f"ok {f['path']} ({f['size']} B, {'sha256' if lfs else 'git-sha1'} verified)")
    (out / "SNAPSHOT").write_text(f"{repo}@{rev}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
