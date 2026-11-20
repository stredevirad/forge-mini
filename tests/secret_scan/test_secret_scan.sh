#!/usr/bin/env bash
# Tests tools/secret_scan.sh. Dummy secrets are BUILT AT RUNTIME; no token-shaped
# string is ever stored in a file in this repo.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
SCAN="$ROOT/tools/secret_scan.sh"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
pass=0; fail=0
rep() { printf '%s' "$1"; for ((i=1;i<$2;i++)); do printf '%s' "$1"; done; }
check() {  # name expected_exit file
  "$SCAN" "$3" >/dev/null 2>&1; local rc=$?
  if [[ $rc -eq $2 ]]; then echo "ok   $1"; pass=$((pass+1)); else echo "FAIL $1 (exit $rc, want $2)"; fail=$((fail+1)); fi
}

p1="github""_pat_"; printf 'x=%s%s\n' "$p1" "$(rep A 60)" > "$TMP/a";   check "blocks fine-grained PAT shape" 1 "$TMP/a"
p2="gh""p_";        printf 'x=%s%s\n' "$p2" "$(rep b 36)" > "$TMP/b";   check "blocks classic gh token shape" 1 "$TMP/b"
k="PRIVATE"" KEY";  printf -- '-----BEGIN RSA %s-----\n' "$k" > "$TMP/c"; check "blocks private key header" 1 "$TMP/c"
printf 'bot=%s:%s\n' "$(rep 1 9)" "$(rep Z 35)" > "$TMP/d";           check "blocks Telegram bot token shape" 1 "$TMP/d"
printf 'prefix only: %s ...\n' "$p1" > "$TMP/e";                       check "allows bare prefix" 0 "$TMP/e"
check "MASTER.md passes" 0 "$ROOT/MASTER.md"
for f in "$ROOT"/docs/*.md "$ROOT/CLAUDE.md" "$ROOT/README.md"; do check "$(basename "$f") passes" 0 "$f"; done

# hook mode: staged dummy secret must be blocked in a throwaway repo
( cd "$TMP" && git init -q hook && cd hook && git config user.email t@t && git config user.name t \
  && printf 'x=%s%s\n' "$p1" "$(rep A 60)" > s.txt && git add s.txt && "$SCAN" --staged >/dev/null 2>&1 ); rc=$?
if [[ $rc -eq 1 ]]; then echo "ok   hook mode blocks staged secret"; pass=$((pass+1)); else echo "FAIL hook mode (exit $rc)"; fail=$((fail+1)); fi

echo "secret_scan tests: $pass passed, $fail failed"
[[ $fail -eq 0 ]]
