<!-- FROZEN. Copied verbatim from MASTER.md Part E in M0 (Rule 4). Changes only via a proposal in DECISIONS.md approved by Kirito. -->
<!-- v1.1 (2026-11-21, Kirito): E4 eval sampling defaults and E6 metrics changed, marked "changed v1.1, see DECISIONS".
     Decided before any held-out generation. Where this file differs from MASTER.md Part E, this file wins. -->
<!-- v1.2 (2026-11-22, Kirito): E3 MIN_GAIN per function; E4 functions.jsonl `setup_context`, signature rendering and
     gate.jsonl `min_gain`/gate_version 2; prompt harness_v2. Marked "changed v1.2, see DECISIONS". Made AFTER the
     M8 v1 held-out results; every change is one rule applied to all libraries (train, dev, held-out) and the teacher. -->
<!-- v1.3 (2026-11-22, Kirito): E3 gate Check 0 (no library-exported symbol defined by the harness); gate_version 3.
     A soundness fix that can only reject harnesses; made after viewing held-out. Marked "changed v1.3". -->

## PART E — SPEC v1 (frozen; M0 copies this to `docs/SPEC.md`)

### E1. Toolchain
- **Compiler:** clang/LLVM from apt.llvm.org, the current stable major version (23 as of Nov 2026). Pin the exact version string in `docs/TOOLCHAIN.lock` and print it in every gate result as `toolchain_id`.
- **Packages:** `clang-N lld-N llvm-N libclang-rt-N-dev libfuzzer-N-dev`. Debian 12's default clang 14 is too old; don't use it.
- **Library build (instrumented static archive):** `-fsanitize=fuzzer-no-link,address,undefined -fno-sanitize-recover=undefined -g -O1 -fno-omit-frame-pointer`.
- **Harness compile:** `-fsanitize=address,undefined -fno-sanitize-recover=undefined -g -O1` with **no** fuzzer or coverage flags. Without `-fno-sanitize-recover`, UBSan prints a report but carries on, so undefined behaviour would never fail a harness. If a library triggers UB on trivial input, so that every harness fails, stop and report rather than dropping the flag.
- **Link:** `clang-N -fsanitize=fuzzer,address,undefined harness.o lib.a -o h`.
- **Assumption to verify in M1/M4:** an uninstrumented harness adds no edges to `cov`. Test this by building the same harness instrumented and uninstrumented and comparing `cov`. Record the result in `docs/DECISIONS.md`.

### E2. Sandbox (`tools/sandbox_run`)
No Docker daemon. Use **bubblewrap + a systemd user scope + libFuzzer limits**:
```
systemd-run --user --scope -q -p MemoryMax=2G -p TasksMax=256 -p CPUQuota=200% -- \
  timeout --kill-after=5s <T> \
  bwrap --unshare-all --die-with-parent --new-session --clearenv \
        --setenv PATH /usr/lib/llvm-N/bin:/usr/bin --setenv ASAN_SYMBOLIZER_PATH /usr/lib/llvm-N/bin/llvm-symbolizer \
        --ro-bind /usr /usr  <recreate the usr-merge symlinks: --symlink usr/lib /lib, --symlink usr/lib64 /lib64, --symlink usr/bin /bin> \
        --ro-bind <only the /etc files the toolchain needs> --proc /proc --dev /dev --tmpfs /tmp \
        --ro-bind ~/forge-mini/third_party/build /deps \
        --bind <job_dir> /work --chdir /work -- <command>
```
(`/deps` holds the instrumented library archives and headers.)
The exact bind list is an implementation detail. Debian 12 is usr-merged, so `/lib`, `/lib64` and `/bin` are symlinks. Find the minimal set that lets clang, the symbolizer and the harness run, and prove it with the M1 tests.
- **Rules:**
  - no network (`--unshare-all`);
  - no `/mnt/c`, `/run/WSL` or `/init` bindings;
  - home is not visible, except the read-only `/deps` bind of the library build outputs;
  - only the per-job directory is writable;
  - the environment is cleared, then only PATH, the symbolizer path and the needed `ASAN_OPTIONS`/`UBSAN_OPTIONS` are set.
