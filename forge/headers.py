"""forge.headers — correct C signatures and setup-API context from a library's public headers (harness_v2).

Applied identically to every library (training, dev, held-out). Mechanical: libclang over the library's exported
headers (third_party/build/<lib>/include); nothing is hand-picked per library or per function.

1. Signature fix. M3 parsed headers without system include paths, so libclang could not find <stddef.h> or
   <stdbool.h>. It then spelled `size_t`/`bool` as `int` and printed function-pointer parameters as
   `void (*)(...) name`. Here headers are parsed WITH the compiler's resource headers and /usr/include. Parameters
   are rendered from their own source tokens (exactly as written in the header) and the result type from libclang's
   resolved spelling (`_Bool` printed as its <stdbool.h> name `bool`).

2. Setup-API context. For a target function:
   - argument types = library-declared struct/union types reached from its parameters (through pointers/typedefs);
   - lifecycle functions = other public functions that create, initialise or free one of those types:
     (returns a pointer to it, or takes a pointer to it as the FIRST parameter) and whose name contains a
     setup token (create/new/alloc/init/initialize/initialise/open) or a teardown token
     (free/delete/destroy/fini/finalize/finalise/deinit/end/close/release/cleanup/dealloc);
   - type definitions = the typedefs/struct definitions of the argument types, then library typedefs used by
     the lifecycle functions' parameters (e.g. callback types).
   Items are added in that priority order (and header order within a class) while they fit in a fixed budget of
   SETUP_BUDGET C tokens; a struct definition that doesn't fit is replaced by its one-line forward typedef.
"""
from __future__ import annotations

import functools
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

SETUP_BUDGET = 500   # C lexical tokens; fixed for every library. Chosen on train+dev ONLY (smallest multiple of 100 fitting >=95% uncut: 120/121)
SETUP_TOKENS = {"create", "new", "alloc", "init", "initialize", "initialise", "open"}
TEARDOWN_TOKENS = {"free", "delete", "destroy", "fini", "finalize", "finalise", "deinit", "end", "close", "release",
                   "cleanup", "dealloc"}
CLANG = "clang-23"
C_TOKEN = re.compile(r"[A-Za-z_]\w*|\d[\w.]*|->|\+\+|--|<<=?|>>=?|[<>=!]=|&&|\|\||\S")


@functools.lru_cache(maxsize=1)
def system_include_args() -> tuple[str, ...]:
    res = subprocess.run([CLANG, "-print-resource-dir"], capture_output=True, text=True, check=True).stdout.strip()
    dirs = [f"{res}/include", "/usr/include/x86_64-linux-gnu", "/usr/include"]
    return tuple(a for d in dirs if Path(d).is_dir() for a in ("-isystem", d))


def parse_args(include_dir: Path) -> list[str]:
    return ["-x", "c", "-std=c11", f"-I{include_dir}", *system_include_args()]


def c_tokens(text: str) -> int:
    return len(C_TOKEN.findall(text))


