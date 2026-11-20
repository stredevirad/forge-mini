#!/usr/bin/env python3
"""Writes the small hand-made seed corpora for the M3b training libraries (lz4, zlib, miniz).

Built from short literal strings with Python's zlib/zipfile and a minimal LZ4 frame writer; nothing is
taken from the libraries' own tests or fuzzers. Each corpus: <=20 files, <=4 KB each.
"""
import io, struct, zipfile, zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEXT = b"hello hello hello, forge-mini seed text 1234567890\n"


def xxh32(data: bytes, seed: int = 0) -> int:
    P1, P2, P3, P4, P5 = 2654435761, 2246822519, 3266489917, 668265263, 374761393
    M = 0xFFFFFFFF
    rotl = lambda x, r: ((x << r) | (x >> (32 - r))) & M
    n, i = len(data), 0
    if n >= 16:
        v = [(seed + P1 + P2) & M, (seed + P2) & M, seed & M, (seed - P1) & M]
        while i + 16 <= n:
            for k in range(4):
                lane = struct.unpack_from("<I", data, i + 4 * k)[0]
                v[k] = (rotl((v[k] + lane * P2) & M, 13) * P1) & M
            i += 16
        h = (rotl(v[0], 1) + rotl(v[1], 7) + rotl(v[2], 12) + rotl(v[3], 18)) & M
    else:
        h = (seed + P5) & M
    h = (h + n) & M
    while i + 4 <= n:
        h = (rotl((h + struct.unpack_from("<I", data, i)[0] * P3) & M, 17) * P4) & M
        i += 4
    while i < n:
        h = (rotl((h + data[i] * P5) & M, 11) * P1) & M
        i += 1
    h ^= h >> 15; h = (h * P2) & M; h ^= h >> 13; h = (h * P3) & M; h ^= h >> 16
    return h


def lz4_block_literals(data: bytes) -> bytes:
    """A valid LZ4 block holding only literals (the last sequence of any block)."""
    n = len(data)
    if n < 15:
        return bytes([n << 4]) + data
    out, rest = bytearray([0xF0]), n - 15
    while rest >= 255:
        out.append(255); rest -= 255
    out.append(rest)
    return bytes(out) + data


def lz4_frame(payload: bytes, compressed: bool) -> bytes:
    flg, bd = 0x60, 0x40                       # version 01, independent blocks; 64 KB max block
    hc = (xxh32(bytes([flg, bd])) >> 8) & 0xFF
    block = lz4_block_literals(payload) if compressed else payload
    size = len(block) | (0 if compressed else 0x80000000)
    return b"\x04\x22\x4d\x18" + bytes([flg, bd, hc]) + struct.pack("<I", size) + block + b"\x00\x00\x00\x00"


def deflate_variants(data: bytes) -> dict:
    raw = zlib.compressobj(6, zlib.DEFLATED, -15); r = raw.compress(data) + raw.flush()
    gz = zlib.compressobj(6, zlib.DEFLATED, 31); g = gz.compress(data) + gz.flush()
    return {"zlib_stream": zlib.compress(data), "zlib_empty": zlib.compress(b""), "raw_deflate": r,
            "gzip": g, "stored": zlib.compress(data, 0), "truncated": zlib.compress(data)[:-5]}


def main() -> None:
    seeds = {
        "lz4": {"empty": b"", "text": TEXT, "block_literals": lz4_block_literals(TEXT[:12]),
                "frame_uncompressed": lz4_frame(TEXT, False), "frame_compressed": lz4_frame(TEXT, True),
                "frame_bad_magic": b"\x04\x22\x4d\x19" + TEXT[:8]},
        "zlib": {"empty": b"", "text": TEXT, **deflate_variants(TEXT)},
        "miniz": {"empty": b"", "text": TEXT, **{k: v for k, v in deflate_variants(TEXT).items() if k in ("zlib_stream", "raw_deflate", "stored")}},
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        z.writestr("a.txt", TEXT)
    seeds["miniz"]["zip_stored"] = buf.getvalue()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("b.txt", TEXT * 3)
    seeds["miniz"]["zip_deflated"] = buf.getvalue()
    for lib, files in seeds.items():
        d = ROOT / "corpus" / "seed" / lib
        d.mkdir(parents=True, exist_ok=True)
        assert len(files) <= 20
        for name, data in files.items():
            assert len(data) <= 4096, (lib, name)
            (d / name).write_bytes(data)
        print(lib, sorted(files))


if __name__ == "__main__":
    main()
