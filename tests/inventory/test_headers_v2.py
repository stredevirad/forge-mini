"""harness_v2 (Kirito 2026-11-22): signature fix + setup-API context. Same rules for every library.

Synthetic header tests pin the rules; real-record tests check every inventory record (train, dev, held-out)
mechanically. Nothing here is specific to any held-out library."""
import json
import re
from pathlib import Path

import pytest

from forge import headers as H
from forge.prompts import SETUP_INTRO, build_messages

ROOT = Path(__file__).resolve().parents[2]
INC = ROOT / "tests" / "inventory" / "fixtures" / "v2lib" / "include"
FUNCS = ROOT / "data" / "functions.jsonl"


@pytest.fixture(scope="module")
def api():
    return H.parse_lib([INC / "v2lib.h"], INC)


@pytest.fixture(scope="module")
def records():
    if not FUNCS.exists():
        pytest.skip("data/functions.jsonl missing (make inventory)")
    return [json.loads(l) for l in FUNCS.read_text().splitlines() if l.strip()]


# ---------------------------------------------------------------- 1. signature fix
def test_signature_types_and_function_pointers(api):
    d = {n: f.decl for n, f in api.funcs.items()}
    assert d["t_parse"] == ("size_t t_parse(void *p, const void *s, size_t len, void (*cb1)(void *, size_t, void *), "
                            "void (*)(int, void *), void *data);")
    assert d["t_read_u8"] == "bool t_read_u8(t_ctx_t *ctx, uint8_t *out);"      # bool and uint8_t, not int
    assert d["t_arr"] == "void t_arr(char buf[16], int n);"
    assert d["t_none"] == "int t_none(void);"
    assert d["t_plain"] == "int t_plain(const char *s, size_t n);"


def test_system_headers_resolve():
    args = H.parse_args(INC)
    assert "-isystem" in args and any(a.endswith("/include") and "clang" in a for a in args)


def _params(decl: str) -> list[str]:
    inner = decl[decl.index("(") + 1:decl.rindex(")")]
    out, depth, cur = [], 0, ""
    for ch in inner:
        depth += ch == "("
        depth -= ch == ")"
        if ch == "," and depth == 0:
            out.append(cur.strip()); cur = ""
        else:
            cur += ch
    return [p for p in out + [cur.strip()] if p and p != "void"]


def _decl_params(text: str, name: str) -> str | None:
    """Parameter text of `name(...)` in C source (balanced parentheses; attributes after it are ignored)."""
    m = re.search(rf"\b{re.escape(name)}\s*\(", text)
    if not m:
        return None
    i, depth = m.end(), 1
    while i < len(text) and depth:
        depth += {"(": 1, ")": -1}.get(text[i], 0)
        i += 1
    return text[m.end():i - 1] if depth == 0 else None


def test_every_signature_matches_its_header_declaration(records):
    """For every record (all splits): same parameter count as the header declaration, and every identifier in the
    rendered parameters appears in that declaration (so no `int` where the header says `size_t`/`bool`)."""
    bad, from_header = [], []
    for r in records:
        ex = re.sub(r"/\*.*?(?:\*/|\Z)|//[^\n]*|\"(?:[^\"\\\\]|\\\\.)*\"", " ", r["header_excerpt"], flags=re.S)
        # (an excerpt cut at 1500 chars can end inside a doc comment: strip unclosed comments too)
        decl = _decl_params(ex, r["name"])
        if decl is None:     # excerpt cut at 1500 chars before the declaration: use the header file itself
            hdrs = sorted((ROOT / "third_party" / "build" / r["lib"] / "include").glob("*.h"))
            txt = "\n".join(re.sub(r"/\*.*?\*/|//[^\n]*", " ", h.read_text(errors="replace"), flags=re.S) for h in hdrs)
            decl = _decl_params(txt, r["name"])
            from_header.append(r["fn_id"])
        assert decl is not None, r["fn_id"]
        decl_params = _params("(" + decl + ")")
        sig_params = _params(r["signature"])
        ids_decl = set(re.findall(r"[A-Za-z_]\w*", decl))
        ids_sig = set(re.findall(r"[A-Za-z_]\w*", ",".join(sig_params)))
        if len(sig_params) != len(decl_params) or not ids_sig <= ids_decl:
            bad.append((r["fn_id"], r["signature"]))
    assert not bad, bad[:5]
    assert len(from_header) < len(records) // 4


