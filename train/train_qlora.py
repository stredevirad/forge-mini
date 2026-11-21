"""QLoRA fine-tuning of the student on train.jsonl (SPEC E4 chat format).

REQUIRES GPU — the real run is NOT run on the laptop (MASTER M6). On a machine without CUDA the default
path fails loudly. The same GPU path also runs on a free Colab/Kaggle T4 via train/colab_train.ipynb (M6b).
GPUs without native bf16 (compute capability < 8, e.g. the T4) use fp16 for the 4-bit compute dtype and mixed
precision with dynamic loss scaling; every other setting is unchanged (see precision_plan). The run writes <out>/summary.json.
`--cpu-smoke` runs plain LoRA (fp32, no 4-bit) on a tiny model and a handful of examples to prove the data format
and training loop work.

  python train/train_qlora.py --train data/dataset/train.jsonl --val data/dataset/val.jsonl --out runs/train/<name>
  python train/train_qlora.py --cpu-smoke --train data/dataset/train.jsonl --out runs/train/cpu_smoke
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def load_examples(path: str) -> list[dict]:
    return [json.loads(l) for l in Path(path).read_text().splitlines() if l.strip()]


class ChatDataset:
    """Tokenises chat examples; loss only on the assistant turn (prompt tokens masked with -100)."""

    def __init__(self, rows: list[dict], tok, max_len: int):
        self.items = []
        self.truncated = 0
        for r in rows:
            msgs = r["messages"]
            prompt_ids = tok.apply_chat_template(msgs[:-1], tokenize=True, add_generation_prompt=True)
            full_ids = tok.apply_chat_template(msgs, tokenize=True, add_generation_prompt=False)
            if full_ids[:len(prompt_ids)] != prompt_ids:
                raise ValueError(f"chat template prefix mismatch for {r['sample_id']}")
            if len(full_ids) > max_len:
                self.truncated += 1
                full_ids = full_ids[:max_len]
            labels = [-100] * len(prompt_ids) + full_ids[len(prompt_ids):]
            labels = labels[:len(full_ids)]
            if all(l == -100 for l in labels):
                continue
            self.items.append({"input_ids": full_ids, "labels": labels})

    def __len__(self):
        return len(self.items)

    def __getitem__(self, i):
        return self.items[i]


def collate(batch, pad_id: int):
    import torch
    n = max(len(b["input_ids"]) for b in batch)
    ids = torch.full((len(batch), n), pad_id, dtype=torch.long)
    lab = torch.full((len(batch), n), -100, dtype=torch.long)
    att = torch.zeros((len(batch), n), dtype=torch.long)
    for i, b in enumerate(batch):
        L = len(b["input_ids"])
        ids[i, :L] = torch.tensor(b["input_ids"])
        lab[i, :L] = torch.tensor(b["labels"])
        att[i, :L] = 1
    return {"input_ids": ids, "labels": lab, "attention_mask": att}


def cpu_smoke(cfg: dict, train_path: str, out: Path) -> int:
    import torch
    from peft import LoraConfig, get_peft_model
    from transformers import AutoModelForCausalLM, AutoTokenizer

    s = cfg["cpu_smoke"]
    torch.manual_seed(1)
    torch.set_num_threads(int(s["threads"]))
    base = str(ROOT / s["base_model"])
    tok = AutoTokenizer.from_pretrained(base)
    rows = load_examples(train_path)
    if not rows:
        print("cpu-smoke: train file is empty", file=sys.stderr)
        return 2
    n = int(s["examples"])
    picked = [rows[i % len(rows)] for i in range(n)]       # cycle if fewer real examples than requested
    ds = ChatDataset(picked, tok, int(s["max_seq_len"]))
    model = AutoModelForCausalLM.from_pretrained(base, torch_dtype=torch.float32)
    lc = s["lora"]
    model = get_peft_model(model, LoraConfig(r=lc["r"], lora_alpha=lc["alpha"], lora_dropout=lc["dropout"],
                                             target_modules=lc["target_modules"], task_type="CAUSAL_LM"))
    trainable = sum(p.numel() for p in model.parameters() if p.requires_grad)
    opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=float(s["learning_rate"]))
    model.train()
    limit = float(s["time_limit_min"]) * 60
    t0 = time.monotonic()
    losses = []
    steps = int(s["max_steps"])
    for step in range(steps):
        batch = collate([ds[step % len(ds)]], tok.pad_token_id or 0)
        loss = model(**batch).loss
        loss.backward()
        opt.step()
        opt.zero_grad()
        losses.append(float(loss))
        el = time.monotonic() - t0
        print(f"step {step + 1}/{steps} loss {losses[-1]:.4f} tokens {batch['input_ids'].shape[1]} elapsed {el:.0f}s", flush=True)
        if not math.isfinite(losses[-1]):
            print("cpu-smoke: non-finite loss", file=sys.stderr)
            return 1
        if el > limit:
            print(f"cpu-smoke: time limit {limit / 60:.0f} min reached after {step + 1} steps")
            break
    out.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(out / "adapter")
    tok.save_pretrained(out / "adapter")
    summary = {"mode": "cpu-smoke", "base_model": s["base_model"], "real_examples": len(rows), "examples_used": n,
               "cycled": len(rows) < n, "truncated": ds.truncated, "trainable_params": trainable,
               "steps": len(losses), "first_loss": losses[0], "last_loss": losses[-1],
               "mean_first5": sum(losses[:5]) / min(5, len(losses)), "mean_last5": sum(losses[-5:]) / min(5, len(losses)),
               "seconds": round(time.monotonic() - t0, 1), "adapter": str(out / "adapter")}
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary))
    return 0


def pick_precision(capability: tuple[int, int]) -> str:
    """bf16 needs native support (compute capability >= 8.0: A100, RTX 30xx and newer). Older GPUs such as the T4
    (7.5) use fp16 for the 4-bit compute dtype and for mixed precision. Every other setting is unchanged."""
    return "bf16" if capability[0] >= 8 else "fp16"


def precision_plan(capability: tuple[int, int], quant: dict) -> dict:
    """Precision settings for gpu_train (pure; no torch needed, so it is unit-tested on the laptop).

    bf16 GPUs: the config's bnb_4bit_compute_dtype + bf16 autocast (no loss scaling needed).
    fp16 GPUs (T4): bnb_4bit_compute_dtype float16 (NEVER bfloat16) + fp16 autocast with dynamic loss scaling
    (the Trainer's accelerate GradScaler; checked by check_fp16_ready before training starts).
    """
    if pick_precision(capability) == "bf16":
        return {"precision": "bf16", "compute_dtype": str(quant["bnb_4bit_compute_dtype"]), "bf16": True, "fp16": False,
                "loss_scaling": False}
    return {"precision": "fp16", "compute_dtype": "float16", "bf16": False, "fp16": True, "loss_scaling": True}


def check_fp16_ready(model, trainer, plan: dict) -> None:
    """fp16 mixed precision needs dynamic loss scaling (a GradScaler) and fp32 trainable (LoRA) weights, or
    gradients underflow / GradScaler refuses to unscale fp16 gradients. Fail before any GPU time is spent."""
    if not plan["fp16"]:
        return
    if getattr(getattr(trainer, "accelerator", None), "scaler", None) is None:
        raise RuntimeError("fp16 mixed precision without a GradScaler: loss scaling is off")
    bad = [n for n, p in model.named_parameters() if p.requires_grad and str(p.dtype) != "torch.float32"]
    if bad:
        raise RuntimeError(f"fp16 AMP needs fp32 trainable weights; {len(bad)} are not (e.g. {bad[0]})")


def gpu_train(cfg: dict, train_path: str, val_path: str | None, out: Path) -> int:
    import torch
    if not torch.cuda.is_available():
        raise NotImplementedError("requires GPU PC: no CUDA device (see docs/PC_HANDOFF.md); use --cpu-smoke on the laptop")
    if str(cfg["base_model"]) == "OPEN":
        raise SystemExit("train/qlora_config.yaml: base_model is OPEN (G3) — Kirito must choose the student model")
    import peft
    import transformers
    from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
    from transformers import (AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig, Trainer,
                              TrainingArguments)
    q, lc, t = cfg["quantization"], cfg["lora"], cfg["training"]
    cap = tuple(torch.cuda.get_device_capability(0))
    plan = precision_plan(cap, q)
    compute_dtype = getattr(torch, plan["compute_dtype"])     # float16 on a T4, the config's dtype on bf16 GPUs
    t0 = time.monotonic()
    rev = cfg.get("base_revision")      # pinned HF snapshot (ignored for a local directory)
    tok = AutoTokenizer.from_pretrained(cfg["base_model"], revision=rev)
    bnb = BitsAndBytesConfig(load_in_4bit=q["load_in_4bit"], bnb_4bit_quant_type=q["bnb_4bit_quant_type"],
                             bnb_4bit_use_double_quant=q["bnb_4bit_use_double_quant"],
                             bnb_4bit_compute_dtype=compute_dtype)
    model = AutoModelForCausalLM.from_pretrained(cfg["base_model"], revision=rev, quantization_config=bnb,
                                                 device_map="auto")
    model = prepare_model_for_kbit_training(model)
    model = get_peft_model(model, LoraConfig(r=lc["r"], lora_alpha=lc["alpha"], lora_dropout=lc["dropout"],
                                             target_modules=lc["target_modules"], task_type="CAUSAL_LM"))
    tr = ChatDataset(load_examples(train_path), tok, int(t["max_seq_len"]))
    va = ChatDataset(load_examples(val_path), tok, int(t["max_seq_len"])) if val_path else None
    args = TrainingArguments(output_dir=str(out), num_train_epochs=t["epochs"], learning_rate=float(t["learning_rate"]),
                             lr_scheduler_type=t["lr_scheduler"], warmup_ratio=t["warmup_ratio"],
                             per_device_train_batch_size=t["per_device_batch_size"],
                             gradient_accumulation_steps=t["grad_accum"], seed=t["seed"],
                             bf16=plan["bf16"], fp16=plan["fp16"],
                             eval_strategy="steps" if va else "no", eval_steps=t["eval_every_steps"],
                             save_steps=t["save_every_steps"], logging_steps=10, report_to=[])
    trainer = Trainer(model=model, args=args, train_dataset=tr, eval_dataset=va,
                      data_collator=lambda b: collate(b, tok.pad_token_id or 0))
    check_fp16_ready(model, trainer, plan)                    # loss scaling on + fp32 LoRA weights (fp16 only)
    res = trainer.train()
    ev = trainer.evaluate() if va else {}
    model.save_pretrained(out / "adapter")
    tok.save_pretrained(out / "adapter")
    try:
        import bitsandbytes
        bnb_version = bitsandbytes.__version__
    except Exception:   # noqa: BLE001 — version is informational only
        bnb_version = None
    summary = {"mode": "gpu-qlora", "base_model": cfg["base_model"], "base_revision": rev, "precision": plan["precision"],
               "compute_dtype": str(compute_dtype).replace("torch.", ""), "loss_scaling": plan["loss_scaling"],
               "gpu": torch.cuda.get_device_name(0),
               "capability": list(cap), "train_examples": len(tr), "val_examples": len(va) if va else 0,
               "truncated": {"train": tr.truncated, "val": va.truncated if va else 0},
               "global_steps": res.global_step, "train_loss": res.training_loss, "eval_loss": ev.get("eval_loss"),
               "seconds": round(time.monotonic() - t0, 1),
               "versions": {"torch": torch.__version__, "cuda": torch.version.cuda, "transformers": transformers.__version__,
                            "peft": peft.__version__, "bitsandbytes": bnb_version},
               "adapter": str(out / "adapter")}
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(ROOT / "train" / "qlora_config.yaml"))
    ap.add_argument("--train", required=True)
    ap.add_argument("--val")
    ap.add_argument("--out", required=True)
    ap.add_argument("--cpu-smoke", action="store_true")
    a = ap.parse_args(argv)
    cfg = yaml.safe_load(Path(a.config).read_text())
    if a.cpu_smoke:
        return cpu_smoke(cfg, a.train, Path(a.out))
    return gpu_train(cfg, a.train, a.val, Path(a.out))


if __name__ == "__main__":
    sys.exit(main())
