"""forge.inventory — M3 function inventory (SPEC E4 functions.jsonl).

Mechanical extraction of public function declarations + doc comments from each library's
exported header (third_party/build/<lib>/include) with libclang, classification by fixed
rules (config/inventory.yaml), a seeded train/dev split for training libraries, and the
recorded held-out sampling rule. Held-out headers are only processed mechanically here.
"""
from __future__ import annotations

import json
import random
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
MAX_EXCERPT = 1500

BUF_PTR = re.compile(r"^const\s+(?:unsigned\s+char|signed\s+char|char|uint8_t|void)\s*\*$|^(?:unsigned\s+char|char|uint8_t|void)\s+const\s*\*$")
CSTR = re.compile(r"^const\s+char\s*\*$|^char\s+const\s*\*$")
LEN_T = re.compile(r"^(?:const\s+)?(?:size_t|int|unsigned(?:\s+int)?|long|unsigned\s+long|uint32_t|uint64_t|int32_t|ssize_t)$")


@dataclass(frozen=True)
class Param:
    type: str
    name: str
    canonical: str = ""


@dataclass(frozen=True)
class Decl:
    name: str
    result: str
    params: tuple[Param, ...]
    signature: str
    excerpt: str



def classify(params: tuple[Param, ...], name: str, context_types: list[str], context_prefixes: list[str],
             canonical: bool = True) -> tuple[str | None, bool]:
    """Return (fuzzable_reason or None, needs_nul_termination).

    Rules are applied to the declared type spellings first; only if nothing matches are they re-applied
    to the canonical (typedef-resolved) types, e.g. zlib `const Bytef *` -> `const unsigned char *`.
    The fallback is enabled per library (`canonical_types: true`, M3b libraries only) so every pre-M3b
    classification and split stays unchanged (verified by tests).
    """
    r = _classify([p.type for p in params], name, context_types, context_prefixes)
    if canonical and r[0] is None and any(p.canonical for p in params):
        r = _classify([p.canonical or p.type for p in params], name, context_types, context_prefixes)
    return r


def _classify(raw_types: list[str], name: str, context_types: list[str], context_prefixes: list[str]) -> tuple[str | None, bool]:
    types = [re.sub(r"\s+", " ", t).strip() for t in raw_types]
    for i, t in enumerate(types[:-1]):
        if BUF_PTR.match(t) and LEN_T.match(types[i + 1]):
            return "buffer+length", False
    for t in types:
        if CSTR.match(t):
            return "c_string", True
    for t in types:
        base = t.replace("const", "").replace("*", "").strip()
        if base in context_types and any(name.startswith(p) for p in context_prefixes):
            return "other", False
    return None, False


def parse_header(header: Path, include_dir: Path) -> list[Decl]:
    from clang import cindex  # imported lazily so unit tests of classify() need no libclang

    idx = cindex.Index.create()
    tu = idx.parse(str(header), args=["-x", "c", "-std=c11", f"-I{include_dir}"],
                   options=cindex.TranslationUnit.PARSE_SKIP_FUNCTION_BODIES)
    text = header.read_text(errors="replace")
    lines = text.splitlines()
    out: dict[str, Decl] = {}
    for c in tu.cursor.get_children():
        if c.kind != cindex.CursorKind.FUNCTION_DECL or c.location.file is None:
            continue
        if Path(c.location.file.name).resolve() != header.resolve() or c.spelling in out:
            continue
        if c.storage_class == cindex.StorageClass.STATIC:
            continue
        params = tuple(Param(a.type.spelling, a.spelling, a.type.get_canonical().spelling) for a in c.get_arguments())
        if c.type.kind == cindex.TypeKind.FUNCTIONPROTO and c.type.is_function_variadic():
            continue
        sig = f"{c.result_type.spelling} {c.spelling}(" + ", ".join(
            f"{p.type} {p.name}".strip() for p in params) + ")"
        decl_src = "\n".join(lines[c.extent.start.line - 1:c.extent.end.line]).strip()
        comment = (c.raw_comment or "").strip()
        excerpt = (comment + "\n" + decl_src).strip() if comment else decl_src
        out[c.spelling] = Decl(c.spelling, c.result_type.spelling, params, sig, excerpt[:MAX_EXCERPT])
    return list(out.values())


def add_v2_fields(records: list[dict], inv: dict) -> None:
    """harness_v2 (Kirito 2026-11-22, after the M8 v1 failure analysis): the SAME rule for every library.

    - `signature`: re-rendered from a parse WITH system include paths (forge.headers), so size_t/bool/function
      pointers are correct. The M3 parse above is kept only for classification, so fuzzable sets and splits are
      byte-identical to M3/M3b (tests).
    - `setup_context`: lifecycle declarations + type definitions for the target's argument types (forge.headers),
      capped at forge.headers.SETUP_BUDGET C tokens.
    Headers parsed = the one a harness includes (`include_as`) if set, else every listed header.
    """
    from forge import headers as H

    by_lib: dict[str, list[dict]] = {}
    for r in records:
        by_lib.setdefault(r["lib"], []).append(r)
    for lib, recs in by_lib.items():
        lc = inv["libs"][lib]
        inc = ROOT / "third_party" / "build" / lib / "include"
        hs = [inc / lc["include_as"]] if "include_as" in lc else [inc / h for h in (lc.get("headers") or [lc["header"]])]
        api = H.parse_lib(hs, inc)
        for r in recs:
            if r["name"] not in api.funcs:
                raise KeyError(f"{r['fn_id']}: not found by the corrected header parse")
            r["signature"] = api.funcs[r["name"]].decl.rstrip(";")
            r["setup_context"] = H.setup_context(api, r["name"])


