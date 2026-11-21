#!/usr/bin/env python3
"""Generate train/colab_train.ipynb (M6b) from the repo so the notebook can't drift from the training script.

The notebook embeds train/qlora_config.yaml and train/train_qlora.py VERBATIM (as %%writefile cells) and runs the
script's own GPU path (`gpu_train`) on a free Colab or Kaggle T4. Nothing about the QLoRA config is re-typed here.

  .venv/bin/python scripts/build_colab_notebook.py           # (re)write train/colab_train.ipynb
  .venv/bin/python scripts/build_colab_notebook.py --check   # exit 1 if the committed notebook is stale
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
NB = ROOT / "train" / "colab_train.ipynb"
CONFIG = ROOT / "train" / "qlora_config.yaml"
SCRIPT = ROOT / "train" / "train_qlora.py"
RUN_NAME = "qwen2.5-coder-1.5b-forge-v1"
# Packages the notebook installs; versions come ONLY from requirements-train.txt (single source of truth, also used by
# the GPU PC). torch is NOT installed: Colab/Kaggle ship a CUDA build and replacing it is slow and fragile. numpy etc.
# are left at the platform's versions (downgrading numpy there breaks preinstalled packages). Versions actually used
# are written to summary.json.
NOTEBOOK_PACKAGES = ["transformers", "peft", "accelerate", "safetensors", "tokenizers", "bitsandbytes", "PyYAML"]


def pins() -> list[str]:
    req = {}
    for line in (ROOT / "requirements-train.txt").read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if "==" in line:
            name, ver = line.split("==", 1)
            req[name.strip().lower()] = f"{name.strip()}=={ver.strip()}"
    missing = [p for p in NOTEBOOK_PACKAGES if p.lower() not in req]
    if missing:
        raise SystemExit(f"requirements-train.txt has no pin for {missing}")
    return [req[p.lower()] for p in NOTEBOOK_PACKAGES]


def md(text: str, tags: list[str] | None = None) -> dict:
    return {"cell_type": "markdown", "metadata": {"tags": tags or []}, "source": text.strip("\n").splitlines(True)}


def code(text: str, tags: list[str]) -> dict:
    return {"cell_type": "code", "execution_count": None, "metadata": {"tags": tags}, "outputs": [],
            "source": text.strip("\n").splitlines(True)}


def writefile(name: str, body: str, tags: list[str]) -> dict:
    return {"cell_type": "code", "execution_count": None, "metadata": {"tags": tags}, "outputs": [],
            "source": (f"%%writefile {name}\n" + body).splitlines(True)}


def heldout_libs() -> list[str]:
    libs = yaml.safe_load((ROOT / "config" / "libs.yaml").read_text())
    return sorted(e["name"] for e in libs["heldout"])


def build() -> dict:
    sys.path.insert(0, str(ROOT))
    from forge.prompts import PROMPT_VERSION
    cfg = yaml.safe_load(CONFIG.read_text())
    script, config = SCRIPT.read_text(), CONFIG.read_text()
    cells = [
        md(f"""
# FORGE-Mini · QLoRA training on a free Colab / Kaggle T4 (M6b)

**Generated** by `scripts/build_colab_notebook.py` from `train/qlora_config.yaml` and `train/train_qlora.py`
(both embedded verbatim below). Don't edit this notebook by hand; change those files and regenerate it.

