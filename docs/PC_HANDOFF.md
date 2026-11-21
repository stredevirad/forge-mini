# PC_HANDOFF — training on the GPU PC

Short checklist for running the real QLoRA training on the GPU PC. Everything here was written and smoke-tested
on the laptop (M6) except the GPU path itself, which can only run on the PC.

## 0. Before you start (needs Kirito)
- [x] **G3 decided (Kirito, 2026-11-21):** student = `Qwen/Qwen2.5-Coder-1.5B-Instruct` (set in `train/qlora_config.yaml`). No 7B.
- [ ] The 405B day is done and `data/405b/` has `gen_teacher.jsonl` + `gate_teacher.jsonl` (see SERVER_DAY.md).
- [ ] NVIDIA driver + CUDA runtime installed on the PC by Kirito (the agent never installs CUDA/drivers).

## 1. Get the repo and data onto the PC
```
git clone https://github.com/stredevirad/forge-mini.git && cd forge-mini
# copy data/405b/ and data/functions.jsonl from the laptop (they're gitignored), e.g. with scp/rsync
bash setup/python_env.sh                     # .venv (inventory/gate/dataset deps)
```

## 2. Build the dataset (same code as the laptop)
```
make dataset DATASET_RUNS="data/405b" DATASET_OUT=data/dataset
cat data/dataset/stats.json                  # kept_train / kept_val / duplicate / gate_fail counts
```
Only `teacher`-condition passes from train/dev functions are kept; held-out functions and eval conditions are refused.

## 3. GPU training env (on the PC, NOT the laptop)
```
python3 -m venv .venv-gpu
.venv-gpu/bin/pip install torch==2.5.1 --index-url https://download.pytorch.org/whl/cu124   # CUDA build: PC only
.venv-gpu/bin/pip install -r requirements-train.txt bitsandbytes==0.44.1
.venv-gpu/bin/python -c "import torch; assert torch.cuda.is_available(); print(torch.cuda.get_device_name())"
```

## 4. Train
```
.venv-gpu/bin/python train/train_qlora.py --train data/dataset/train.jsonl --val data/dataset/val.jsonl \
    --out runs/train/<student>-v1
```
- Hyper-parameters: `train/qlora_config.yaml` (r=16, alpha=32, 3 epochs, lr 2e-4 cosine, 4-bit NF4, bf16).
- The loss is computed on the assistant turn only. Without CUDA the script stops with `NotImplementedError: requires GPU PC`.

## 5. Export to GGUF and serve
```
FORGE_CONVERT_PY=.venv-gpu/bin/python bash setup/build_llamacpp.sh      # if llama.cpp isn't built on the PC
FORGE_CONVERT_PY=.venv-gpu/bin/python bash train/export_gguf.sh --base <hf base dir> \
    --adapter runs/train/<student>-v1/adapter --out models/<student>-v1-q4_k_m.gguf
bash scripts/serve_local.sh start models/<student>-v1-q4_k_m.gguf
```
`export_gguf.sh` = peft merge → `convert_hf_to_gguf.py` (f16) → `llama-quantize Q4_K_M` (tested on the laptop with the
untuned 0.5B model and the CPU-smoke adapter; both load in llama-server).

## 6. Eval (M7 tooling)
Generate the `tuned` condition for every held-out function with the same eval sampling as `untuned`/`fewshot`
(eval protocol v1.1: 1 greedy sample at T=0 + 5 samples at T=0.8 per function, `config/models.yaml`), gate every
harness, then build the report (see `docs/SERVER_DAY.md` and M7's `make test-eval`).
All conditions in the final fuzz campaign must run on the **same machine**.
