#!/usr/bin/env bash
# Download a pinned file from the official Qwen Hugging Face org and verify SHA-256 (MASTER Rule 11).
# Usage: scripts/fetch_model.sh <repo> <revision> <file> <sha256>
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
repo="$1"; rev="$2"; file="$3"; want="$4"
[[ "$repo" == Qwen/* ]] || { echo "fetch_model: only the official Qwen org is allowed" >&2; exit 1; }
out="$ROOT/models/${repo#Qwen/}/$file"; mkdir -p "$(dirname "$out")"
if [[ -f "$out" ]] && [[ "$(sha256sum "$out" | cut -d' ' -f1)" == "$want" ]]; then echo "fetch_model: $file ok (cached)"; exit 0; fi
curl -fL --retry 5 --retry-delay 5 -C - -o "$out.part" "https://huggingface.co/$repo/resolve/$rev/$file"
got="$(sha256sum "$out.part" | cut -d' ' -f1)"
[[ "$got" == "$want" ]] || { echo "fetch_model: SHA-256 mismatch for $file: $got" >&2; exit 1; }
mv "$out.part" "$out"; echo "fetch_model: $file ok ($got)"
