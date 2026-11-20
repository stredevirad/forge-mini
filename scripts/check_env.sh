#!/usr/bin/env bash
# M0 environment report. Read-only. Never uses sudo; never prints secret contents.
set -u
yn() { if eval "$1" >/dev/null 2>&1; then echo yes; else echo no; fi; }
echo "== FORGE-Mini environment report ($(date -Iseconds))"
echo "kernel:        $(uname -sr)"
echo "os:            $(. /etc/os-release; echo "$PRETTY_NAME")"
echo "wsl2:          $(grep -qi microsoft-standard-WSL2 /proc/version && echo yes || echo no)"
echo "user:          $(id -un) (uid $(id -u))"
echo "nproc:         $(nproc)"
echo "mem total:     $(free -g | awk '/^Mem:/{print $2" GiB"}')  swap: $(free -g | awk '/^Swap:/{print $2" GiB"}')"
echo "df /:          $(df -h / | awk 'NR==2{print $3" used / "$2" (virtual disk max)"}')"
echo "forge-mini:    $(du -sh "$HOME/forge-mini" 2>/dev/null | cut -f1)"
echo "nvidia-smi:    $(command -v nvidia-smi >/dev/null && echo PRESENT || echo absent)"
r=$(cat /proc/sys/vm/mmap_rnd_bits); echo "mmap_rnd_bits: $r $([ "$r" -le 30 ] && echo '(ok for ASan)' || echo '(TOO HIGH for ASan; Kirito must set <=30)')"
if command -v sudo >/dev/null; then echo "sudo -n:       $(sudo -n true 2>/dev/null && echo 'WORKS WITHOUT PASSWORD (unsafe)' || echo 'needs password')"; else echo "sudo:          not installed"; fi
echo "systemd PID1:  $(ps -p 1 -o comm= 2>/dev/null)"
echo "systemd-run --user: $(yn 'systemd-run --user --scope -q -- true')"
echo "bwrap:         $(command -v bwrap || echo absent)"
echo "/mnt/c visible: $([ -d /mnt/c/Windows ] && echo yes || echo no)"
echo "interop:       $(head -1 /proc/sys/fs/binfmt_misc/WSLInterop 2>/dev/null || echo off)"
s="$HOME/.config/forge-mini/secrets.env"
echo "secrets.env:   $([ -f "$s" ] && echo "present, mode $(stat -c %a "$s")" || echo missing)"
echo "repo_url:      $([ -f "$HOME/.config/forge-mini/repo_url" ] && echo present || echo missing)"
for t in git gh clang jq wget ninja cmake python3; do printf '%-14s %s\n' "$t:" "$(command -v $t || echo absent)"; done
v=$(ls /usr/bin/clang-[0-9]* 2>/dev/null | sort -V | tail -1); echo "clang-N:       ${v:-absent}"