def load_cfg() -> tuple[dict, dict]:
    inv = yaml.safe_load((ROOT / "config" / "inventory.yaml").read_text())
    libs = yaml.safe_load((ROOT / "config" / "libs.yaml").read_text())
    return inv, libs


def build_records(inv: dict, libs: dict) -> tuple[list[dict], dict]:
    commits = {e["name"]: e["commit"] for s in ("training", "heldout") for e in libs[s]}
    training = [e["name"] for e in libs["training"]]
    heldout = [e["name"] for e in libs["heldout"]]
    fuzzable: dict[str, list[dict]] = {}
    stats: dict = {"libs": {}}
    for lib in training + heldout:
        lc = inv["libs"][lib]
        inc = ROOT / "third_party" / "build" / lib / "include"
        headers = lc["headers"] if "headers" in lc else [lc["header"]]
        decls, hdr_of = [], {}
        for h in headers:
            for d in parse_header(inc / h, inc):
                if d.name not in hdr_of:
                    hdr_of[d.name] = h
                    decls.append(d)
        recs = []
        for d in sorted(decls, key=lambda d: d.name):
            reason, nul = classify(d.params, d.name, lc.get("context_types", []), lc.get("context_prefixes", []),
                                   canonical=bool(lc.get("canonical_types", False)))
            if reason is None:
                continue
            recs.append({"fn_id": f"{lib}:{d.name}", "lib": lib, "lib_commit": commits[lib], "split": None,
                         "name": d.name, "signature": d.signature, "header": lc.get("include_as", hdr_of[d.name]),
                         "header_excerpt": d.excerpt, "fuzzable_reason": reason, "needs_nul_termination": nul})
        fuzzable[lib] = recs
        stats["libs"][lib] = {"declared": len(decls), "fuzzable": len(recs)}

    out: list[dict] = []
    seed, frac = inv["split_seed"], inv["dev_fraction"]
    for lib in training:
        recs = fuzzable[lib]
        order = list(range(len(recs)))
        random.Random(f"{seed}:{lib}").shuffle(order)
        n_dev = max(1, round(len(recs) * frac)) if len(recs) >= 2 else 0
        dev = set(order[:n_dev])
        for i, r in enumerate(recs):
            r["split"] = "dev" if i in dev else "train"
            out.append(r)

    hs = inv["heldout_sampling"]
    for lib in hs.get("keep_all", []):
        for r in fuzzable[lib]:
            r["split"] = "heldout"
            out.append(r)
    stats["sampling"] = {}
    for lib, rule in hs.get("sample", {}).items():
        cap = rule["max"]
        if rule.get("max_ratio_to"):
            cap = min(cap, int(rule["ratio"] * len(fuzzable[rule["max_ratio_to"]])))
        names = sorted(r["name"] for r in fuzzable[lib])
        chosen = sorted(random.Random(rule["seed"]).sample(names, min(cap, len(names))))
        for r in fuzzable[lib]:
            if r["name"] in chosen:
                r["split"] = "heldout"
                out.append(r)
        stats["sampling"][lib] = {"seed": rule["seed"], "population": len(names), "cap": cap, "chosen": chosen}
    add_v2_fields(out, inv)
    for lib in training + heldout:
        stats["libs"][lib]["by_split"] = {s: sum(1 for r in out if r["lib"] == lib and r["split"] == s)
                                         for s in ("train", "dev", "heldout")}
        stats["libs"][lib]["by_reason"] = {k: sum(1 for r in out if r["lib"] == lib and r["fuzzable_reason"] == k)
                                          for k in ("buffer+length", "c_string", "other")}
    return out, stats


def validate(records: list[dict]) -> None:
    import jsonschema

    schema = json.loads((ROOT / "schemas" / "functions.schema.json").read_text())
    for r in records:
        jsonschema.validate(r, schema)
    ids = [r["fn_id"] for r in records]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate fn_id")


def main() -> int:
    inv, libs = load_cfg()
    records, stats = build_records(inv, libs)
    validate(records)
    (ROOT / "data").mkdir(exist_ok=True)
    with open(ROOT / "data" / "functions.jsonl", "w") as f:
        for r in records:
            f.write(json.dumps(r, sort_keys=True) + "\n")
    (ROOT / "data" / "inventory_stats.json").write_text(json.dumps(stats, indent=2) + "\n")
    for lib, s in stats["libs"].items():
        print(f"{lib:8s} declared={s['declared']:3d} fuzzable={s['fuzzable']:3d} splits={s['by_split']} reasons={s['by_reason']}")
    for lib, s in stats["sampling"].items():
        print(f"sample {lib}: seed={s['seed']} population={s['population']} cap={s['cap']} chosen={len(s['chosen'])}")
    print(f"wrote data/functions.jsonl ({len(records)} records, schema-valid)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
