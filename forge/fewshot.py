"""forge.fewshot — few-shot examples for the `fewshot` eval condition (MASTER M8).

Built ONLY from training-library `good.c` fixtures (MASTER M8, Rule 5): each example is the current harness_<v> user prompt for
the fixture's target function (from its functions.jsonl record) plus the fixture verbatim as the assistant reply.
The manifest lists the examples; the materialised examples are committed (frozen with the prompt tag) and a test
checks they still match the fixtures and records.

  python -m forge.fewshot build     # (re)write prompts/fewshot_<v>/examples.json from the manifest
  python -m forge.fewshot check     # verify examples.json == build()
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

from forge.prompts import PROMPT_VERSION, build_messages

ROOT = Path(__file__).resolve().parent.parent
FEWSHOT_VERSION = "fewshot_" + PROMPT_VERSION.split("_", 1)[1]   # fewshot_v2 for harness_v2 (same manifest rule)
DIR = ROOT / "prompts" / FEWSHOT_VERSION


def training_libs() -> set[str]:
    libs = yaml.safe_load((ROOT / "config" / "libs.yaml").read_text())
    train = {e["name"] for e in libs["training"]}
    held = {e["name"] for e in libs["heldout"]}
    assert not train & held, "a library is both training and held-out"
    return train


def build(records: list[dict]) -> list[dict]:
    man = yaml.safe_load((DIR / "manifest.yaml").read_text())
    by_id = {r["fn_id"]: r for r in records}
    train = training_libs()
    out = []
    for ex in man["examples"]:
        fixture = Path(ex["fixture"])
        if fixture.name != "good.c" or fixture.parts[0] != "fixtures":
            raise ValueError(f"few-shot examples must be fixtures/<train_lib>/good.c, got {fixture}")
        rec = by_id[ex["fn_id"]]
        if rec["split"] == "heldout" or rec["lib"] not in train or fixture.parts[1] != rec["lib"]:
            raise PermissionError(f"Rule 5: {ex['fn_id']} / {fixture} is not a training-library good fixture")
        code = (ROOT / fixture).read_text()
        if rec["name"] not in code:
            raise ValueError(f"{fixture} does not call {rec['name']}")
        user = build_messages(rec)[-1]["content"]
        out.append({"fn_id": rec["fn_id"], "fixture": str(fixture), "prompt_version": PROMPT_VERSION,
                    "user": user, "assistant": "```c\n" + code.rstrip("\n") + "\n```"})
    return out


def load() -> list[dict]:
    exs = json.loads((DIR / "examples.json").read_text())
    train = training_libs()
    for ex in exs:   # re-check on every load: never send a held-out example
        if ex["fn_id"].split(":", 1)[0] not in train or not ex["fixture"].endswith("/good.c"):
            raise PermissionError(f"Rule 5: bad few-shot example {ex['fn_id']} ({ex['fixture']})")
    return [{"user": ex["user"], "assistant": ex["assistant"]} for ex in exs]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="forge.fewshot")
    ap.add_argument("cmd", choices=["build", "check"])
    ap.add_argument("--functions", default=str(ROOT / "data" / "functions.jsonl"))
    a = ap.parse_args(argv)
    recs = [json.loads(l) for l in Path(a.functions).read_text().splitlines() if l.strip()]
    exs = build(recs)
    txt = json.dumps(exs, indent=2, ensure_ascii=False) + "\n"
    if a.cmd == "build":
        (DIR / "examples.json").write_text(txt)
        print(f"wrote {DIR / 'examples.json'}: {len(exs)} examples ({', '.join(e['fn_id'] for e in exs)})")
        return 0
    same = (DIR / "examples.json").read_text() == txt
    print("few-shot examples up to date" if same else "few-shot examples DIFFER from build()")
    return 0 if same else 1


if __name__ == "__main__":
    sys.exit(main())