- **Memory:** add `-p MemorySwapMax=0` to the scope, so a process over 2 GB is killed instead of pushed into swap.
- **Outer timeout:** `T` = the libFuzzer `-max_total_time` + 30 s for runs, and 90 s for builds.
- **If `systemd-run --user` is unavailable:** fall back to `prlimit --nproc=256 --cpu=<T>` plus libFuzzer's `-rss_limit_mb`, and record the downgrade.
- **Proving it works:** M1 must show that every limit actually holds, by running the tests (`tests/sandbox/`).
- **Optional later swap:** rootless Podman with `--network none --read-only --memory 2g --pids-limit 256`, behind the same `tools/sandbox_run` interface.
- **LeakSanitizer:** it may not work inside bwrap. If it fails, set `ASAN_OPTIONS=detect_leaks=0` and record that in DECISIONS.

### E3. Gate protocol (per harness, per library; deterministic settings, not wall-clock)
- **Inputs:**
  - the harness C file;
  - the library name;
  - the target function name;
  - a fixed per-library seed corpus `corpus/seed/<lib>/`, committed, small (≤ 20 files, ≤ 4 KB each). Seeds are written by hand or taken from training libraries' test data only. Held-out seeds are the empty file plus 3 tiny generic inputs (`{}`, `a`, `\n`).
- **Check 0 — Symbol soundness (changed v1.3, see DECISIONS).** After compiling (inside the sandbox) and before
  linking, list the harness object's defined external symbols (`llvm-nm --defined-only --extern-only harness.o`) and
  the symbols the instrumented library archive exports (same command on `lib<lib>.a`, sanitizer/coverage internals
  `__*` excluded). Any overlap (the target or any other library symbol) fails with
  `fail_reason = defines_library_symbol`; the harness is not linked or run. Applies to every condition, teacher data included.
- **Check 1 — Build.** Compiles and links per E1 inside the sandbox within 60 s. Fails on any compile or link error.
- **Check 2 — Run.** Command: `./h -runs=$N_RUN -seed=1 -max_len=4096 -timeout=5 -rss_limit_mb=1536 -max_total_time=180 -print_final_stats=1 -print_coverage=1 <job_corpus_copy_of_seed>`.
  - **Fail** if a crash, timeout, OOM or sanitizer report happens before `MIN_EXECS` executions. That counts as a harness bug (`outcome=early_crash|early_timeout|early_oom`). Also fail if 0 inputs execute.
  - **Late crash:** a crash after `MIN_EXECS` passes Check 2 with `late_crash=true`. Save the crash input for manual triage and never count it as a bug found.
  - **Time cap hit:** if `-max_total_time` is reached before `N_RUN` executions without a crash, that is **not** a harness verdict. Exit code 2 (infrastructure: machine too slow or overloaded); log it and retry once with fewer parallel workers. Verdicts must come from the fixed execution count, never from wall-clock time.
- **Check 3 — Coverage, all of:**
  - **(a) Gain:** `final_cov − empty_cov(lib) ≥ MIN_GAIN(target)`. **Changed v1.2, see DECISIONS:**
    `MIN_GAIN(target) = min(10, ceil(0.5 × E))`, where E = the number of instrumented edges in the target function
    (libFuzzer `-print_coverage` metadata from the whole instrumented archive). Computed once per function for every
    library by `scripts/compute_min_gain.py` and frozen in `config/min_gain.json`; a target not in the table uses 10.
    (v1: one global MIN_GAIN = 10.)
  - **(b) Target reached:** the target function name appears in the harness source (word match) **and** in libFuzzer's covered-functions output (`-print_coverage=1`). If that flag is unavailable in the pinned version, use a separate `-fprofile-instr-generate -fcoverage-mapping` build plus `llvm-cov report` to check the target's execution count. Record which method is used.
  - **(c) Input-sensitive:** `final_cov > first_input_cov`. Here `first_input_cov` is the `INITED cov:` value from running the harness on a directory that holds **only the first seed file**, with `-runs=0`. A directory with all seeds would execute every seed plus the empty input. Verify the exact libFuzzer output line in M4. This rejects harnesses that ignore the fuzz input. *This is new relative to the earlier report; it is in DECISIONS as a proposal Kirito can veto.*
