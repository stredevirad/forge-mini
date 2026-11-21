#!/usr/bin/env bash
# Create .venv-train (CPU-only torch + training-prep deps). Long on slow PyPI: run detached:
#   systemd-run --user --unit=forge-train-env --working-directory=$HOME/forge-mini -- bash setup/train_env.sh
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
mkdir -p runs/logs
exec > >(tee -a runs/logs/train_env.log) 2>&1
echo "start $(date -Iseconds)"
[[ -x .venv-train/bin/python ]] || python3 -m venv .venv-train
.venv-train/bin/pip install --progress-bar off --upgrade pip==24.3.1
.venv-train/bin/pip install --progress-bar off -r requirements-torch.txt
# bitsandbytes is for the GPU QLoRA path only: never installed in the laptop's CPU env (MASTER Rule 10 spirit)
grep -v '^bitsandbytes' requirements-train.txt > runs/requirements-train.laptop.txt
.venv-train/bin/pip install --progress-bar off -r runs/requirements-train.laptop.txt
.venv-train/bin/python - <<'PY'
import torch, transformers, peft
assert not torch.cuda.is_available() and "+cpu" in torch.__version__, torch.__version__
print("train env ok", torch.__version__, transformers.__version__, peft.__version__)
PY
echo "done $(date -Iseconds)"
