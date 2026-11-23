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
It prints the dataset report (rows, functions covered and gate pass rate per library; train/val counts) and refuses
to write anything below `min_train_rows: 100` / `min_functions_covered: 30` (`config/dataset.yaml`, DECIDED).
405b_day.sh already builds it (with one extra teacher pass if needed); this rebuilds it.
Only `teacher`-condition passes from train/dev functions are kept; held-out functions and eval conditions are refused.

## 3. GPU training env (on the PC, NOT the laptop)
```
python3 -m venv .venv-gpu
.venv-gpu/bin/pip install torch==2.5.1 --index-url https://download.pytorch.org/whl/cu124   # CUDA build: PC only
.venv-gpu/bin/pip install -r requirements-train.txt          # includes bitsandbytes==0.50.2 (GPU only)
.venv-gpu/bin/python -c "import torch; assert torch.cuda.is_available(); print(torch.cuda.get_device_name())"
```

## 4. Train
> **No GPU PC?** Run the same training on a free Colab/Kaggle T4 with `train/colab_train.ipynb`: see **M6b** at the end.

```
.venv-gpu/bin/python train/train_qlora.py --train data/dataset/train.jsonl --val data/dataset/val.jsonl \
    --out runs/train/<student>-v1
```
- Hyper-parameters: `train/qlora_config.yaml` (r=16, alpha=32, 3 epochs, lr 2e-4 cosine, 4-bit NF4, bf16). On GPUs
  without native bf16 (compute capability < 8, e.g. T4): float16 compute dtype + fp16 mixed precision with dynamic
  loss scaling. The run writes `summary.json` (precision, compute dtype, loss scaling, versions, losses).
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

## 6. Final eval — the ONLY held-out run, one command (DECISIONS D-2026-11-22-5, D-2026-11-23-1)
All four conditions (teacher_ref, untuned, fewshot, tuned) on the 15 held-out functions, once: frozen prompt
`harness_v2`, gate v3, eval sampling from `config/models.yaml` (1 greedy at T=0 + 5 at T=0.8 per function), and the
fuzz campaign (3 × 5 min per passing harness, every condition on this one machine). Run it on the machine that will
run the whole campaign.

1. **Fill `config/student.tuned.yaml`:** `model_file` = the tuned GGUF from step 5 (or M6b step 5), `model_sha256` =
   `sha256sum <that file>`. Both are `OPEN` until then and the script refuses while either is.
2. **Check** (runs nothing, changes nothing, lists every reason it would refuse):
   ```
   FORGE_FINAL_EVAL=1 bash scripts/final_eval.sh --check
   ```
   It refuses without `FORGE_FINAL_EVAL=1`; while the tuned GGUF is OPEN, missing, or has the wrong SHA-256 (or is the
   untuned file); without the 405B day's SEALED record for `data/405b/sealed/gen_teacher_ref.jsonl` in
   `docs/DECISIONS.md`, or if that file's hash changed; if the prompt files differ from tag `harness_v2`; if the gate
   isn't v3; if the held-out set isn't the frozen 15; with a campaign other than 3 × 300 s; with more than 4 workers.
3. **Run** it detached (hours, mostly the campaign; it prints its own estimate). Resumable: if anything stops it,
   run the same command again and finished work is skipped.
   ```
   systemd-run --user --unit=forge-final-eval --working-directory=$HOME/forge-mini --setenv=FORGE_FINAL_EVAL=1 \
     -p StandardOutput=append:$HOME/forge-mini/runs/logs/final_eval.log \
     -p StandardError=append:$HOME/forge-mini/runs/logs/final_eval.log -- bash scripts/final_eval.sh
   tail -f runs/logs/final_eval.log
   ```
   What it runs, in order: untuned + fewshot (`scripts/run_baselines.sh`, `config/student.local.yaml`) → tuned (the
   same script with `config/student.tuned.yaml`) → teacher_ref (`scripts/final_eval_teacher_ref.sh`: verify the
   seal, then gate) → campaign (`forge.evaluate campaign` over every passing harness of all four conditions,
   interleaved) → report (`forge.final_eval`, which refuses unless all four conditions cover the 15 functions with
   the frozen prompt, are fully gated with gate v3, and the campaign is complete on one machine).
