#!/usr/bin/env bash
# Build llama.cpp (CPU only, pinned commit) into third_party/llama.cpp/build. No root. Long: run detached:
#   systemd-run --user --unit=forge-llamacpp-build --working-directory=$HOME/forge-mini -- bash setup/build_llamacpp.sh
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
COMMIT="${LLAMACPP_COMMIT:-4783b1145c7073bb809f4c282ff4853cbfe42954}"
D="$ROOT/third_party/llama.cpp"
mkdir -p "$ROOT/runs/logs"
exec > >(tee -a "$ROOT/runs/logs/llamacpp_build.log") 2>&1
echo "start $(date -Iseconds) commit $COMMIT"
if [[ ! -d "$D/.git" ]] || [[ "$(git -C "$D" rev-parse HEAD)" != "$COMMIT" ]]; then
  rm -rf "$D"; mkdir -p "$D"
  git -C "$D" init -q
  git -C "$D" fetch -q --depth 1 https://github.com/ggml-org/llama.cpp.git "$COMMIT"
  git -C "$D" -c advice.detachedHead=false checkout -q FETCH_HEAD
fi
[[ "$(git -C "$D" rev-parse HEAD)" == "$COMMIT" ]]
cmake -S "$D" -B "$D/build" -G Ninja -DCMAKE_BUILD_TYPE=Release -DGGML_NATIVE=ON -DGGML_CUDA=OFF \
      -DLLAMA_CURL=OFF -DBUILD_SHARED_LIBS=OFF -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF
cmake --build "$D/build" --target llama-server llama-quantize llama-cli -j "${JOBS:-10}"
"$D/build/bin/llama-server" --version 2>&1 | head -2
echo "done $(date -Iseconds)"