What it does, top to bottom (**Run all**):
1. checks for a GPU and installs pinned packages (keeps the platform's own CUDA `torch`);
2. writes the repo's QLoRA config and training script;
3. gets `train.jsonl` + `val.jsonl` (Colab: upload dialog; Kaggle: a dataset input) and checks them;
4. tokenises them with the training code (cheap; catches format problems before GPU time);
5. trains with the script's GPU path: 4-bit NF4 QLoRA on `{cfg['base_model']}` @ `{str(cfg.get('base_revision'))[:8]}`, LoRA r={cfg['lora']['r']},
   alpha={cfg['lora']['alpha']}, {cfg['training']['epochs']} epochs, lr {cfg['training']['learning_rate']}
   ({cfg['training']['lr_scheduler']}), batch {cfg['training']['per_device_batch_size']} × grad-accum {cfg['training']['grad_accum']}, max_seq_len {cfg['training']['max_seq_len']};
6. zips `adapter/` + `summary.json` and downloads it (Kaggle: **Output** tab).

**Before you start**
- **Colab:** Runtime → Change runtime type → **T4 GPU**.
- **Kaggle:** Settings → Accelerator → **GPU T4** (×1 or ×2; only GPU 0 is used), Internet **on**, and add
  `train.jsonl` + `val.jsonl` as a Dataset (Add input). The notebook finds them under `/kaggle/input`.
- Upload only `data/dataset/train.jsonl` and `val.jsonl` from `make dataset`. They hold training-library functions
  only; the notebook refuses any row from a held-out library ({', '.join(heldout_libs())}).
- **Precision:** a T4 has no native bf16, so the script uses **float16** for the 4-bit compute dtype and fp16 mixed
  precision **with dynamic loss scaling** (it stops before training if the GradScaler is missing or the LoRA weights
  aren't fp32). GPUs with compute capability ≥ 8 keep the config's bf16. Every other setting is the config's.
  `summary.json` records precision, compute dtype and loss scaling.
"""),
        code(f"""
# 1. GPU check + pinned packages. torch is the platform's CUDA build; never reinstall it here.
import os, subprocess, sys
os.environ.setdefault("CUDA_VISIBLE_DEVICES", "0")   # Kaggle 2×T4: one GPU only (no DataParallel over a 4-bit model)
RUN_NAME = {RUN_NAME!r}
PINS = {pins()!r}
import torch
assert torch.cuda.is_available(), "No GPU. Colab: Runtime → Change runtime type → T4 GPU. Kaggle: Accelerator → GPU T4."
print("torch", torch.__version__, "CUDA", torch.version.cuda, "|", torch.cuda.get_device_name(0),
      "capability", torch.cuda.get_device_capability(0))
subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", *PINS])
""", ["setup", "gpu"]),
        md("## 2. The repo's QLoRA config and training script (verbatim copies)"),
        writefile("qlora_config.yaml", config, ["files"]),
        writefile("train_qlora.py", script, ["files"]),
        md("## 3. Data: `train.jsonl` + `val.jsonl` from `make dataset`"),
        code("""
import glob, os, shutil
from pathlib import Path
DATA = Path("forge_data")
DATA.mkdir(exist_ok=True)
NAMES = ("train.jsonl", "val.jsonl")
if os.environ.get("FORGE_DATA_DIR"):                         # local CPU test: copy from a directory
    for n in NAMES:
        shutil.copy(Path(os.environ["FORGE_DATA_DIR"]) / n, DATA / n)
elif os.path.isdir("/kaggle/input"):                          # Kaggle: files attached as a dataset input
    for n in NAMES:
        hits = sorted(glob.glob(f"/kaggle/input/**/{n}", recursive=True))
        assert len(hits) == 1, f"expected exactly one {n} under /kaggle/input, found {hits}"
        shutil.copy(hits[0], DATA / n)
else:                                                         # Colab: upload from your computer
    from google.colab import files
    print("Choose train.jsonl and val.jsonl (data/dataset/ on the laptop or PC).")
    uploaded = files.upload()
    for n in NAMES:
        assert n in uploaded, f"{n} not uploaded (got {sorted(uploaded)}); rename the file and re-run this cell"
        (DATA / n).write_bytes(uploaded[n])
print({n: (DATA / n).stat().st_size for n in NAMES})
""", ["data"]),
        code(f"""
# Check the files: SPEC E4 chat format, training libraries only, no fn_id in both splits.
import hashlib, json
HELDOUT_LIBS = set({heldout_libs()!r})
PROMPT_VERSION = {PROMPT_VERSION!r}
rows = {{n: [json.loads(l) for l in (DATA / n).read_text().splitlines() if l.strip()] for n in NAMES}}
assert rows["train.jsonl"], "train.jsonl is empty"
for n, rs in rows.items():
    for i, r in enumerate(rs):
        where = f"{{n}} line {{i + 1}} ({{r.get('fn_id')}})"
        assert [m["role"] for m in r["messages"]] == ["system", "user", "assistant"], f"{{where}}: roles"
        a = r["messages"][-1]["content"]
        assert a.startswith("```c\\n") and a.rstrip().endswith("```"), f"{{where}}: assistant turn is not one ```c block"
        assert r["lib"] not in HELDOUT_LIBS and r["fn_id"].split(":", 1)[0] not in HELDOUT_LIBS, f"{{where}}: HELD-OUT library"
        assert r["prompt_version"] == PROMPT_VERSION, f"{{where}}: prompt_version {{r['prompt_version']}}"
overlap = {{r["fn_id"] for r in rows["train.jsonl"]}} & {{r["fn_id"] for r in rows["val.jsonl"]}}
assert not overlap, f"fn_ids in both train and val: {{sorted(overlap)[:5]}}"
DATA_SHA256 = {{n: hashlib.sha256((DATA / n).read_bytes()).hexdigest() for n in NAMES}}
for n in NAMES:
    libs = sorted({{r["lib"] for r in rows[n]}})
    print(f"{{n}}: {{len(rows[n])}} rows, {{len({{r['fn_id'] for r in rows[n]}})}} functions, libs {{libs}}, sha256 {{DATA_SHA256[n][:16]}}…")
if not rows["val.jsonl"]:
    print("WARNING: val.jsonl is empty: training runs without evaluation")
""", ["data"]),
        code("""
# 4. Tokenise with the training code's ChatDataset (assistant-only labels, max_seq_len from the config).
import importlib, sys, yaml
sys.path.insert(0, os.getcwd())
import train_qlora
importlib.reload(train_qlora)
from transformers import AutoTokenizer
CFG = yaml.safe_load(open("qlora_config.yaml"))
tok = (AutoTokenizer.from_pretrained(os.environ["FORGE_TOKENIZER"]) if os.environ.get("FORGE_TOKENIZER")
       else AutoTokenizer.from_pretrained(CFG["base_model"], revision=CFG.get("base_revision")))
L = int(CFG["training"]["max_seq_len"])
for n in NAMES:
    ds = train_qlora.ChatDataset(rows[n], tok, L)
    lens = sorted(len(x["input_ids"]) for x in ds.items)
    trained = sum(sum(l != -100 for l in x["labels"]) for x in ds.items)
    print(f"{n}: {len(ds)} examples, {ds.truncated} truncated to {L} tokens, "
          f"length min/median/max {lens[0] if lens else 0}/{lens[len(lens) // 2] if lens else 0}/{lens[-1] if lens else 0}, "
          f"{trained} assistant tokens with loss")
    assert len(ds) == len(rows[n]), f"{n}: {len(rows[n]) - len(ds)} examples lost their assistant tokens"
""", ["data"]),
        md("## 5. Train (GPU) — the script's `gpu_train`, unchanged"),
        code("""
import json, time
OUT = Path("forge_out") / RUN_NAME
t0 = time.time()
train_qlora.gpu_train(CFG, str(DATA / "train.jsonl"), str(DATA / "val.jsonl") if rows["val.jsonl"] else None, OUT)
summary = json.loads((OUT / "summary.json").read_text())
summary.update({"run_name": RUN_NAME, "data_sha256": DATA_SHA256, "pins": PINS, "notebook": "train/colab_train.ipynb",
                "platform": "kaggle" if os.path.isdir("/kaggle/input") else "colab", "wall_seconds": round(time.time() - t0)})
(OUT / "summary.json").write_text(json.dumps(summary, indent=2) + "\\n")
print(json.dumps(summary, indent=2))
""", ["train", "gpu"]),
        md("## 6. Download `adapter/` + `summary.json` (checkpoints are left out: they hold optimizer state)"),
        code("""
import zipfile
ZIP = Path(f"{RUN_NAME}-adapter.zip")
with zipfile.ZipFile(ZIP, "w", zipfile.ZIP_DEFLATED) as zf:
    for p in sorted((OUT / "adapter").rglob("*")):
        zf.write(p, p.relative_to(OUT))
    zf.write(OUT / "summary.json", "summary.json")
print(ZIP.resolve(), ZIP.stat().st_size, "bytes")
if os.path.isdir("/kaggle/working"):          # Kaggle's working directory is /kaggle/working: the zip is already there
    print("Kaggle: download the zip from the Output panel (or Save Version → Output).")
else:
    from google.colab import files
    files.download(str(ZIP))
""", ["train", "gpu"]),
    ]
    return {"cells": cells, "metadata": {"accelerator": "GPU", "colab": {"provenance": [], "gpuType": "T4"},
                                         "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                                         "language_info": {"name": "python"}},
            "nbformat": 4, "nbformat_minor": 5}


def render() -> str:
    nb = build()
    for i, c in enumerate(nb["cells"]):
        c["id"] = f"forge-{i:02d}"
    return json.dumps(nb, indent=1, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    txt = render()
    if a.check:
        ok = NB.exists() and NB.read_text() == txt
        print("colab notebook up to date" if ok else "train/colab_train.ipynb is STALE: run scripts/build_colab_notebook.py")
        return 0 if ok else 1
    NB.write_text(txt)
    print(f"wrote {NB}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
