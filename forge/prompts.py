"""forge.prompts — build chat prompts from a functions.jsonl record only (no library source, no other context)."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROMPT_VERSION = "harness_v2"   # v1 frozen at git tag harness_v1 (M8 v1 results)

SETUP_INTRO = ("Related declarations from the same public header(s): functions that create, initialise or free "
               "this function's argument types, and the type definitions they use:")

NUL_RULES = {
    True: "This function needs a NUL-terminated C string: copy the input into a buffer of Size + 1 bytes, "
          "add the terminating '\\0', and pass that buffer (never pass `Data` directly as a string).",
    False: "Pass the fuzz bytes with their exact length where the function takes a buffer and a length; "
           "if any argument is a C string, copy the bytes into a NUL-terminated buffer first.",
}


def load_template(version: str = PROMPT_VERSION) -> tuple[str, str]:
    text = (ROOT / "prompts" / f"{version}.md").read_text()
    text = re.sub(r"<!-- prompt_version:.*?-->\n", "", text, flags=re.S)
    system = text.split("<!-- SYSTEM -->", 1)[1].split("<!-- USER -->", 1)[0].strip()
    user = text.split("<!-- USER -->", 1)[1].strip()
    return system, user


def build_messages(rec: dict, version: str = PROMPT_VERSION, fewshot: list[dict] | None = None) -> list[dict]:
    system, user = load_template(version)
    fill = {"lib": rec["lib"], "header": rec["header"], "name": rec["name"], "signature": rec["signature"],
            "header_excerpt": rec["header_excerpt"], "nul_rule": NUL_RULES[bool(rec["needs_nul_termination"])]}
    body = user
    if "{setup_section}" in body:   # harness_v2+: setup-API context from the record (empty -> section omitted)
        ctx = (rec.get("setup_context") or "").strip()
        body = body.replace("{setup_section}\n", (SETUP_INTRO + "\n```c\n" + ctx + "\n```\n\n") if ctx else "")
    for k, v in fill.items():
        body = body.replace("{" + k + "}", v)
    msgs = [{"role": "system", "content": system}]
    for ex in fewshot or []:   # M8 few-shot: training-library good.c fixtures only
        msgs += [{"role": "user", "content": ex["user"]}, {"role": "assistant", "content": ex["assistant"]}]
    msgs.append({"role": "user", "content": body})
    return msgs


def prompt_sha256(messages: list[dict]) -> str:
    return hashlib.sha256(json.dumps(messages, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


FENCE = re.compile(r"```[ \t]*(?:c|C|c\+\+|cpp)?[ \t]*\n(.*?)```", re.S)


def extract_harness(text: str | None) -> str | None:
    """Return the harness from the first fenced code block that defines LLVMFuzzerTestOneInput."""
    if not text:
        return None
    blocks = FENCE.findall(text)
    for b in blocks:
        if "LLVMFuzzerTestOneInput" in b:
            return b.strip() + "\n"
    # unterminated final fence (model hit max_tokens or forgot the closing ```)
    m = re.search(r"```[ \t]*(?:c|C)?[ \t]*\n(.*)$", text, re.S)
    if m and "LLVMFuzzerTestOneInput" in m.group(1) and m.group(1).count("{") == m.group(1).count("}"):
        return m.group(1).strip() + "\n"
    return None
