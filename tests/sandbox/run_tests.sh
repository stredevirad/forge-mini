#!/usr/bin/env bash
# M1 sandbox tests (SPEC E2). Every program is compiled AND run inside tools/sandbox_run.
# A failing limit is reported as FAIL; the test is never weakened to pass.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
SB="$ROOT/tools/sandbox_run"
SRC="$ROOT/tests/sandbox/src"
W="$ROOT/runs/sandbox-tests"
rm -rf "$W"; mkdir -p "$W"
CC="clang-${FORGE_LLVM_N:-23}"
pass=0; fail=0; NOTES=()
ok()   { echo "ok   $1"; pass=$((pass+1)); }
bad()  { echo "FAIL $1"; fail=$((fail+1)); }
note() { echo "note $1"; NOTES+=("$1"); }

job() { local d="$W/$1"; mkdir -p "$d"; cp "$SRC"/*.c "$d/"; echo "$d"; }
build() {  # job_dir out src [flags...]
  local d="$1" o="$2" s="$3"; shift 3
  "$SB" --job "$d" --timeout 90 -- "$CC" "$@" -o "$o" "$s" > "$d/build_$o.log" 2>&1
}

# 0. clang runs inside the sandbox
d=$(job build)
if build "$d" hello net.c -O1; then ok "clang compiles inside sandbox"; else bad "clang compiles inside sandbox"; cat "$d/build_hello.log"; fi

# 1. network blocked (host connectivity checked first so the test is meaningful)
host_net=no; curl -s -m 5 -o /dev/null https://1.1.1.1 && host_net=yes
d=$(job net); build "$d" net net.c -O1
out=$("$SB" --job "$d" --timeout 20 -- ./net 2>&1); rc=$?
if [[ $rc -eq 0 && "$out" == *NET_BLOCKED* ]]; then ok "network blocked (host has network: $host_net)"; else bad "network blocked: rc=$rc $out"; fi

# 2+3. writes outside /work fail; $HOME, /mnt/c, /mnt/d, secrets unreadable
d=$(job fs); build "$d" fs fs.c -O1
out=$("$SB" --job "$d" --timeout 20 -- ./fs 2>&1); rc=$?
echo "$out" | sed 's/^/     /'
if [[ $rc -eq 0 ]]; then ok "filesystem confinement"; else bad "filesystem confinement"; fi

# 4. 4 GiB allocation touching every page is killed (not swapped)
d=$(job mem); build "$d" mem mem.c -O0
swap_before=$(awk '/SwapFree/{print $2}' /proc/meminfo)
t0=$(date +%s); out=$("$SB" --job "$d" --timeout 120 -- ./mem 2>&1); rc=$?; t1=$(date +%s)
swap_after=$(awk '/SwapFree/{print $2}' /proc/meminfo)
if [[ "$out" != *ALLOC_DONE* && $rc -ne 0 && $rc -ne 3 ]]; then
  ok "4 GiB touch killed (rc=$rc, $((t1-t0))s, swap free delta $(( (swap_before-swap_after)/1024 )) MiB)"
else bad "4 GiB touch killed: rc=$rc out=$out"; fi

# 5. fork bomb contained by TasksMax=256
d=$(job fork); build "$d" forkbomb forkbomb.c -O1
out=$("$SB" --job "$d" --timeout 30 -- ./forkbomb 2>&1); rc=$?
n=$(sed -n 's/.*FORK_FAILED after \([0-9]*\).*/\1/p' <<<"$out")
if [[ -n "$n" && "$n" -le 256 ]]; then ok "fork bomb contained ($n children before EAGAIN)"; else bad "fork bomb contained: rc=$rc $out"; fi
# The scope's processes are torn down asynchronously by systemd after sandbox_run returns; under load that can take a
# moment. Wait up to 15 s for them to be gone (still FAILS if any survive longer).
waited=0; leftover=$(pgrep -fc 'forkbomb' || true)
while [[ "$leftover" -ne 0 && $waited -lt 150 ]]; do sleep 0.1; waited=$((waited+1)); leftover=$(pgrep -fc 'forkbomb' || true); done
[[ "$leftover" -eq 0 ]] && ok "no fork-bomb processes left on host (gone after $((waited/10)).$((waited%10))s)" || bad "fork-bomb leftovers after 15s: $leftover"

# 6. sleep 999 killed by the outer timeout
d=$(job sleep)
t0=$(date +%s); "$SB" --job "$d" --timeout 3 -- sleep 999 >/dev/null 2>&1; rc=$?; t1=$(date +%s)
if [[ $((t1-t0)) -le 15 && ( $rc -eq 124 || $rc -eq 137 ) ]]; then ok "sleep 999 killed by timeout (rc=$rc, $((t1-t0))s)"; else bad "sleep timeout: rc=$rc $((t1-t0))s"; fi
pgrep -x 'sleep' -a | grep -q ' 999$' && bad "sleep 999 still running on host" || ok "no sleep 999 left on host"

# 7. host environment absent
d=$(job env)
out=$(FORGE_HOST_PROBE=leak GH_TOKEN=dummy "$SB" --job "$d" --timeout 10 --env ASAN_OPTIONS=detect_leaks=0 -- env 2>&1); rc=$?
names=$(cut -d= -f1 <<<"$out" | sort | tr '\n' ' ')
if [[ "$out" != *FORGE_HOST_PROBE* && "$out" != *GH_TOKEN* && "$out" != *OPENCLAW* ]]; then ok "host env absent (inside: $names)"; else bad "host env leaked: $names"; fi
if "$SB" --job "$d" --env GH_TOKEN=x -- true 2>/dev/null; then bad "--env accepts non-allowlisted var"; else ok "--env rejects non-allowlisted var"; fi

# 8. ASan smoke: heap overflow reported inside the sandbox
d=$(job asan); build "$d" asan asan_overflow.c -fsanitize=address -g -O0
out=$("$SB" --job "$d" --timeout 30 -- ./asan 2>&1); rc=$?
if [[ "$out" == *"AddressSanitizer: heap-buffer-overflow"* ]]; then
  ok "ASan reports heap overflow (rc=$rc)"
  [[ "$out" == *"asan_overflow.c:"* ]] && ok "ASan report is symbolized" || note "ASan report not symbolized"
else bad "ASan smoke: rc=$rc $(head -5 <<<"$out")"; fi

# 9. LeakSanitizer inside bwrap (informational per SPEC E2)
d=$(job lsan); build "$d" leak leak.c -fsanitize=address -g -O0
out=$("$SB" --job "$d" --timeout 30 -- ./leak 2>&1); rc=$?
if [[ "$out" == *"LeakSanitizer: detected memory leaks"* ]]; then note "LSan works inside bwrap (detect_leaks stays on)"
else note "LSan does NOT work inside bwrap (rc=$rc): $(head -2 <<<"$out" | tr '\n' ' ')"; fi

# 10. Coverage instrumentation (SPEC E1 assumption): uninstrumented harness adds no edges
d=$(job cov)
mkdir -p "$d/seeds"; printf '{"a":1}' > "$d/seeds/s1"; printf '12345' > "$d/seeds/s2"; printf '""' > "$d/seeds/s3"
LIBF=(-fsanitize=fuzzer-no-link,address,undefined -fno-sanitize-recover=undefined -g -O1 -fno-omit-frame-pointer)
HF=(-fsanitize=address,undefined -fno-sanitize-recover=undefined -g -O1)
cov_ok=1
"$SB" --job "$d" -- "$CC" "${LIBF[@]}" -c toylib.c -o toylib.o >"$d/b1.log" 2>&1 || cov_ok=0
for h in toy_harness toy_harness_branchy; do
  "$SB" --job "$d" -- "$CC" "${HF[@]}" -c "$h.c" -o "$h.plain.o" >>"$d/b1.log" 2>&1 || cov_ok=0
  "$SB" --job "$d" -- "$CC" "${LIBF[@]}" -c "$h.c" -o "$h.instr.o" >>"$d/b1.log" 2>&1 || cov_ok=0
  for k in plain instr; do
    "$SB" --job "$d" -- "$CC" -fsanitize=fuzzer,address,undefined "$h.$k.o" toylib.o -o "$h.$k" >>"$d/b1.log" 2>&1 || cov_ok=0
  done
done
cov() { "$SB" --job "$d" --timeout 60 -- "./$1" -runs=2000 -seed=1 seeds 2>&1 | sed -n 's/^#.*DONE *cov: \([0-9]*\).*/\1/p' | tail -1; }
inited() { "$SB" --job "$d" --timeout 60 -- "./$1" -runs=0 seeds 2>&1 | sed -n 's/^#.*INITED cov: \([0-9]*\).*/\1/p' | tail -1; }
if [[ $cov_ok -eq 1 ]]; then
  a=$(cov toy_harness.plain); b=$(cov toy_harness_branchy.plain); c=$(cov toy_harness.instr); e=$(cov toy_harness_branchy.instr)
  ia=$(inited toy_harness.plain); ib=$(inited toy_harness_branchy.plain)
  echo "     final cov (runs=2000 seed=1): plain=$a branchy-plain=$b instr=$c branchy-instr=$e; INITED plain=$ia branchy-plain=$ib"
  if [[ -n "$a" && "$a" == "$b" && "$ia" == "$ib" ]]; then ok "uninstrumented harness adds no edges (plain $a == branchy-plain $b)"; else bad "uninstrumented harness edge test: $a vs $b (INITED $ia vs $ib)"; fi
  if [[ -n "$e" && "$e" -gt "$b" ]]; then ok "control: instrumenting the branchy harness does add edges ($e > $b)"; else bad "instrumentation control: instr=$e plain=$b"; fi
  "$SB" --job "$d" --timeout 30 -- ./toy_harness.plain -runs=0 -print_coverage=1 seeds > "$d/printcov.log" 2>&1
  if grep -q 'toy_parse' "$d/printcov.log"; then note "-print_coverage=1 lists covered functions (toy_parse seen)"; else note "-print_coverage=1 output lacks function names; see runs/sandbox-tests/cov/printcov.log"; fi
else bad "coverage test builds failed (see $d/b1.log)"; fi

echo "sandbox tests: $pass passed, $fail failed"
printf 'NOTES:\n'; printf '  - %s\n' "${NOTES[@]:-none}"
[[ $fail -eq 0 ]]
