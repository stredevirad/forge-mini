#!/usr/bin/env bash
# Export a (optionally LoRA-merged) HF model to GGUF Q4_K_M:
#   merge adapter (peft) -> convert_hf_to_gguf.py (f16) -> llama-quantize Q4_K_M
# Usage: train/export_gguf.sh --base <hf_dir> [--adapter <adapter_dir>] --out <file.gguf>
# Uses .venv-train (or $FORGE_CONVERT_PY) and the pinned llama.cpp in third_party/llama.cpp.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LC="$ROOT/third_party/llama.cpp"
PY="${FORGE_CONVERT_PY:-$ROOT/.venv-train/bin/python}"
BASE=""; ADAPTER=""; OUT=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --base) BASE="$2"; shift 2 ;; --adapter) ADAPTER="$2"; shift 2 ;; --out) OUT="$2"; shift 2 ;;
    *) echo "unknown arg $1" >&2; exit 2 ;;
  esac
done
[[ -n "$BASE" && -n "$OUT" ]] || { echo "usage: $0 --base DIR [--adapter DIR] --out FILE.gguf" >&2; exit 2; }
[[ -x "$LC/build/bin/llama-quantize" ]] || { echo "llama-quantize missing: run setup/build_llamacpp.sh" >&2; exit 1; }
WORK="$(mktemp -d "$ROOT/runs/export.XXXX")"; trap 'rm -rf "$WORK"' EXIT
SRC="$BASE"
if [[ -n "$ADAPTER" ]]; then
  echo "== merge adapter $ADAPTER into $BASE"
  "$PY" - "$BASE" "$ADAPTER" "$WORK/merged" <<'PY'
import sys, torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer
base, adapter, out = sys.argv[1:]
m = AutoModelForCausalLM.from_pretrained(base, torch_dtype=torch.float16)
m = PeftModel.from_pretrained(m, adapter).merge_and_unload()
m.save_pretrained(out, safe_serialization=True)
AutoTokenizer.from_pretrained(base).save_pretrained(out)
print("merged ->", out)
PY
  SRC="$WORK/merged"
fi
echo "== convert $SRC -> f16 GGUF"
PYTHONPATH="$LC/gguf-py${PYTHONPATH:+:$PYTHONPATH}" "$PY" "$LC/convert_hf_to_gguf.py" "$SRC" --outtype f16 --outfile "$WORK/model-f16.gguf"
echo "== quantize Q4_K_M -> $OUT"
mkdir -p "$(dirname "$OUT")"
"$LC/build/bin/llama-quantize" "$WORK/model-f16.gguf" "$OUT" Q4_K_M
ls -la "$OUT"
