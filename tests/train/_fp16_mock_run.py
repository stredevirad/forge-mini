"""Run train_qlora.gpu_train on the laptop with a faked T4 (capability 7.5) and faked HF/PEFT classes, recording
what the real code passes to BitsAndBytesConfig / TrainingArguments. Executed by tests/train/test_fp16_path.py in
.venv-train (needs torch). Usage: _fp16_mock_run.py <repo_root> <tmp_dir> <capability "7,5"> <scaler: on|off>"""
import importlib.util
import json
import sys
import types
from pathlib import Path

import peft
import torch
import transformers
import yaml

root, tmp, cap, scaler = Path(sys.argv[1]), Path(sys.argv[2]), tuple(map(int, sys.argv[3].split(","))), sys.argv[4]
spec = importlib.util.spec_from_file_location("train_qlora", root / "train" / "train_qlora.py")
tq = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tq)
seen: dict = {"train_called": False}

torch.cuda.is_available = lambda: True
torch.cuda.get_device_capability = lambda i=0: cap
torch.cuda.get_device_name = lambda i=0: "Fake T4" if cap < (8, 0) else "Fake A100"


class Param:
    def __init__(self, dtype, grad):
        self.dtype, self.requires_grad = dtype, grad


class FakeModel:
    def named_parameters(self):
        return [("base.weight", Param(torch.uint8, False)), ("lora_A.weight", Param(torch.float32, True))]

    def save_pretrained(self, d):
        Path(d).mkdir(parents=True, exist_ok=True)


class FakeTok:
    pad_token_id = 0

    def save_pretrained(self, d):
        Path(d).mkdir(parents=True, exist_ok=True)


class FakeDataset:
    def __init__(self, rows, tok, max_len):
        self.items, self.truncated = rows, 0

    def __len__(self):
        return len(self.items)


def bnb_config(**kw):
    seen["bnb"] = {k: str(v) for k, v in kw.items()}
    return kw


def training_args(**kw):
    seen["args"] = {"fp16": kw["fp16"], "bf16": kw["bf16"]}
    return types.SimpleNamespace(**kw)


class FakeTrainer:
    def __init__(self, model, args, **kw):
        self.accelerator = types.SimpleNamespace(scaler=object() if scaler == "on" else None)

    def train(self):
        seen["train_called"] = True
        return types.SimpleNamespace(global_step=1, training_loss=1.0)

    def evaluate(self):
        return {"eval_loss": 1.0}


transformers.AutoTokenizer = types.SimpleNamespace(from_pretrained=lambda *a, **k: FakeTok())
transformers.AutoModelForCausalLM = types.SimpleNamespace(from_pretrained=lambda *a, **k: FakeModel())
transformers.BitsAndBytesConfig = bnb_config
transformers.TrainingArguments = training_args
transformers.Trainer = FakeTrainer
peft.prepare_model_for_kbit_training = lambda m: m
peft.get_peft_model = lambda m, c: m
tq.ChatDataset = FakeDataset

(tmp / "train.jsonl").write_text('{"x": 1}\n')
cfg = yaml.safe_load((root / "train" / "qlora_config.yaml").read_text())
try:
    tq.gpu_train(cfg, str(tmp / "train.jsonl"), None, tmp / "out")
    seen["error"] = None
    seen["summary"] = json.loads((tmp / "out" / "summary.json").read_text())
except RuntimeError as e:
    seen["error"] = str(e)
print("SEEN " + json.dumps(seen, sort_keys=True))