4. **Results** in `data/final_eval/`: `results.md` (SPEC E6 table, failure stages per condition incl. "defines
   target/library symbol", campaign table), `final_metrics.json` (gate/prompt/toolchain, models, campaign machine),
   `review.md` (hand-review sheet, 10 per condition), `inputs.jsonl` (hashes of the models and the sealed file used).

Rehearsed end to end on the 13 **dev** functions (2026-11-23): `bash scripts/final_eval.sh --dev` →
`runs/final_eval_rehearsal/`, with the stand-in teacher_ref from `scripts/standin_data.sh` (sealed into its own
rehearsal ledger), the 0.5B CPU-smoke adapter GGUF as "tuned" and a 1 × 10 s campaign. Plumbing only.
The M8 v1/v2 held-out numbers are provisional development numbers.

## M6b. No GPU PC? Train on a free Colab or Kaggle T4 (`train/colab_train.ipynb`)
Same QLoRA config and the same training code as step 4: the notebook embeds `train/qlora_config.yaml` and
`train/train_qlora.py` verbatim and calls the script's `gpu_train`. It is generated by `scripts/build_colab_notebook.py`
(`make colab-notebook`); a test fails if it drifts from those two files. **Not yet run on a GPU**: only parsing and
the CPU data-loading cells were tested on the laptop.

**Precision on a T4:** the T4 (compute capability 7.5) has no native bf16, so `gpu_train` uses float16 there for the
4-bit compute dtype and fp16 mixed precision with dynamic loss scaling (GradScaler; checked before training starts).
On bf16-capable GPUs (capability ≥ 8) nothing changes. All other hyper-parameters are the config's. `summary.json`
records the precision, compute dtype, loss scaling, GPU, package versions and the SHA-256 of both data files.

1. **On the laptop or PC:** build the dataset (step 2) and check it:
   ```
   make dataset DATASET_RUNS="data/405b" DATASET_OUT=data/dataset
   sha256sum data/dataset/train.jsonl data/dataset/val.jsonl     # note these; summary.json must match
   ```
   Only `train.jsonl` and `val.jsonl` leave the machine. They hold training-library functions only. Never upload
   `data/functions.jsonl`, `data/m8/` or anything with held-out functions. The notebook refuses held-out rows anyway.
2. **Open the notebook.**
   - Colab: File → Upload notebook → `train/colab_train.ipynb`; Runtime → Change runtime type → **T4 GPU**.
   - Kaggle: Create → New notebook → File → Import notebook; Settings → Accelerator → **GPU T4** (×1 or ×2; only
     GPU 0 is used), Internet **on**; Add input → upload `train.jsonl` + `val.jsonl` as a private Dataset.
3. **Run all.** Colab shows an upload dialog at step 3: choose `train.jsonl` and `val.jsonl`. The check and
   tokenise cells print row counts, libraries, SHA-256 prefixes and token lengths before any GPU time is used.
   Free-tier sessions can disconnect after a few hours. The 1.5B model with a few thousand examples should
   fit comfortably, but keep the tab open.
4. **Download** `qwen2.5-coder-1.5b-forge-v1-adapter.zip` (Colab downloads it automatically; Kaggle: Output panel).
   It contains `adapter/` and `summary.json`. Training checkpoints are left out.
5. **Back on the laptop or PC:**
   ```
   mkdir -p runs/train/qwen2.5-coder-1.5b-forge-v1 && cd runs/train/qwen2.5-coder-1.5b-forge-v1
   unzip ~/Downloads/qwen2.5-coder-1.5b-forge-v1-adapter.zip && cd -
   cat runs/train/qwen2.5-coder-1.5b-forge-v1/summary.json      # check data_sha256 matches step 1, precision, losses
   bash train/export_gguf.sh --base models/Qwen2.5-Coder-1.5B-Instruct \
       --adapter runs/train/qwen2.5-coder-1.5b-forge-v1/adapter --out models/student/qwen2.5-coder-1.5b-forge-v1-q4_k_m.gguf
   ```
   Then continue with step 6 (eval). The merge + GGUF export runs on the laptop CPU: it's the same pipeline that
   built the untuned M8 model from `models/Qwen2.5-Coder-1.5B-Instruct` @ `2e1fd397`.