- **Defaults** (config `config/gate.yaml`, marked `CALIBRATE` until Kirito confirms after M4): `N_RUN=20000`, `MIN_EXECS=1000`, `MIN_GAIN=10`.
  *(changed v1.2: MIN_GAIN = 10 is now the cap and fallback of the per-function rule above; N_RUN and MIN_EXECS unchanged.)*
- **Determinism:** M4 runs each fixture 3 times and reports the variance of `final_cov`. If a passing fixture flips verdict across repeats, stop and report.

### E4. Data contracts (JSON Lines, UTF-8, one object per line, validated by JSON Schemas in `schemas/`)

**`functions.jsonl`** (inventory):
```json
{"fn_id":"cjson:cJSON_ParseWithLength","lib":"cjson","lib_commit":"<sha>","split":"train|dev|heldout",
 "name":"cJSON_ParseWithLength","signature":"cJSON * cJSON_ParseWithLength(const char *value, size_t buffer_length)",
 "header":"cJSON.h","header_excerpt":"<declaration + nearby doc comment, max 1500 chars>",
 "fuzzable_reason":"buffer+length|c_string|other","needs_nul_termination":true,
 "setup_context":"<v1.2: lifecycle declarations + type definitions of the target's argument types, may be empty>"}
```
*Changed v1.2, see DECISIONS:* `signature` is rendered from a header parse WITH system include paths, with parameters
exactly as written in the header (v1 spelled unresolved `size_t`/`bool` as `int` and misprinted function-pointer
parameters). `setup_context` (new, optional) is extracted by one rule for every library (`forge/headers.py`), capped at
a fixed 500 C-token budget. Fuzzable classification and splits are unchanged.

**`gen.jsonl`** (every model request, append-only, resumable):
```json
{"sample_id":"sha256(fn_id|condition|prompt_version|prompt_sha256|model_id|temperature|seed|sample_idx)","fn_id":"...","condition":"teacher|teacher_ref|untuned|fewshot|tuned",
 "endpoint":"local-llamacpp|405b|...","model_id":"...","prompt_version":"harness_v1","prompt_sha256":"...",
 "temperature":0.7,"top_p":0.95,"seed":1,"max_tokens":1200,"sample_idx":0,
 "request_ts":"ISO8601","response_ts":"ISO8601","latency_s":0.0,"tokens_in":0,"tokens_out":0,"finish_reason":"stop",
 "raw_text":"...","harness_code":"... or null","extract_ok":true,"error":null}
```

**`gate.jsonl`** (one per gated harness):
```json
{"sample_id":"...","harness_sha256":"...","fn_id":"...","gate_version":"1|2|3","toolchain_id":"...","machine_id":"laptop-125h",
 "build":{"ok":true,"seconds":0.0,"stderr_tail":"..."},
 "run":{"ok":true,"outcome":"ok|early_crash|early_timeout|early_oom|no_exec","execs":0,"late_crash":false,"artifact":null},
 "coverage":{"final_cov":0,"empty_cov":0,"first_input_cov":0,"gain":0,"min_gain":10,"target_in_source":true,"target_covered":true,"target_method":"print_coverage|llvm-cov"},
 "verdict":"pass|fail","fail_reason":null}
```
*Changed v1.2:* `gate_version` "2" = the per-function MIN_GAIN of E3; `coverage.min_gain` records the value used.
*Changed v1.3:* `gate_version` "3" = + Check 0; `fail_reason` may be `defines_library_symbol` (then `build.ok` = false
and `build.stderr_tail` ends with the clashing symbol names).

