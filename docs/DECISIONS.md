# Architecture decisions and proposals

Seeded in M0 from MASTER.md Part I. Proposals that would change SPEC or MASTER are listed
under "Proposals" and need Kirito's approval.

## ADR-001: Where components run
As in MASTER Part B table. Laptop = everything CPU-verifiable; GPU PC = training (+ optional re-runs);
405B = data generation only and never in the final runtime.

## ADR-002: Sandbox = bubblewrap + systemd user scope, not Docker
- Why: Docker's socket is root-equivalent; an agent with access to it could get around the sandbox.
- Trade-off: less image-style portability, so the toolchain is pinned in `TOOLCHAIN.lock` and a
  rootless-Podman swap is kept behind the same `tools/sandbox_run` interface.

## ADR-003: Gate uses fixed executions and a fixed seed, not wall-clock time
- Why: verdicts must be the same on a throttling laptop and on the PC.
- The final eval campaign is time-based but runs every condition on one machine.

## ADR-004: One OpenAI-compatible client with pluggable adapters
The local llama.cpp server, the 405B and any other API differ only by config.

## ADR-005: Gate in Python first, behind a frozen CLI + fixture-test contract
Allows a C++ rewrite without changing anything else.

## Proposals (awaiting Kirito)
- **P-001 (G5): Gate Check 3(c) input-sensitivity is ON by default.** New relative to the earlier
  report. Kirito may veto. Status: OPEN.
- **P-002 (M0 finding): the agent runs as `root` in WSL.** MASTER assumes a normal user who lacks
  root (Rule 9, A10). Recommended: run OpenClaw as an unprivileged Debian user. Status: OPEN.

## Verification results
- **E1 (M1, verified):** an uninstrumented harness adds no edges. Toy lib built with
  `fuzzer-no-link`; `-runs=2000 -seed=1` final cov: plain harness 12, plain harness with extra
  branches 12 (INITED 12 = 12). Control: the branchy harness *instrumented* gives 22. Test:
  `tests/sandbox/run_tests.sh` §10.
- **E2 LeakSanitizer (M1):** works inside bwrap, so `detect_leaks` stays ON (no downgrade).
- **E2 memory (M1):** a 4 GiB touch is killed by the kernel memcg OOM killer at ~2 GiB RSS
  (`CONSTRAINT_MEMCG`); swap unchanged (`MemorySwapMax=0`). systemd then SIGTERMs the scope,
  so the observed exit status is 143, not 137. The gate must treat 137 and 143 from a run as `early_oom`
  candidates and use the libFuzzer/kernel evidence to classify (M4).
- **E2 sandbox (M1) implementation details:** systemd user scope works (no prlimit fallback).
  Inside bwrap: uid/gid 65534 in a user namespace, all capabilities dropped, root fs remounted
  read-only (`--remount-ro /`), only `/work` writable plus a private tmpfs `/tmp`. /etc binds: only
  `ld.so.cache`, `ld.so.conf`, `alternatives`. `--env` accepts only ASAN/UBSAN/LSAN options.
- **E3 `-print_coverage=1`:** available in clang 23.1.6 and lists covered function names
  (toy_parse seen). Exact output format and the `INITED cov:` line for Check 3(c) are verified in M4.
- **Host note:** the agent runs as root, so the sandbox's outer process is root; confinement relies on
  the user namespace + cap drop + mount namespace. See P-002.

## M2 findings
- **Library commits** pinned to each repo's default-branch HEAD on 2026-11-20 (config/libs.yaml). G2 itself stays OPEN.
- **Builds:** each library compiled inside the sandbox with E1 library flags; source bound read-only at `/src`
  (new `tools/sandbox_run --ro-src`), output `third_party/build/<lib>/lib<lib>.a` + `include/`.
  libyaml needs `-DYAML_VERSION_{MAJOR,MINOR,PATCH}=0,2,5 -DYAML_VERSION_STRING="0.2.5" -DYAML_DECLARE_STATIC`
  (no config.h). Archive names follow `lib<name>.a` literally (e.g. `liblibcsv.a`).
- **empty_cov = 0 for every library, stable across 3 repeats.** With the SPEC E1 link line the empty harness
  references no library symbol, so no library object is linked and libFuzzer prints no `cov:` (it warns
  "no interesting inputs"). Cross-check with `-Wl,--whole-archive` (79 cJSON functions and `__sancov_cntrs`
  linked) also gives 0, because instrumented edges count only when executed. Consequence: Check 3(a)
  becomes `final_cov >= MIN_GAIN`; M4 calibration should confirm MIN_GAIN=10 is meaningful. Not a spec change.
- **Held-out handling (Rule 5):** for parson and libcsv I only listed file names to write the build recipe
  (`parson.c`/`parson.h`, `libcsv.c`/`csv.h`). No held-out source was opened. Seeds are generic only.
- **In-repo fuzzers:** cJSON and inih ship `fuzzing/` directories. Not used (G8 = OFF); seeds are hand-written.
