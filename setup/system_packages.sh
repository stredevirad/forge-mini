#!/usr/bin/env bash
# FORGE-Mini system packages (MASTER A10). Kirito runs this himself; the agent never does.
# Usage: bash ~/forge-mini/setup/system_packages.sh   (asks for sudo password if not root)
set -euo pipefail
LLVM_N="${LLVM_N:-23}"        # apt.llvm.org current stable major (SPEC E1); override: LLVM_N=xx bash ...
SUDO=""; [ "$(id -u)" -ne 0 ] && SUDO="sudo"

echo ">> 1/4 base prerequisites (llvm.sh needs these)"
$SUDO apt-get update
$SUDO apt-get install -y wget gnupg lsb-release software-properties-common ca-certificates

echo ">> 2/4 apt.llvm.org LLVM $LLVM_N via llvm.sh"
tmp="$(mktemp -d)"
wget -qO "$tmp/llvm.sh" https://apt.llvm.org/llvm.sh
echo "   downloaded llvm.sh to $tmp/llvm.sh (inspect it if you like before continuing)"
$SUDO bash "$tmp/llvm.sh" "$LLVM_N"
rm -rf "$tmp"

echo ">> 3/4 SPEC E1 toolchain packages"
$SUDO apt-get install -y "clang-$LLVM_N" "lld-$LLVM_N" "llvm-$LLVM_N" "libclang-rt-$LLVM_N-dev" "libfuzzer-$LLVM_N-dev"

echo ">> 4/4 sandbox + build + tooling"
$SUDO apt-get install -y bubblewrap cmake ninja-build python3-venv python3-dev git gh jq curl build-essential

echo ">> versions"
"clang-$LLVM_N" --version | head -1
bwrap --version
echo "Done. Tell the agent: \"packages installed, run M1\"."