def test_old_bug_shapes_are_gone(records):
    for r in records:
        assert not re.search(r"\(\*\)\([^)]*\)\s+\w+", r["signature"]), r["fn_id"]    # `void (*)(...) name`


# ---------------------------------------------------------------- 2. setup-API context
def test_name_tokens():
    assert {"inflate", "init"} <= H.name_tokens("inflateInit2_")
    assert "create" in H.name_tokens("LZ4_createStream") and "delete" in H.name_tokens("cJSON_Delete")
    assert "init" in H.name_tokens("t_ctx_init") and "end" in H.name_tokens("inflateEnd")


def test_lifecycle_selection_and_order(api):
    ctx = H.setup_context(api, "t_read_u8")
    lines = ctx.splitlines()
    want = ["t_ctx_t *t_ctx_new(void);", "void t_ctx_init(t_ctx_t *ctx, void *buf, t_reader read);",
            "void t_ctx_free(t_ctx_t *ctx);"]
    assert lines[:3] == want                                   # create/init before free, header order
    assert "t_ctx_error" not in ctx and "t_unrelated_init" not in ctx and "t_read_u8" not in ctx
    assert "struct t_ctx_s {" in ctx and "t_reader read;" in ctx          # argument type definition
    assert "typedef bool (*t_reader)(t_ctx_t *ctx, void *data, size_t limit);" in ctx   # callback type
    assert "user buffer" not in ctx and "/*" not in ctx                  # comments stripped
    assert H.c_tokens(ctx) <= H.SETUP_BUDGET


def test_no_context_without_library_argument_types(api):
    assert H.setup_context(api, "t_plain") == ""
    assert H.setup_context(api, "t_arr") == ""


def test_budget_cap_and_forward_form(api):
    full = H.setup_context(api, "t_use_big")
    assert "void t_big_init(t_big_t *b);" in full and "int b9;" in full
    small = H.setup_context(api, "t_use_big", budget=35)
    assert "void t_big_init(t_big_t *b);" in small and "int b9;" not in small
    assert "typedef struct { /* definition omitted" in small and H.c_tokens(small) <= 35
    ctx_small = H.setup_context(api, "t_read_u8", budget=40)       # tagged struct -> one-line forward typedef
    assert "struct t_ctx_s {" not in ctx_small and H.c_tokens(ctx_small) <= 40


def test_deterministic(api):
    assert all(H.setup_context(api, n) == H.setup_context(api, n) for n in api.funcs)


def test_records_context_budget_and_training_examples(records):
    by = {r["fn_id"]: r for r in records}
    assert all(H.c_tokens(r["setup_context"]) <= H.SETUP_BUDGET for r in records)
    assert all("setup_context" in r for r in records)                    # every split gets the same treatment
    y = by["libyaml:yaml_parser_parse"]["setup_context"]
    assert "yaml_parser_initialize(yaml_parser_t *parser);" in y and "yaml_parser_delete(" in y and "yaml_event_delete(" in y
    assert by["cjson:cJSON_Parse"]["setup_context"] == ""
    assert "typedef int (*ini_handler)" in by["inih:ini_parse_string"]["setup_context"]


# ---------------------------------------------------------------- prompt
def test_prompt_v2_section(records):
    by = {r["fn_id"]: r for r in records}
    with_ctx = build_messages(by["libyaml:yaml_parser_parse"])[-1]["content"]
    assert SETUP_INTRO in with_ctx and "int yaml_parser_initialize(yaml_parser_t *parser);" in with_ctx
    assert with_ctx.index(SETUP_INTRO) < with_ctx.index("Rules:")
    without = build_messages(by["cjson:cJSON_Parse"])[-1]["content"]
    assert SETUP_INTRO not in without and "```\n\nRules:" in without and "{setup_section}" not in without
    v1 = build_messages(by["libyaml:yaml_parser_parse"], version="harness_v1")[-1]["content"]
    assert SETUP_INTRO not in v1                                          # v1 template unchanged
    r1 = (ROOT / "prompts" / "harness_v1.md").read_text().split("Rules:")[1]
    r2 = (ROOT / "prompts" / "harness_v2.md").read_text().split("Rules:")[1]
    assert r1 == r2                                                       # the rules are identical in v1 and v2