def name_tokens(name: str) -> set[str]:
    out = set()
    for part in re.split(r"_+", name):
        out.update(t.lower() for t in re.findall(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+", part))
    return out


def join_tokens(toks: list[str]) -> str:
    s = " ".join(toks)
    s = re.sub(r"\s+([,)\]])", r"\1", s)
    s = re.sub(r"([(\[])\s+", r"\1", s)
    s = re.sub(r"\s+\[", "[", s)
    s = re.sub(r"\)\s+\(", ")(", s)
    while re.search(r"\*\s+\*", s):
        s = re.sub(r"\*\s+\*", "**", s)
    s = re.sub(r"\*\s+(?=[A-Za-z_(])", "*", s)
    return s.strip()


def strip_c_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"//[^\n]*", "", text)
    lines = [l.rstrip() for l in text.splitlines()]
    return "\n".join(l for l in lines if l.strip())


@dataclass
class Func:
    name: str
    decl: str                      # rendered `ret name(params);`
    first_param_record: str | None  # USR of the record behind the first parameter (if a pointer to it)
    result_record: str | None       # USR of the record a returned pointer points to
    param_records: list[str]        # USRs of library records reached from any parameter
    param_typedefs: list[str]       # keys of library typedef/record items reached from parameters (declared types)
    order: int


@dataclass
class LibAPI:
    funcs: dict[str, Func] = field(default_factory=dict)
    items: dict[str, tuple[int, str, str | None]] = field(default_factory=dict)   # key -> (order, full text, short)
    record_item: dict[str, str] = field(default_factory=dict)                       # record USR -> item key


def _in_lib(cursor, include_dir: Path) -> bool:
    f = cursor.location.file
    return f is not None and Path(f.name).resolve().is_relative_to(include_dir.resolve())


def _unwrap(t, ci):
    while t.kind == ci.TypeKind.ELABORATED:
        t = t.get_named_type()
    return t


def _base_record(t, ci, include_dir: Path, max_ptr: int = 8):
    """(record USR, pointer depth) behind a type, following pointers/typedefs; None if not a library record."""
    t = t.get_canonical()
    depth = 0
    while t.kind == ci.TypeKind.POINTER and depth < max_ptr:
        t, depth = t.get_pointee().get_canonical(), depth + 1
    if t.kind == ci.TypeKind.RECORD:
        d = t.get_declaration()
        if _in_lib(d, include_dir):
            return d.get_usr(), depth
    return None, depth


def _render_result(c) -> str:
    return re.sub(r"\b_Bool\b", "bool", c.result_type.spelling)


def _params_from_decl_tokens(c) -> list[str] | None:
    """Parameters exactly as written in the header: the declaration's own tokens between the parentheses that
    follow the function name, split at top-level commas. None if that is not possible (falls back below)."""
    toks = [t.spelling for t in c.get_tokens()]
    try:
        i = toks.index(c.spelling)
    except ValueError:
        return None
    if i + 1 >= len(toks) or toks[i + 1] != "(":
        return None
    depth, cur, out = 0, [], []
    for t in toks[i + 1:]:
        if t == "(":
            depth += 1
            if depth == 1:
                continue
        elif t == ")":
            depth -= 1
            if depth == 0:
                out.append(cur)
                break
        if t == "," and depth == 1:
            out.append(cur)
            cur = []
        else:
            cur.append(t)
    else:
        return None
    params = [join_tokens(x) for x in out if x]
    if params == ["void"]:
        params = []
    n_args = len(list(c.get_arguments()))
    return params if len(params) == n_args else None


def render_signature(c) -> str:
    from clang import cindex as ci
    params = _params_from_decl_tokens(c)
    if params is None:
        params = []
        for a in c.get_arguments():
            toks = [t.spelling for t in a.get_tokens()]
            while toks and (toks[-1] == "," or (toks[-1] == ")" and toks.count(")") > toks.count("("))):
                toks = toks[:-1]                       # some libclang versions include the following token
            txt = join_tokens(toks) if toks else ""
            if not txt:   # no source tokens (macro-generated): fall back to the resolved type
                sp = re.sub(r"\b_Bool\b", "bool", a.type.spelling)
                txt = join_tokens((sp.replace("(*)", f"(*{a.spelling})", 1) if "(*)" in sp
                                   else f"{sp} {a.spelling}").split())
            params.append(txt)
    if c.type.kind == ci.TypeKind.FUNCTIONPROTO and c.type.is_function_variadic() and "..." not in params:
        params.append("...")
    if not params:
        params = ["void"]
    ret = _render_result(c)
    return f"{ret}{'' if ret.endswith('*') else ' '}{c.spelling}({', '.join(params)})"


def _typedef_chain(t, ci, include_dir: Path, out: list):
    """Library typedef cursors and record declarations met while walking a declared type (pointers, typedefs)."""
    seen = 0
    while seen < 16:
        seen += 1
        t = _unwrap(t, ci)
        if t.kind == ci.TypeKind.POINTER:
            t = t.get_pointee()
            continue
        if t.kind == ci.TypeKind.TYPEDEF:
            d = t.get_declaration()
            if not _in_lib(d, include_dir):
                return
            out.append(d)
            t = d.underlying_typedef_type
            continue
        if t.kind == ci.TypeKind.RECORD:
            d = t.get_declaration()
            if _in_lib(d, include_dir):
                out.append(d)
        return


def _record_tag(rd) -> str | None:
    """The struct/union tag as written (`struct tag {...}`), or None for an anonymous record."""
    toks = list(rd.get_tokens())
    if len(toks) > 1 and toks[0].spelling in ("struct", "union") and re.fullmatch(r"[A-Za-z_]\w*", toks[1].spelling):
        return toks[1].spelling
    return None


def _item_key(cursor) -> str:
    s, e = cursor.extent.start, cursor.extent.end
    return f"{s.file.name}|{s.line}|{s.column}|{e.line}|{e.column}"


def _source_text(cursor) -> str:
    s, e = cursor.extent.start, cursor.extent.end
    lines = Path(s.file.name).read_text(errors="replace").splitlines()
    return strip_c_comments("\n".join(lines[s.line - 1:e.line]))


def parse_lib(headers: list[Path], include_dir: Path) -> LibAPI:
    from clang import cindex as ci

    api = LibAPI()
    idx = ci.Index.create()
    order = 0
    for h in headers:
        tu = idx.parse(str(h), args=parse_args(include_dir), options=ci.TranslationUnit.PARSE_SKIP_FUNCTION_BODIES)
        errs = [d for d in tu.diagnostics if d.severity >= ci.Diagnostic.Error]
        if errs:
            raise RuntimeError(f"{h}: {errs[0]}")
        for c in tu.cursor.walk_preorder():
            if not _in_lib(c, include_dir):
                continue
            order += 1
            if c.kind == ci.CursorKind.FUNCTION_DECL:
                if c.spelling in api.funcs or c.storage_class == ci.StorageClass.STATIC:
                    continue
                args = list(c.get_arguments())
                first = _base_record(args[0].type, ci, include_dir) if args else (None, 0)
                res = _base_record(c.result_type, ci, include_dir)
                precs, ptds = [], []
                for a in args:
                    r, _ = _base_record(a.type, ci, include_dir)
                    if r and r not in precs:
                        precs.append(r)
                    chain: list = []
                    _typedef_chain(a.type, ci, include_dir, chain)
                    for d in chain:
                        k = _item_key(d)
                        if k not in ptds:
                            ptds.append(k)
                api.funcs[c.spelling] = Func(c.spelling, render_signature(c) + ";",
                                             first[0] if first[1] >= 1 else None,
                                             res[0] if res[1] >= 1 else None, precs, ptds, order)
            elif c.kind in (ci.CursorKind.TYPEDEF_DECL, ci.CursorKind.STRUCT_DECL, ci.CursorKind.UNION_DECL):
                if c.kind != ci.CursorKind.TYPEDEF_DECL and not c.is_definition():
                    continue
                k = _item_key(c)
                if k in api.items:
                    continue
                full = _source_text(c)
                if not full.rstrip().endswith(";"):
                    full += ";"
                short = None
                if c.kind == ci.CursorKind.TYPEDEF_DECL:
                    u = _unwrap(c.underlying_typedef_type, ci)
                    if u.kind == ci.TypeKind.RECORD:
                        rd = u.get_declaration()
                        kw = "union" if rd.kind == ci.CursorKind.UNION_DECL else "struct"
                        tag = _record_tag(rd)
                        short = (f"typedef {kw} {tag} {c.spelling};" if tag else
                                 f"typedef {kw} {{ /* definition omitted: {c_tokens(full)} tokens */ }} {c.spelling};")
                        api.record_item.setdefault(rd.get_usr(), k)
                else:
                    kw = "union" if c.kind == ci.CursorKind.UNION_DECL else "struct"
                    tag = _record_tag(c)
                    short = f"{kw} {tag};" if tag else None
                    api.record_item.setdefault(c.get_usr(), k)
                api.items[k] = (order, full, short)
    return api


def _contains(api: LibAPI, outer: str, inner: str) -> bool:
    fo, *po = outer.split("|")
    fi, *pi = inner.split("|")
    so, eo = (int(po[0]), int(po[1])), (int(po[2]), int(po[3]))
    si, ei = (int(pi[0]), int(pi[1])), (int(pi[2]), int(pi[3]))
    return fo == fi and so <= si and ei <= eo and outer != inner


def setup_context(api: LibAPI, target: str, budget: int = SETUP_BUDGET) -> str:
    f = api.funcs[target]
    records = list(f.param_records)
    # 1. lifecycle functions for each argument type (parameter order), setup before teardown, header order
    life: list[Func] = []
    for r in records:
        cands = [g for g in api.funcs.values() if g.name != target]
        setup = [g for g in cands if name_tokens(g.name) & SETUP_TOKENS
                 and (g.result_record == r or g.first_param_record == r)]
        tear = [g for g in cands if name_tokens(g.name) & TEARDOWN_TOKENS and g.first_param_record == r
                and g not in setup]
        for g in sorted(setup, key=lambda g: g.order) + sorted(tear, key=lambda g: g.order):
            if g not in life:
                life.append(g)
    # 2. type definitions of the argument types (declared typedef chain + record definitions)
    type_keys: list[str] = []
    for k in f.param_typedefs:
        if k not in type_keys:
            type_keys.append(k)
    for r in records:
        k = api.record_item.get(r)
        if k and k not in type_keys:
            type_keys.append(k)
    # 3. library typedefs used by the lifecycle functions' parameters (e.g. callback types)
    dep_keys: list[str] = []
    for g in life:
        for k in g.param_typedefs:
            if k not in type_keys and k not in dep_keys:
                dep_keys.append(k)
    # drop items whose text is already inside another selected item (typedef struct {...} X; vs its struct decl)
    all_keys = type_keys + dep_keys
    all_keys = [k for k in all_keys if k in api.items and not any(_contains(api, o, k) for o in all_keys)]
    out, used = [], 0
    for g in life:
        n = c_tokens(g.decl)
        if used + n <= budget:
            out.append(g.decl)
            used += n
    for k in all_keys:
        _, full, short = api.items[k]
        for txt in (full, short):
            if txt and used + c_tokens(txt) <= budget:
                if txt not in out:
                    out.append(txt)
                    used += c_tokens(txt)
                break
    return "\n".join(out)