**`train.jsonl` / `val.jsonl`** (chat format for training):
```json
{"messages":[{"role":"system","content":"..."},{"role":"user","content":"<prompt>"},{"role":"assistant","content":"```c\n<harness>\n```"}],
 "fn_id":"...","lib":"...","sample_id":"...","prompt_version":"harness_v1"}
```

**Rules:**
- Split by library and by function. No `fn_id` appears in more than one split.
- Deduplicate harnesses by whitespace-normalised SHA-256.
- Seeds: `seed = base_seed + sample_idx`, so repeated samples differ. Never reuse one seed for every sample.
- Sampling defaults (in `config/models.yaml`; Kirito may change them):
  - `teacher` (training data): 2 samples per function at temperature 0.7.
  - `teacher_ref`, `untuned`, `fewshot`, `tuned` (evaluation) — **changed v1.1, see DECISIONS:** per function, 1 greedy
    sample at temperature 0 (`sample_idx` 0) plus 5 samples at temperature 0.8 (`sample_idx` 1–5, top_p 0.95), with
    `seed = base_seed + sample_idx`; identical settings across those conditions. A gen row is greedy iff its temperature is 0.
    (v1 was: 1 sample per function at temperature 0.)

### E5. Gate CLI contract (so the C++ friend can rewrite it as a drop-in)
```
harness-gate check --lib <lib> --target <fn> --harness <file.c> [--config config/gate.yaml]   # prints one gate.jsonl object
harness-gate batch --in gen.jsonl --out gate.jsonl --jobs <N>                                   # resumable; skips sample_ids already in --out
```
- **Exit codes:** 0 = pass, 1 = fail, 2 = infrastructure error (the sandbox broke, not the harness).
- **Tests:** the fixture tests in `tests/gate/` define correct behaviour. Any implementation in any language must pass them.

### E6. Metrics — changed v1.1, see DECISIONS
- **Primary:** **greedy** working-harness rate per condition (functions whose greedy harness passes ÷ functions) with a
  Wilson 95% interval. Report raw counts, e.g. "14 / 40". *(changed v1.1: computed on the greedy sample only)*
- **Also reported (new in v1.1):**
  - **mean pass rate over the sampled harnesses:** passing T=0.8 harnesses ÷ T=0.8 harnesses, pooled, with raw counts
    (e.g. "21 / 75"). No confidence interval: the samples are clustered within functions;
  - **functions with ≥ 1 passing harness:** the number of functions (out of the 15 held-out) with at least one passing
    harness among all their samples (greedy + sampled).
  - Every generated harness is gated; ungated harnesses count as not passing and are reported, never dropped.
- **Secondary:**
  - compile rate (over all harnesses, greedy + sampled);
  - mean edge gain among harnesses that build;
  - final eval fuzz campaign: each passing harness, 3 runs × 5 min, all conditions on the **same machine**, reporting mean and min–max;
  - hand-review sheet: 10 random harnesses per condition, scored for argument handling, NUL termination and cleanup.
- **Never claim:** bugs found (unless reproduced and confirmed by Kirito), statistical significance, or anything beyond "in a small pilot".


---
### Note added 2026-11-20 (G4 decision by Kirito; no threshold or check changed)
Because `empty_cov` = 0 for every library (an empty harness links no library objects), Check 3(a) amounts to
"the harness executed at least MIN_GAIN instrumented library edges". **MIN_GAIN is a "did it run" floor only.**
Checks 3(b) (target in source + target covered) and 3(c) (input-sensitive) do the real filtering. Values stay at
N_RUN=20000, MIN_EXECS=1000, MIN_GAIN=10 and are frozen from here on. See DECISIONS.md "G4 DECIDED".
