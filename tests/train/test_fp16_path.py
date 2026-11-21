"""fp16 path (T4, compute capability 7.5): the 4-bit compute dtype is float16 (never bfloat16) and fp16 mixed
precision runs with dynamic loss scaling. Pure functions are tested directly; gpu_train itself is run with a faked
T4 and faked HF/PEFT classes in .venv-train (no GPU, no model download)."""
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace
import importlib.util

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
TRAIN_PY = ROOT / ".venv-train" / "bin" / "python"
CFG = yaml.safe_load((ROOT / "train" / "qlora_config.yaml").read_text())


def tq():
    spec = importlib.util.spec_from_file_location("train_qlora", ROOT / "train" / "train_qlora.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_t4_plan_is_float16_for_both():
    assert CFG["quantization"]["bnb_4bit_compute_dtype"] == "bfloat16"      # the config asks for bf16 ...
    plan = tq().precision_plan((7, 5), CFG["quantization"])                  # ... but a T4 can't do it natively
    assert plan == {"precision": "fp16", "compute_dtype": "float16", "bf16": False, "fp16": True, "loss_scaling": True}


@pytest.mark.parametrize("cap", [(8, 0), (8, 6), (8, 9), (9, 0)])
def test_bf16_gpus_keep_the_config(cap):
    plan = tq().precision_plan(cap, CFG["quantization"])
    assert plan["compute_dtype"] == "bfloat16" and plan["bf16"] and not plan["fp16"] and not plan["loss_scaling"]


def P(dtype, grad=True):
    return SimpleNamespace(dtype=dtype, requires_grad=grad)


def model(*params):
    return SimpleNamespace(named_parameters=lambda: list(params))


def test_check_fp16_ready():
    m = tq()
    fp16 = m.precision_plan((7, 5), CFG["quantization"])
    ok_model = model(("base", P("torch.uint8", False)), ("lora_A", P("torch.float32")))
    m.check_fp16_ready(ok_model, SimpleNamespace(accelerator=SimpleNamespace(scaler=object())), fp16)
    with pytest.raises(RuntimeError, match="loss scaling is off"):
        m.check_fp16_ready(ok_model, SimpleNamespace(accelerator=SimpleNamespace(scaler=None)), fp16)
    with pytest.raises(RuntimeError, match="fp32 trainable"):
        m.check_fp16_ready(model(("lora_A", P("torch.float16"))),
                           SimpleNamespace(accelerator=SimpleNamespace(scaler=object())), fp16)
    m.check_fp16_ready(ok_model, SimpleNamespace(), m.precision_plan((8, 0), CFG["quantization"]))   # bf16: no-op


def run_mock(tmp_path, cap, scaler):
    if not TRAIN_PY.exists():
        pytest.skip(".venv-train missing")
    r = subprocess.run([str(TRAIN_PY), str(ROOT / "tests" / "train" / "_fp16_mock_run.py"), str(ROOT), str(tmp_path),
                        cap, scaler], capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-3000:]
    return json.loads(next(l for l in r.stdout.splitlines() if l.startswith("SEEN "))[5:])


def test_gpu_train_on_faked_t4_uses_float16_and_loss_scaling(tmp_path):
    seen = run_mock(tmp_path, "7,5", "on")
    assert seen["error"] is None and seen["train_called"]
    assert seen["bnb"]["bnb_4bit_compute_dtype"] == "torch.float16"
    assert seen["args"] == {"fp16": True, "bf16": False}
    s = seen["summary"]
    assert (s["precision"], s["compute_dtype"], s["loss_scaling"]) == ("fp16", "float16", True)


def test_gpu_train_refuses_fp16_without_scaler(tmp_path):
    seen = run_mock(tmp_path, "7,5", "off")
    assert "loss scaling is off" in seen["error"] and not seen["train_called"]


def test_gpu_train_on_faked_a100_keeps_bf16(tmp_path):
    seen = run_mock(tmp_path, "8,0", "off")
    assert seen["error"] is None and seen["bnb"]["bnb_4bit_compute_dtype"] == "torch.bfloat16"
    assert seen["args"] == {"fp16": False, "bf16": True}
