#!/usr/bin/env bash
# Start/stop the local stand-in teacher (llama-server) as a systemd user unit.
#   scripts/serve_local.sh start [model.gguf] | stop | status
# Serves: llama-server --jinja -c ${FORGE_CTX:-8192} -np 2 -t 8 --port 8080 (MASTER M5; per-slot context = ctx/2).
# While it runs, gate workers <= 3 (Rule 16).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
UNIT=forge-llama-server
BIN="$ROOT/third_party/llama.cpp/build/bin/llama-server"
case "${1:-status}" in
  start)
    model="${2:-$ROOT/models/Qwen2.5-Coder-1.5B-Instruct-GGUF/qwen2.5-coder-1.5b-instruct-q4_k_m.gguf}"
    [[ -x "$BIN" ]] || { echo "llama-server not built (setup/build_llamacpp.sh)" >&2; exit 1; }
    [[ -f "$model" ]] || { echo "model missing: $model" >&2; exit 1; }
    systemctl --user stop "$UNIT" 2>/dev/null || true
    systemctl --user reset-failed "$UNIT" 2>/dev/null || true
    mkdir -p "$ROOT/runs/logs"
    systemd-run --user --unit="$UNIT" --working-directory="$ROOT" -p MemoryMax=4G \
      -p StandardOutput=append:"$ROOT/runs/logs/llama_server.log" -p StandardError=append:"$ROOT/runs/logs/llama_server.log" \
      -- "$BIN" -m "$model" --jinja -c "${FORGE_CTX:-8192}" -np 2 -t 8 --host 127.0.0.1 --port 8080
    for i in $(seq 1 120); do
      if curl -sf http://127.0.0.1:8080/health >/dev/null; then echo "llama-server up after ${i}s"; exit 0; fi
      sleep 1
    done
    echo "llama-server did not become healthy" >&2; tail -20 "$ROOT/runs/logs/llama_server.log" >&2; exit 1 ;;
  stop) systemctl --user stop "$UNIT" 2>/dev/null && echo stopped || echo "not running" ;;
  status) systemctl --user is-active "$UNIT" || true; curl -s http://127.0.0.1:8080/health || true; echo ;;
esac
