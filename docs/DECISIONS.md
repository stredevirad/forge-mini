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

## Kirito decisions (2026-11-20, chain M3–M7)
- **G4:** adopt the agent's calibrated N_RUN / MIN_EXECS / MIN_GAIN in M4 if every fixture gets its expected
  verdict. Calibrate on fixture results only, before any model harness is gated; frozen afterwards.
  MIN_GAIN must still separate no_call.c and ignores_input.c from good.c (empty_cov = 0), otherwise stop.
- **G5:** check 3(c) input-sensitivity stays ON. (Closes P-001.)
- **Models:** M5 stand-in teacher = Qwen2.5-Coder-1.5B-Instruct GGUF; M6 CPU smoke = Qwen2.5-Coder-0.5B-Instruct. No 7B.
- **G2 / A7:** search GitHub for public harnesses for parson and libcsv; if one has them, swap it for tinyexpr.
- **16:12 root activity:** confirmed by Kirito as his own run of system_packages.sh.

## A7 result (2026-11-20) — G2 BLOCKED
GitHub code search (`gh api search/code`, queries `LLVMFuzzerTestOneInput` + parson / json_parse_string /
libcsv / "csv_parse csv_init" / tinyexpr / te_interp):
- **parson: public harnesses exist.** `kgabis/parson` PR #214 (open, unmerged, "Add ClusterFuzzLite
  integration") adds `.clusterfuzzlite/fuzzer.c`, an OSS-Fuzz-gen LLM-generated harness listed in Google's
  OSS-Fuzz blog post "Introducing LLM-based harness synthesis for unfuzzed projects" (42% coverage). Also
  indirect harnesses that fuzz parson via other projects (e.g. clib `fuzz_manifest`, riboseinc/retrace).
- **tinyexpr (the named alternate): public harnesses exist too.** `codeplea/tinyexpr` PR #114 (closed,
  unmerged) adds `.clusterfuzzlite/fuzzer.c`, and the same Google blog post prints a tinyexpr harness inline
  ("Example 2"). It is no cleaner than parson and arguably more exposed (it's in a widely mirrored blog).
- **libcsv: no public harness found** (1 unrelated hit; the csv_parse/csv_init query had 0 hits).
- None of the three has an `oss-fuzz/projects/<name>` directory; the pinned parson/libcsv checkouts contain no
  `LLVMFuzzerTestOneInput`.
Consequence: Kirito's rule ("replace with tinyexpr") would swap one contaminated library for another.
Choosing a different held-out library is a Part G decision, so the chain stopped before M3.
libcsv is confirmed as held-out. The second held-out slot is OPEN.
Exposure note: while checking hits I saw only the blog's table rows and the line `#include "tinyexpr.h"`.
I didn't read any harness body, and the hits contained no instructions aimed at the agent.

## G2 replacement search (2026-11-20) — Kirito: drop parson, keep libcsv; try tomlc17 → cmp → tinycbor
Tests: (a) no public harness (A7 code search + OSS-Fuzz project + in-repo fuzz/afl dir + harness PRs),
(b) sandbox instrumented build, (c) ≥8 fuzzable public functions, (d) research-use licence.
I recorded harness URLs only and read none of their code.
- **tomlc17 (cktan/tomlc17, MIT): REJECTED, fails (a).** Public libFuzzer harnesses: wisnurafi/kala
  `harness/libfuzzer/tomlc17_fuzzer.cpp`, joszamama/parsarium `projects/toml/c/tomlc17/harness.c` (+ manifest).
  No OSS-Fuzz project, no in-repo fuzz dir, no fuzz PRs. b–d not run.
- **cmp (camgunz/cmp, MIT): BORDERLINE on (a); passes b, c, d.**
  - (a) No OSS-Fuzz project, no in-repo fuzz/afl dir, no fuzz PRs, and 0 hits for
    `cmp_init cmp_read_object` or `cmp.h camgunz`. One hit for `LLVMFuzzerTestOneInput cmp_ctx_t`:
    https://github.com/proto-at-block/bitkey/blob/HEAD/firmware/lib/msgpack/msgpack_fuzz.cc, a harness in
    Bitkey's firmware msgpack layer that uses cmp's context type. It's indirect, but it's a public harness touching cmp.
  - (b) Builds as an instrumented archive in the sandbox from `cmp.c` alone (700K), commit e564b7a06bd3.
  - (c) Mechanical header count: 169 public `cmp_*` declarations, 95 of them reader-fed
    (`cmp_read_*`/`cmp_skip*`/`cmp_object_*` via the `cmp_init` reader callback).
  - (d) MIT.
- **tinycbor (intel/tinycbor, MIT): REJECTED, fails (a).** Open PR #350 "Add fuzzers for OSS-Fuzz", plus
  500+ public harness hits (e.g. Anmol-Ghadia/FLARE `harnesses/tinycbor/...`, jokeez/hackme
  `tinycbor_libfuzzer.c`). No OSS-Fuzz project; no in-repo fuzz dir.
**Outcome:** none of the three passes (a) cleanly. The bitkey hit is the only thing against cmp. Whether one
indirect harness counts as "a public fuzz harness" is Kirito's call, so the chain stays stopped.
config/libs.yaml unchanged (parson still listed until a replacement is chosen).

## G2 FINAL (Kirito, 2026-11-20): held-out = cmp + libcsv
- **cmp accepted**, pinned at e564b7a06bd39e7ab2f19f9a616a3d268638a88d (MIT). parson is dropped. libcsv stays.
- **Contamination note (low risk):** https://github.com/proto-at-block/bitkey/blob/HEAD/firmware/lib/msgpack/msgpack_fuzz.cc
  fuzzes Bitkey's own msgpack layer, not cmp's API directly. Recorded as a low contamination risk for the write-up.
- cmp is built with the M2 method (`cmp.c` only); seeds are generic (`empty`, `{}`, `a`, `\n`).
  empty_cov = 0, stable over 3 repeats; whole-archive cross-check also 0.
- **Held-out balance rule (Kirito):** M3 keeps every fuzzable libcsv function. cmp gets a random sample of fuzzable
  functions under a fixed recorded seed: at most 25 functions, and no more than about 2× libcsv's count. The sample is
  taken before any generation and is frozen afterwards (recorded below by M3).

## M3 inventory (2026-11-20)
- **Extraction:** libclang (PyPI `libclang==18.1.1`), public non-static, non-variadic FUNCTION_DECLs located in each library's
  exported header; excerpt = doc comment + declaration, ≤1500 chars.
- **Fuzzable rules** (config/inventory.yaml, the same for every library): buffer+length = const byte pointer immediately
  followed by an integer length; c_string = a const char * parameter; other = takes the library's input context
  (inih `ini_reader`, libyaml `yaml_parser_t` parse/scan/load, cmp `cmp_ctx_t` `cmp_read_*`/`cmp_skip_*`).
  Known quirks of the mechanical rule: `ini_parse` takes a *filename* (a harness must write the fuzz bytes to /tmp);
  cJSON object-key functions count as c_string; output-style functions with const input buffers (libcsv `csv_write*`,
  `csv_fwrite*`, cmp `cmp_write_str32`) count as buffer+length. Not hand-adjusted, to keep the rule identical across libraries.
- **Counts (fuzzable / declared):** cjson 18/78, inih 4/5, libyaml 4/50, cmp 65/170, libcsv 5/22.
- **Train/dev split:** per library, seed `20261120:<lib>`, 10% dev (min 1): train 22 (cjson 16, inih 3, libyaml 3),
  dev 4 (cjson 2, inih 1, libyaml 1). The training pool is small (26 functions); see the M3 report.
- **Held-out sample (Kirito's balance rule) — FROZEN 2026-11-20 before any generation:**
  libcsv keeps all 5. cmp cap = min(25, 2×5) = 10, drawn with `random.Random(2026112001).sample(sorted(names), 10)`
  from 65 fuzzable cmp functions.
  - cmp: cmp_read_array, cmp_read_bin_size, cmp_read_ext8, cmp_read_fixext2, cmp_read_s8, cmp_read_sfix, cmp_read_u32, cmp_read_u64, cmp_skip_object_limit, cmp_write_str32
  - libcsv: csv_fwrite, csv_fwrite2, csv_parse, csv_write, csv_write2
  Frozen copy: config/heldout_sample.json (checked by tests/inventory).

## M4 gate + calibration (2026-11-20) — STOPPED on Kirito's G4 condition
- **Implementation:** `forge/gate.py` behind the E5 CLI (`tools/harness-gate check|batch`). Build = compile + link in one
  sandbox call (outer 90 s, verdict limit 60 s). Run = SPEC E3 command plus `-artifact_prefix=/work/artifacts/`.
  Target-in-source = word match on the harness **with C comments stripped**, so a mention in a comment doesn't count.
  Target-covered = `-print_coverage=1` (`COVERED_FUNC: hits: N edges: a/b <name> file:line`). The
  `INITED cov:` line from `-runs=0` on a directory holding only the first seed (sorted order) is first_input_cov.
  A scope kill (rc 137/143 with no libFuzzer verdict) = early_oom; an outer timeout with no libFuzzer verdict = infra (exit 2).
- **Fixtures** (cjson → cJSON_Parse, inih → ini_parse_string, libyaml → yaml_parser_parse; libyaml has no
  missing_nul because its target isn't a C-string API): **20/20 expected verdicts, 3/3 repeats, no flips.**
  | lib | fixture | want | got | final_cov ×3 | first_input_cov | var | max s |
  |---|---|---|---|---|---|---|---|
  | cjson | crash | fail | fail/fail/fail | [0, 0, 0] | [0, 0, 0] | 0.0 | 0.4 |
  | cjson | good | pass | pass/pass/pass | [181, 182, 182] | [62, 62, 62] | 0.2 | 0.7 |
  | cjson | hang | fail | fail/fail/fail | [0, 0, 0] | [0, 0, 0] | 0.0 | 6.3 |
  | cjson | ignores_input | fail | fail/fail/fail | [82, 82, 82] | [82, 82, 82] | 0.0 | 0.6 |
  | cjson | missing_nul | fail | fail/fail/fail | [0, 0, 0] | [0, 0, 0] | 0.0 | 0.3 |
  | cjson | no_call | fail | fail/fail/fail | [12, 12, 12] | [12, 12, 12] | 0.0 | 0.4 |
  | cjson | oom | fail | fail/fail/fail | [0, 0, 0] | [0, 0, 0] | 0.0 | 0.3 |
  | inih | crash | fail | fail/fail/fail | [0, 0, 0] | [0, 0, 0] | 0.0 | 0.4 |
  | inih | good | pass | pass/pass/pass | [53, 54, 53] | [38, 38, 38] | 0.2 | 0.5 |
  | inih | hang | fail | fail/fail/fail | [0, 0, 0] | [0, 0, 0] | 0.0 | 6.2 |
  | inih | ignores_input | fail | fail/fail/fail | [42, 42, 42] | [42, 42, 42] | 0.0 | 0.4 |
  | inih | missing_nul | fail | fail/fail/fail | [0, 0, 0] | [0, 0, 0] | 0.0 | 0.3 |
  | inih | no_call | fail | fail/fail/fail | [52, 52, 52] | [37, 37, 37] | 0.0 | 0.4 |
  | inih | oom | fail | fail/fail/fail | [0, 0, 0] | [0, 0, 0] | 0.0 | 0.3 |
  | libyaml | crash | fail | fail/fail/fail | [0, 0, 0] | [0, 0, 0] | 0.0 | 0.3 |
  | libyaml | good | pass | pass/pass/pass | [1190, 1160, 1193] | [314, 314, 314] | 222.0 | 1.2 |
  | libyaml | hang | fail | fail/fail/fail | [0, 0, 0] | [0, 0, 0] | 0.0 | 6.3 |
  | libyaml | ignores_input | fail | fail/fail/fail | [319, 319, 319] | [319, 319, 319] | 0.0 | 1.3 |
  | libyaml | no_call | fail | fail/fail/fail | [950, 953, 933] | [224, 224, 224] | 77.6 | 1.1 |
  | libyaml | oom | fail | fail/fail/fail | [0, 0, 0] | [0, 0, 0] | 0.0 | 0.3 |
- **Determinism:** with a fixed seed, final_cov still varies slightly between repeats on passing harnesses
  (cjson 181–182, inih 53–54, libyaml 1160–1193). No verdict flipped.
- **Runtime:** N_RUN=20000 takes ≤1.3 s per harness on this laptop (6.3 s for hang fixtures, set by the 5 s per-input timeout).
- **Kirito's G4 condition FAILS:** MIN_GAIN cannot separate no_call/ignores_input from good:
  inih no_call 52 vs good 53–54; libyaml no_call 933–953 and ignores_input 319, both above cjson good (181–182).
  No single threshold works across libraries. These fixtures fail only through target_not_in_source /
  target_not_covered and 3(c) input_insensitive, never through gain. Because empty_cov = 0, Check 3(a) reduces to
  "the harness executed ≥ MIN_GAIN instrumented edges", i.e. a liveness floor, not a quality filter.
- **Therefore G4 is NOT adopted.** config/gate.yaml stays `status: CALIBRATE` at the SPEC defaults
  (N_RUN 20000, MIN_EXECS 1000, MIN_GAIN 10). Suggested (needs Kirito): keep N_RUN=20000 and MIN_EXECS=1000;
  keep MIN_GAIN=10 as a liveness floor and rely on 3(b)+3(c) for no_call/ignores_input (they caught 6/6).
  Alternatively a per-library relative threshold (e.g. gain ≥ X% of the good fixture) would be a SPEC change and needs a proposal.
- **Batch:** killed with SIGKILL after 6 s (8/21 written); a restart gated the remaining 13, skipped 8,
  0 duplicates, 0 missing, schema-valid (`tests/gate/test_batch_resume.sh`).

## G4 DECIDED (Kirito, 2026-11-20): option A
N_RUN=20000, MIN_EXECS=1000, MIN_GAIN=10, frozen now, before any model-generated harness was gated. MIN_GAIN is a
"did it run" floor only; checks 3(b) and 3(c) do the real filtering (they rejected no_call/ignores_input 6/6 in M4).
Recorded as a note in SPEC.md; no threshold or check changed. G5 (3(c) ON) confirmed.

## M3b: expand training pool (Kirito, 2026-11-20)
Goal ≥ 80 train+dev functions. Libraries tried in Kirito's order, stopping once the goal was met:
| lib | commit | licence | build | fuzzable | train/dev | running train+dev |
|---|---|---|---|---|---|---|
| lz4 | e5b51744e459 | BSD-2-Clause (lib/) | ok, 4 .c files | 29 | 26/3 | 55 |
| zlib | 99623ef70973 | Zlib | ok, 15 .c files, `-DHAVE_UNISTD_H -D_LARGEFILE64_SOURCE=1` | 23 | 21/2 | 78 |
| miniz | 2c50092b3a40 | MIT | ok, generated `miniz_export.h` = `#define MINIZ_EXPORT` (replaces CMake output) | 43 | 39/4 | **121** |
- Goal met after miniz. utf8proc was fetched and built but not added (not needed; it would also fail the ≥ 8 rule
  with 5 fuzzable functions). md4c, uriparser, cmark and lodepng weren't tried.
- **Inventory change:** new libraries use `canonical_types: true`: if the declared spelling matches no rule, the rules are
  re-applied to typedef-resolved types (zlib `const Bytef *`, `uInt`, …). Disabled for pre-M3b libraries, so every earlier
  classification and split is byte-identical (checked against `config/split_frozen_m3.json` by tests). Multi-header
  libraries list their public headers; the first header declaring a name wins.
- Split for new libraries: same rule (per library, seed `20261120:<lib>`, 10% dev, min 1).
- Seeds: generated by `scripts/make_seeds_m3b.py` from literal strings (zlib/gzip/raw-deflate streams, zip files,
  minimal LZ4 frames/blocks). empty_cov = 0 for lz4, zlib and miniz (3 repeats, stable).
- **Public harnesses:** lz4 ships `ossfuzz/`, and zlib/miniz have well-known OSS-Fuzz harnesses. They're training
  libraries, so that's allowed, but those harnesses are never used as training data or few-shot examples.
- Held-out set unchanged (libcsv 5 + cmp 10, frozen). Gate thresholds unchanged (frozen).
- **Teacher sampling default** (config/models.yaml): 4 samples per function at temperature 0.8 (was 2 @ 0.7). Eval unchanged.
- **Incident (caught before commit):** `.venv-train/` was missing from `.gitignore`, so `git add -A` staged the whole
  training venv. The commit was killed before it completed; nothing was committed or pushed. Fixed by ignoring
  `.venv-*/`. Lesson: check `git status --short` before every commit when new top-level dirs appear.

## M5 generation client + stand-in teacher (2026-11-20)
- **llama.cpp** pinned at 4783b1145c7073bb809f4c282ff4853cbfe42954, CPU build (Ninja, `GGML_NATIVE=ON`, `LLAMA_CURL=OFF`).
- **Stand-in teacher:** Qwen/Qwen2.5-Coder-1.5B-Instruct-GGUF @ f86cb2c1, `qwen2.5-coder-1.5b-instruct-q4_k_m.gguf`
  (1,117,320,768 B, SHA-256 cc324af0…bb046, verified; Apache-2.0). Served via `scripts/serve_local.sh`
  (`--jinja -c 8192 -np 2 -t 8`, systemd unit `forge-llama-server`, MemoryMax 4G).
- **Measured speed:** ~12.6 tok/s per request with 2 parallel slots (~25 tok/s aggregate); about 16 s per harness (~220 tokens).
- **Client** (`forge/client.py`): OpenAI-compatible adapter plus adapter registry; per-request timeout; exponential backoff + jitter
  on timeouts, connection errors, 429 (honours Retry-After), 5xx and malformed JSON; HTTP 4xx (except 429) is recorded as a
  permanent error; requests that exhaust their retries are not written, so a rerun retries them; token-bucket rate limiter; worker pool;
  resume by sample_id with fsync per record and torn-line repair; fenced-block extraction (first block with
  `LLVMFuzzerTestOneInput`; an unterminated last fence is accepted only if its braces balance).
  **Rule 5 guard:** condition `teacher` refuses held-out functions.
- **Prompt** `prompts/harness_v1.md` (prompt_version harness_v1), built only from the function record.
- **gen-smoke deviation:** MASTER says "20 dev functions"; dev has 13, so gen-smoke uses all 13 × 4 samples (teacher
  default) = 52 requests. Plumbing yield (means nothing): 52 extracted, 9 built, 4 passed. Build failures were model errors
  (missing `<string.h>`/`<stdlib.h>`, invented APIs).
- **Inventory fix found by gen-smoke:** miniz functions were recorded with their sub-header (`miniz_zip.h` etc.), which
  doesn't compile on its own. miniz records now carry `header: miniz.h` (`include_as`). Only that field changed for 38
  miniz records; splits unchanged. Done before any real generation.
- **Kill/resume (real server):** gen-smoke unit SIGKILLed at 16/52 with 2 requests in flight; restart skipped 16, wrote 36:
  52 rows, 52 unique, all pre-kill rows kept.
- **405b_day.sh:** preflight (models endpoint, disk, 3-prompt smoke, duration estimate), resumable teacher (train+dev) and
  teacher_ref (held-out) runs, gate batch (≤3 workers while a local server runs, Rule 16), per-library summary.
  `--dry-run` uses the local server and dev functions only (no held-out records in a dry run). With teacher.405b.yaml
  still OPEN, the real run refuses at preflight. API key is read from env var `FORGE_405B_KEY`, never from a file.

## M6 dataset builder + training prep (2026-11-20)
- **Dataset** (`forge/dataset.py`, `make dataset`): keeps gate passes of condition `teacher` only, refuses held-out functions
  and eval conditions, dedups by sample_id (the same record in two files) and by whitespace-normalised SHA-256 of the harness,
  rebuilds the prompt from the function record and skips the sample if its prompt SHA-256 no longer matches, and splits by
  function split (train → train.jsonl, dev → val.jsonl; no fn_id in both).
- **Stand-in data for the laptop:** the stand-in teacher ran once over all 108 train functions (1 sample each, T=0.8): 108 extracted,
  34 built, 14 passed. With gen-smoke: train.jsonl 14, val.jsonl 4. Plumbing data only, never used beyond the smoke test.
- **Train env** `.venv-train`: torch 2.5.1+cpu (from download.pytorch.org/whl/cpu), transformers 4.46.3, peft 0.13.2, accelerate 1.1.1,
  numpy 1.26.4 (requirements-torch.txt + requirements-train.txt). Installed detached during M5 (forge-train-env).
- **CPU smoke** (`make train-smoke`): Qwen/Qwen2.5-Coder-0.5B-Instruct @ ea3f2471 (all files verified: LFS SHA-256 / git-SHA-1),
  plain LoRA r=8 on q/v (540672 trainable params), fp32, assistant-only loss, 20 examples (14 real, cycled), 20 steps in
  187 s. Loss first 0.431 → last 0.355; mean of first 5 0.296 → last 5 0.222. All finite.
- **GPU path** (`train/train_qlora.py` without `--cpu-smoke`): 4-bit NF4 QLoRA via bitsandbytes; on a machine without CUDA it raises
  `NotImplementedError: requires GPU PC` (checked on the laptop). `base_model` stays OPEN (G3).
- **GGUF export** (`train/export_gguf.sh`): peft merge → llama.cpp `convert_hf_to_gguf.py` (f16) → `llama-quantize Q4_K_M`. Works
  with our pinned env even though llama.cpp lists newer pins (torch 2.11, transformers 4.57). Tested on the untuned 0.5B model and on
  base + smoke adapter (both ~398 MB). Both load in llama-server and answer a chat request. Some 0.5B tensors fall back to q5_0/q8_0
  (896 columns isn't divisible by 256); that's expected for this size.
- Docs: `docs/PC_HANDOFF.md` (GPU PC checklist), `docs/SERVER_DAY.md` (405B day checklist).

## M7 evaluation scripts (2026-11-20)
- `forge/wilson.py`: Wilson score interval (z = 1.959963984540054). Tests check reference values (14/40 → 0.2213–0.5049,
  0/10 → 0–0.2775, 10/10 → 0.7225–1, 1/15, 7/15) and agree to 1e-9 with an independent root-finding solution of
  (p − p̂)² = z²p(1−p)/n.
- `forge/evaluate.py metrics`: per condition over **held-out functions only** (unless `--all-splits`): working-harness rate =
  functions with ≥1 passing harness / functions attempted (+ Wilson CI and raw counts), compile rate = built / harnesses,
  mean edge gain over built harnesses, and a count of ungated samples (never silently dropped).
- `forge/evaluate.py campaign`: every passing harness × R runs × T s (default 3 × 300 s), seed = run index + 1, sandboxed
  build + run, resumable by (sample_id, run), records machine_id; summary = mean and min–max final cov per condition.
  The real campaign runs after training, with every condition on the same machine (SPEC E6).
- `forge/report.py`: markdown table (with the pilot-study claim note) and the hand-review sheet (10 per condition, seed 1,
  deterministic regardless of input order). See docs/REVIEW_SHEET.md.
- CLI demo on stand-in teacher data (`--all-splits`; not an eval): 16/121 functions, compile 43/160. Plumbing only.

## 2026-11-21 Kirito decisions (made BEFORE any held-out generation)
Evidence: checked at 2026-11-21 17:05 IST, before either change was implemented. main = ee729c2 (M7). Every `*.jsonl` under
`runs/` and `data/` (15 files) has **0 generation rows** for the 15 frozen held-out functions. The only held-out hits were
the inventory snapshots `runs/functions.before_m3b.jsonl` and `runs/functions.before_m5fix.jsonl` (function records, not
generations). No `untuned`, `fewshot`, `tuned` or `teacher_ref` row exists for any held-out function.

### D-2026-11-21-1 — G3 DECIDED: student = Qwen2.5-Coder-1.5B-Instruct (Apache-2.0). No 7B.
- `config/models.yaml` `student.status: DECIDED`, `student.model: Qwen/Qwen2.5-Coder-1.5B-Instruct`.
- `train/qlora_config.yaml` `base_model` set to the same model (was OPEN). M8's precondition is met.
- Made before any held-out generation (evidence above).

### D-2026-11-21-2 — Eval protocol v1.1: 1 greedy + 5 sampled per function (SPEC E4/E6 "changed v1.1")
- **Why (Kirito):** 15 held-out functions × 1 sample is too few to tell conditions apart.
- **Sampling** (every eval condition: `untuned`, `fewshot` now; `tuned`, `teacher_ref` later; identical settings):
  per function, `sample_idx` 0 = greedy (T=0, top_p 1.0) and `sample_idx` 1–5 at T=0.8, `seed = base_seed + sample_idx`
  (seeds 1–6 with base_seed 1). max_tokens 1200 for both.
- **Metrics** (per condition, held-out only):
  1. greedy working-harness rate with a Wilson 95% CI (primary, as before, but on the greedy sample only);
  2. mean pass rate over the sampled harnesses = passing T=0.8 harnesses ÷ T=0.8 harnesses, **pooled** (with 5 per
     function it equals the mean of per-function rates); no CI, because samples are clustered within functions;
  3. number of functions (of 15) with ≥ 1 passing harness among all 6 samples.
  Compile rate and mean edge gain are now over all harnesses. Ungated harnesses count as not passing and are reported.
- **Choices I made where the instruction was silent (Kirito may override):** top_p 0.95 for the T=0.8 samples (same as the
  teacher); a row is "greedy" iff temperature = 0 (no gen.jsonl schema change); `forge.client --samples K` now overrides only
  the number of T=0.8 eval samples; metrics refuse two different greedy samples for one (condition, function) so mixed runs
  can't be merged silently.
- **Files:** `config/models.yaml`, `docs/SPEC.md` (E4 eval line, E6), `forge/client.py` (sample schedule; needed so the
  protocol is actually generated), `forge/evaluate.py`, `forge/report.py`, `tests/eval/`, `tests/client/`; doc and estimate
  follow-ups in `scripts/405b_day.sh`, `docs/SERVER_DAY.md`, `docs/PC_HANDOFF.md`. MASTER.md is unchanged; SPEC.md and
  this file take precedence where they differ from it.
- **Knock-on effect for Kirito (not changed):** SPEC E6's final campaign runs "each passing harness" 3 × 5 min. With 6 samples
  per function that can be up to 6× more campaign time than v1. Restricting the campaign to greedy passes would be a
  further SPEC change, so it's left as is.

## M8 real baselines on the laptop (2026-11-21)
- **Prompt frozen** before any held-out generation: annotated git tag `harness_v1` → f00ba9f (prompts/harness_v1.md,
  prompts/fewshot_v1, sampling config). `run_baselines.sh` refuses to run if those files differ from the tag.
- **Few-shot (fewshot_v1):** 3 examples, ONLY training-library `good.c` fixtures used verbatim as the assistant turn,
  each with the harness_v1 user prompt built from its own function record: cjson `cJSON_Parse`, inih `ini_parse_string`,
  libyaml `yaml_parser_parse` (all `train` split). `forge/fewshot.py` refuses held-out or non-good fixtures at build and
  load time. The few-shot turns come between the system message and the task (same task text as `untuned`).
  The cjson/inih fixtures include `<stdlib.h>` rather than `<stddef.h>`. They're used verbatim (they pass the gate).
- **Student GGUF (my choice; Kirito may override):** not the official Qwen GGUF. I downloaded the pinned HF snapshot
  Qwen/Qwen2.5-Coder-1.5B-Instruct @ 2e1fd397ee46e1388853d2af2c993145b0f1098a (every file verified, 3.09 GB; models total
  now ≈ 5.2 GB < 12 GB) and converted it with `train/export_gguf.sh` (f16 → Q4_K_M, llama.cpp 4783b114) →
  `models/student/qwen2.5-coder-1.5b-instruct-q4_k_m.gguf`, SHA-256 6caaa27eaf7b5f01d2ee0b75222deb3d4c1b9f21252fac0b61b077f75be08b87
  (986 MB). Reason: the tuned model must go through export_gguf.sh, so untuned/fewshot vs tuned then differ only by the
  adapter, not by a different conversion or quantisation mix. The same snapshot is the training base (M6b pins it).
- **Server:** `llama-server --jinja -c 8192 -np 2 -t 8` (unchanged from M5). Longest few-shot prompt 1,956 tokens
  + 1,200 max out < 4,096 per slot, so nothing is truncated. A 1-function **dev** plumbing smoke (not held-out) ran before the tag.
- **Run:** 17:27–17:49 IST. 15 held-out × 6 × 2 = 180 requests, 0 retries. All 180 gated (4 workers, server stopped,
  Rule 16), 0 infra errors, schema-valid. Results: docs/results/m8_baselines.md; review sheet: docs/results/m8_review_sheet.md.
- **Results (laptop CPU, prompt v1):** greedy 0/15 for both conditions (Wilson 0–20.4%). Sampled: untuned 0/75, fewshot
  2/75 (2.7%). Functions with ≥ 1 pass: untuned 0/15, fewshot 2/15 (libcsv csv_write, csv_write2, T=0.8 samples,
  cov 13–14). Compile rate 16/90 vs 19/90. Build errors dominate (69 and 71 of 90), mostly undeclared standard-library
  functions (missing includes; clang 23 rejects implicit declarations). cmp builds 5–6/60.
- **Rule 5:** after seeing these results nothing in the prompt, few-shot set, gate or sampling was changed. Any change
  must bump `prompt_version` and re-run both conditions.
- **Throughput:** untuned 25.7 tok/s aggregate (12.9 per request, 2 slots); fewshot 17.0 aggregate (8.5 per request; the
  prefix cache leaves ~340 new prompt tokens per function at ~84 tok/s prefill). MASTER's estimate was ~30 tok/s.

## M6b Colab/Kaggle T4 training notebook (2026-11-21, Kirito: the GPU PC may stay unavailable)
- **`train/colab_train.ipynb`** is generated by `scripts/build_colab_notebook.py` (`make colab-notebook`). It embeds
  `train/qlora_config.yaml` and `train/train_qlora.py` **verbatim** (`%%writefile` cells) and calls the script's own
  `gpu_train`, so the QLoRA config and training code are the same by construction. A test fails if the notebook drifts
  from either file (`--check`). Flow: GPU check + pinned pip installs → files → get `train.jsonl`/`val.jsonl` (Colab
  upload dialog; Kaggle dataset input under /kaggle/input) → check (chat format, `prompt_version`, **refuses held-out
  libraries cmp/libcsv**, no fn_id in both splits, SHA-256) → tokenise with `ChatDataset` → train → zip `adapter/` +
  `summary.json` (no checkpoints) → download.
- **Changes to `train/train_qlora.py` `gpu_train`** (needed for a T4; the CPU-smoke path is untouched):
  1. **Precision fallback:** GPUs without native bf16 (compute capability < 8, e.g. T4 7.5) use fp16 for the 4-bit compute
     dtype and fp16 mixed precision; capability ≥ 8 keeps the config's bf16. Every other hyper-parameter is unchanged.
     This is a hardware necessity, not a config change. `summary.json` records which precision ran.
  2. **Pinned base:** `qlora_config.yaml` `base_revision: 2e1fd397…` (the snapshot M8's untuned GGUF was built from),
     passed as `revision=` for tokenizer and model, so training doesn't pick up a newer upstream revision.
  3. Writes `<out>/summary.json` (precision, GPU, versions, example counts, truncation, losses, steps, time).
- **Packages on Colab/Kaggle:** keep the platform's CUDA torch (never reinstall it). Pin transformers 4.46.3,
  peft 0.13.2, accelerate 1.1.1, safetensors 0.4.5, tokenizers 0.20.3 (= requirements-train.txt) and bitsandbytes 0.50.2
  (newer than PC_HANDOFF's 0.44.1, which predates the CUDA versions those platforms ship). `CUDA_VISIBLE_DEVICES=0` so
  Kaggle's 2×T4 doesn't trigger DataParallel over a 4-bit model.
- **Tested on the laptop (as instructed, CPU only):** the notebook is valid nbformat-4 JSON with no outputs. Every code cell
  parses (Python AST; the YAML cell as YAML). The embedded files are byte-identical to the repo. The files+data cells run in
  `.venv-train` on CPU against the stand-in `data/dataset` (train 14 / val 4 rows; 0 truncated at 2048; tokenised with the
  pinned 1.5B tokenizer). A poisoned dataset with a libcsv row is refused. `pick_precision` (7.5→fp16, 8.x/9.x→bf16).
  The GPU path still fails loudly without CUDA. **Not run on a GPU**: the install, train and download cells are untested.
- Steps for Kirito: docs/PC_HANDOFF.md "M6b".

## M6b cleanup (2026-11-21, Kirito)
### fp16 path (T4): float16 compute dtype + loss scaling, enforced and tested
- `train/train_qlora.py` now derives every precision setting from one pure function, `precision_plan(capability, quant)`.
  - Capability ≥ 8: the config's `bnb_4bit_compute_dtype` (bfloat16) + bf16 autocast.
  - Capability < 8 (T4 7.5): `bnb_4bit_compute_dtype` **float16** (never bfloat16) + fp16 autocast with **dynamic loss
    scaling**. The scaler is the GradScaler that the HF Trainer's accelerate backend creates for `fp16=True`.
- New guard `check_fp16_ready` runs after the Trainer is built and before `train()`. It stops with an error if fp16 is on
  but no GradScaler exists (loss scaling off), or if any trainable (LoRA) weight isn't fp32. The second case would make
  GradScaler fail to unscale fp16 gradients. `summary.json` now also records `compute_dtype` and `loss_scaling`.
- Tests in `tests/train/test_fp16_path.py`:
  - T4 plan = float16 compute dtype + fp16 + loss scaling, even though the config asks for bfloat16;
  - capability 8.x/9.x keeps bf16;
  - the guard raises with no scaler or an fp16 trainable weight;
  - `gpu_train` itself runs in `.venv-train` against a faked T4 (and faked HF/PEFT classes). It passes
    `torch.float16` to `BitsAndBytesConfig` and `fp16=True, bf16=False` to `TrainingArguments`, and refuses to
    train when the scaler is missing. A faked A100 keeps `torch.bfloat16` / bf16.
- The notebook embeds the script verbatim, so it gets the same code; regenerated. Still not run on a real GPU.

### D-2026-11-21-3 — bitsandbytes 0.50.2 (not 0.44.1) for the GPU QLoRA path
- **Was:** PC_HANDOFF installed `bitsandbytes==0.44.1` ad hoc, and the M6b notebook pinned 0.50.2. Two versions for one code path.
- **Now:** one pin, `bitsandbytes==0.50.2` in `requirements-train.txt`. PC_HANDOFF uses `-r requirements-train.txt`. The
  notebook builder reads every version it installs from that file (a test checks this), so they can't drift.
- **Why 0.50.2:**
  1. Colab/Kaggle keep their own CUDA torch, which in Nov 2026 is far newer than the Sept-2024 0.44.1 release; 0.44.1
     was never built or tested against those CUDA runtimes.
  2. 0.50.2 is the current release (PyPI, checked 2026-11-21). Its only hard requirement is `torch>=2.4,<3`, which both
     the PC's pinned torch 2.5.1+cu124 and the platforms' torch satisfy.
  3. One version on the PC and on Colab means a T4 run and a PC run use the same 4-bit kernels.
  - **Not verified on a GPU yet** (no GPU here). T4/Turing support is expected but unconfirmed; the first Colab run
    confirms it, and `summary.json` records the version actually used.
- **Laptop:** bitsandbytes is GPU-only. `setup/train_env.sh` filters it out, so the CPU `.venv-train` stays as it is
  (nothing was installed now). Installing it on the laptop wouldn't pull a CUDA torch (its torch>=2.4 is already met by
  2.5.1+cpu), but there's no reason to.

### Repo hygiene audit
- `git ls-files | xargs du -ch | tail -1` → **880K**. No weights, GGUF, safetensors, archives or build outputs are tracked.
  The largest tracked file is MASTER.md (40 KB); the remote repo is 323 KB.
- `git count-objects -vH` → 14,814 loose objects, 116.53 MiB, 0 packs. That's **not tracked content**: 13,599
  **unreachable** blobs (~237 MB uncompressed) were left behind by the M3b incident (`git add -A` staged `.venv-train/`;
  the commit was killed). They were never committed or pushed, and git will prune them on its own after the default
  2-week expiry. `git gc --prune=now` would free ~116 MiB now; not run, because it permanently deletes local objects
  (Kirito's call).
- `.gitignore` already covered `models/`, `data/`, `runs/`, `*.gguf`, `*.safetensors`, `*.bin`, `third_party/`. It now
  also covers `*.pt`, `*.pth`, `*.ckpt`, `*.part`, `adapter/`, `adapter_model.*`, `*-adapter.zip`, `checkpoint-*/`,
  `forge_out/` and `forge_data/` (notebook outputs). Checked with `git check-ignore` on 11 sample paths. No tracked file
  matches an ignore rule.
- Scratch removed: the `/root/forge-mini-m6b` worktree (branch `m6b-colab` already squash-merged as #13, tree identical
  to main; its 5 symlinks were unlinked first so nothing outside it was touched). `/root/m6b-draft` was moved to the
  trash (`gio trash`; recoverable from ~/.local/share/Trash). Its 4 files were older drafts of code that's in main in a
  newer form; the only draft-only lines were 3 that main later fixed. The local branch `m6b-colab` is kept (no branch deletions).

## 2026-11-22 harness_v2 + gate v1.2 (Kirito) — made AFTER seeing the M8 v1 held-out failures
**Disclosure:** all three changes were decided after the M8 v1 held-out results and the failure analysis
(docs/results/m8_failure_analysis.md). Kirito's condition: every change is one general rule, applied the same way to
every library (train, dev, held-out) and to the teacher prompt. Nothing is tuned to a specific held-out failure.
The v1 results stay as they are (data/m8, git tag `harness_v1`, docs/results/m8_baselines.md). v2 is a new
`prompt_version` (harness_v2, Rule 5), frozen at git tag `harness_v2`.

### D-2026-11-22-1 — signature fix (bug fix)
- **Bug:** M3 parsed headers with libclang using only `-x c -std=c11 -I<include>`, with no system include paths. Every
  header that includes `<stddef.h>`/`<stdbool.h>` hit a fatal "file not found". libclang then spelled `size_t`/`bool`
  as `int`, and function-pointer parameters printed as `void (*)(...) name` (invalid C). The prompt's signature then
  contradicted the header excerpt in the same prompt. First seen on a training library (libyaml
  `yaml_parser_set_input_string`: `int size` vs `size_t size`).
- **Fix (`forge/headers.py`):** parse with the compiler's resource headers + /usr/include (0 diagnostics). Parameters are
  rendered from the declaration's own tokens (exactly as written in the header, incl. macros like `MZ_FILE`); the
  result type uses libclang's resolved spelling (`_Bool` printed as `bool`).
- **Why it's a bug fix, not tuning:** the signature now matches the header. A test checks this for every record in all
  splits: the same parameter count, and no identifier that isn't in the header declaration. The M3 parse is kept
  only for fuzzable classification, so fuzzable sets, train/dev splits and the frozen held-out 15 are byte-identical
  (existing tests). 134/136 signatures changed text: most only in spacing (`T * x` → `T *x`); the rest got real type fixes.

### D-2026-11-22-2 — harness_v2 setup-API context (neutral context, one rule)
- **Rule (`forge/headers.py`, identical for every library):**
  - Argument types = library-declared structs/unions reached from the target's parameters (through pointers/typedefs).
  - Lifecycle functions = other public functions from the same public headers that return a pointer to one of those
    types, or take a pointer to it as their FIRST parameter, and whose name contains a setup token (create, new,
    alloc, init, initialize, initialise, open) or a teardown token (free, delete, destroy, fini, finalize, finalise,
    deinit, end, close, release, cleanup, dealloc).
  - Plus the typedef/struct definitions of the argument types, then library typedefs used by the lifecycle functions'
    parameters (e.g. callback types).
  - Comments are stripped. Items are added in that priority order (header order within each), within a fixed budget
    of **500 C lexical tokens**. A struct definition that doesn't fit becomes its one-line forward typedef.
- **Budget chosen on train+dev ONLY, before any held-out context was computed:** smallest multiple of 100 that fits
  ≥ 95% of train+dev contexts uncut (120/121 at 500).
- **Prompt (`prompts/harness_v2.md`):** v1 plus one descriptive section, "Related declarations from the same public
  header(s): …", between the header excerpt and the rules; omitted when the context is empty. The rules text is
  byte-identical to v1 (test). No instruction was added, and nothing tells the model about missing includes.
- **Same prompt for the teacher:** `forge.client` builds every condition (teacher, teacher_ref, untuned, fewshot,
  tuned) with the same builder, so 405b_day.sh and the dataset builder pick up harness_v2 automatically.
- Few-shot set `fewshot_v2` = the same 3 training `good.c` fixtures and manifest. Only the user turns are rebuilt
  with harness_v2.
- **Why neutral context, not tuning:** it's mechanical extraction from the library's own public header, the same
  material the header excerpt already comes from, by one rule tested on a synthetic header.
  - The rules and the budget were fixed on training libraries. Held-out contexts were only measured as counts:
    non-empty 11/15, median 101 tokens, max 176 tokens. (Train: 83/108 non-empty, max 497; dev: 11/13, max 436.)
  - **Rule 5 note:** for held-out functions the task input is now the record plus this mechanically extracted context
    from the held-out public header (Kirito-approved). No held-out source file (.c) is read.
- **Disclosure while debugging a test:** I looked at one held-out record's header excerpt, cmp_skip_object_limit
  (its prompt input). It has an attribute after the declaration that the test's regex didn't expect. Only the test's
  parser was changed, not any rule.

### D-2026-11-22-3 — gate v1.2: per-function MIN_GAIN (SPEC E3 changed v1.2)
- `MIN_GAIN(fn) = min(10, ceil(0.5 × E_fn))`, where E_fn = instrumented edges of the target function. It comes from
  libFuzzer `-print_coverage` (COVERED_FUNC/UNCOVERED_FUNC lines) for the empty harness linked with the whole
  instrumented archive, in the sandbox. That's build metadata; no library source is opened.
- Computed for all 136 inventory functions by `scripts/compute_min_gain.py` and frozen in `config/min_gain.json`
  (`--check` reproduces it exactly). min_gain < 10: train 79/108, dev 7/13, held-out 12/15. A target missing from the
  table uses 10. `gate_version` "2"; `coverage.min_gain` records the value used.
- **Why a general rule, not tuning:** the v1 floor of 10 edges is a "did it run" check (G4). For a function with
  fewer than ~20 instrumented edges it demands coverage the function itself can't supply, regardless of harness
  quality. Scaling it by the function's own size applies to every library, and the cap keeps the v1 value for
  larger functions. Checks 3(b)/3(c) and N_RUN/MIN_EXECS are unchanged.
- **Fixture re-gate (`tests/gate/run_fixtures.py`, 3 repeats): 20/20 fixtures got their expected verdict, no flips,
  same fail reasons as M4.** Good fixtures pass (cJSON_Parse min_gain 2, ini_parse_string 2, yaml_parser_parse 10).
  Every bad fixture fails through crash/timeout/OOM, 3(b) or 3(c), never through 3(a).

### Run settings for harness_v2 evaluations
- **llama-server context:** `-c 16384` (8192 per slot; `FORGE_CTX`, default in run_baselines.sh). The longest v2
  few-shot prompt is 3,988 tokens (train), 3,948 (dev) and 3,106 (held-out), plus 1,200 output tokens, which doesn't
  fit v1's 4,096 per slot. A larger window doesn't change generations for prompts that fit; v1's prompts (max 1,956)
  fit in both.
- Everything else matches M8 v1: same student GGUF, sampling (1 greedy + 5 @ T=0.8, seeds base + idx), 4 gate workers
  with the server stopped.
- **Planned order:** dev check (13 functions) is reported only, with no changes based on it, then held-out.
  The v1 held-out harnesses are also re-gated with gate v1.2 (data/m8_regate_v12) to separate the prompt effect from
  the gate effect. v1 files are untouched.

### Results of the harness_v2 runs (2026-11-22) — reported only, nothing changed
- **Dev check** (13 functions, reported before the held-out numbers were known; no change made):
  - untuned: greedy 2/13, sampled 6/65, functions with ≥ 1 pass 3/13;
  - fewshot: greedy 2/13, sampled 9/65, functions with ≥ 1 pass 6/13.
- **Held-out** (15 functions; v1 → v1 harnesses re-gated v1.2 → v2), functions with ≥ 1 pass / sampled pass:
  - untuned: 0 → 1 → 1 functions; 0 → 1 → 1 of 75 sampled;
  - fewshot: 2 → 3 → 2 functions; 2 → 6 → 5 of 75 sampled; greedy 0 → 1 → 1 of 15.
  - Gate v1.2 explains the gain; harness_v2 adds none on held-out.
  - Compile rate dropped (untuned 16 → 6 / 90, fewshot 19 → 13 / 90). cmp stays at 0 passes and builds 0/120. Its
    v1 arity/invented-API errors are mostly gone, but 23 untuned cmp replies have no entry point, plus new identifier
    and type errors.
  - Full table: docs/results/m8_v1_vs_v2.md.
- The held-out v2 fewshot generation was interrupted by a power loss (~16:35, 35/90 written, file intact). It was
  resumed by sample_id at 22:06, with the same tag, model and settings.
- Per Kirito's rule, nothing (prompt, extractor, budget, gate) was changed because of these numbers.

## 2026-11-22 (evening) Kirito: keep harness_v2; no more prompt changes judged on held-out

### D-2026-11-22-4 — read-only check of the v2 held-out logs (no regeneration) → no presentation bug, nothing changed
- **Redefinitions / conflicting types from copying the setup context: none.**
  - 0 of 120 cmp replies (untuned + fewshot) contain a typedef/struct definition, a function-pointer typedef or a
    re-declared `cmp_` prototype. All 120 just `#include "cmp.h"`.
  - 0 cmp build-error tails mention redefinition, conflicting types or a previous definition. 46 of 97 tails are cut
    at 1,500 chars, but with nothing copied in the code no such error is possible.
- **The 23 untuned replies without `LLVMFuzzerTestOneInput`:** none echoes the context back (0% of their lines are
  context lines), and none is prose; there are no main() functions. **All 23 define the target function itself** (a
  body for e.g. `cmp_read_array`, a reimplementation) and nothing else.
  - The same failure mode was already in v1: all 5 of v1's untuned no-extract replies are the same thing.
  - Replies that define the target function (any reply), held-out: untuned v1 6/90 → v2 42/90; fewshot 0/90 → 0/90.
  - Dev v2: untuned 1/78, fewshot 1/78 (the fewshot one is dev's single no-extract reply; no v1 dev run to compare with).
  - *Corrected later on 2026-11-22.* The first count used a loose regex that also matched calls like
    `if (f(x)) {`, giving 21→51, 10→8 and dev 11/7. The 23/23 and 5/5 findings were right.
- **Decision (item 2 of Kirito's list): no change, no harness_v2.1.** (1) did not show a presentation defect: nothing
  is copied, echoed or redefined from the context. The rise in target re-implementation is a model behaviour seen
  only on held-out (no dev baseline exists), and changing the prompt for it would mean judging a prompt change on
  held-out, which Kirito ruled out. Flagged for Kirito.

### D-2026-11-22-5 — eval/teacher prompt FROZEN before the 405B day
- **Frozen prompt:** `harness_v2` = git tag `harness_v2` (d9dd0c8): prompts/harness_v2.md, prompts/fewshot_v2,
  forge/prompts.py, forge/headers.py (signature + setup context), forge/inventory.py, config/inventory.yaml,
  config/models.yaml.
  - It is the prompt for every condition: teacher (405B training data), teacher_ref, untuned, fewshot, tuned.
  - `tests/client/test_frozen_prompt.py` pins it: version, tag diff, no prompt override in any config, and the same
    builder for every condition.
- **Final eval:** all four conditions (teacher_ref, untuned, fewshot, tuned) are run on held-out **once**, with this
  prompt.
- **The held-out numbers so far are provisional** development numbers: M8 v1 (2026-11-21) and M8 v2 (2026-11-22).
- **Held-out was viewed twice during development:**
  1. the M8 v1 results and the v1 failure analysis (2026-11-21), which led to harness_v2 and gate v1.2;
  2. the M8 v2 results and the read-only v2 log check above (2026-11-22), which led to no change.
- **No held-out runs before the final eval.** Enforced:
  - `scripts/run_baselines.sh` refuses `SPLIT=heldout` unless `FORGE_FINAL_EVAL=1` (tested).
  - `scripts/405b_day.sh` preflight refuses if the prompt/inventory/client code differs from the tag.
- **teacher_ref on the 405B day (my reading; Kirito to confirm):** the 405B is only available that day, so
  `405b_day.sh` still *generates* teacher_ref for held-out. It writes it to `data/405b/sealed/` and does **not**
  gate, summarise or open it. It is gated with the other three conditions at the final eval. The dry run still gates
  its dev-only teacher_ref path to test plumbing.
- **Stand-in plumbing data regenerated with the frozen prompt:** `scripts/standin_data.sh` (same M5/M6 recipe) writes
  runs/standin_train_harness_v2 and runs/gen_smoke_harness_v2; `make dataset` reads them. The notebook test no longer
  relabels v1 rows. The v1 stand-in runs are kept.

## 2026-11-22 (late) Kirito decisions: sealed teacher_ref, final-eval category, gate Check 0

### D-2026-11-22-6 — teacher_ref sealed with a recorded hash (confirmed)
- On the 405B day, `405b_day.sh` writes held-out teacher_ref to `data/405b/sealed/` and does not gate, summarise or open
  it. When all rows exist, `forge.sealed seal` appends its SHA-256 and row count to this file, under "Sealed held-out
  outputs" below. An incomplete run is not sealed; rerunning resumes and then seals.
- At final eval, `scripts/final_eval_teacher_ref.sh` (requires `FORGE_FINAL_EVAL=1`) runs `forge.sealed verify` and
  refuses on any hash or row mismatch, or a missing record. Only then does it gate. Tests: tests/client/test_sealed.py.

### D-2026-11-22-7 — final-eval failure category "defines target/library symbol" (no prompt change)
- Reported for each condition (`scripts/compare_runs.py`; run_baselines.sh appends it to results.md as stages.md).
  It counts:
  - gated harnesses rejected by Check 0 (exact, via nm);
  - replies that never became a harness but define the target or another library-exported function (source-level).
- No prompt change for self-written target functions (Kirito).

### D-2026-11-22-8 — gate Check 0: harness may not define a library-exported symbol (soundness fix; can only reject)
- **Disclosure:** decided after viewing held-out (the v2 log check found replies that re-implement the target).
  It is a soundness fix: it can only turn a pass into a fail, never a fail into a pass. It applies to every condition,
  teacher data included. Held-out was NOT re-run.
- **Read-only audit first** (`scripts/audit_symbol_defs.py`), across every gated harness so far: fixtures, dev v2,
  held-out v1 / v1 re-gated / v2, stand-in v1 + v2, gen-smoke, batch test, 405B dry runs.
  - **0 of 78 passing harnesses define a library-exported symbol.** Each was checked exactly: compiled in the sandbox,
    then nm.
  - 22 gated harnesses define the target (source scan: held-out v2 19, v1 1 (also in the v1 re-gate), dev 1). All
    failed Check 1:
    - 20 with compile errors (mostly missing headers, undeclared identifiers, type errors);
    - 2 at link, with "multiple definition of `cmp_read_s8` / `crc32_z`": the library object holding the target was
      also pulled in.
  - No v1/v2/dev verdict would change under Check 0.
- **How the old gate handled it:**
  - **Link error** when the harness also uses something from the same archive member as the symbol it defines
    (duplicate definition).
  - **Check 3** when nothing pulls that member in. The harness's own uninstrumented copy runs instead, so the target
    is not covered and gain is low. Fixture `cjson/redefines_target.c` under gate v2: low_gain, target_not_covered,
    input_insensitive.
  - **Gap:** a correct harness that also defines another exported symbol living in an archive member it doesn't pull
    in links fine and PASSED gate v2. Fixture `libyaml/defines_lib_symbol.c` defines `yaml_emitter_flush`
    (writer.o): gate v2 pass, cov 1190.
- **Check 0 (SPEC E3 changed v1.3, gate_version 3):**
  - After compiling inside the sandbox, compare `llvm-nm --defined-only --extern-only harness.o` with the same
    listing for `lib<lib>.a` (excluding `__*`).
  - Any overlap → `defines_library_symbol`: build.ok false, not linked or run, clashing names in stderr_tail.
- **Fixture re-gate** (`tests/gate/run_fixtures.py`, 3 repeats): 22/22 expected; all 3 good fixtures still pass; both
  new fixtures fail via Check 0; every other bad fixture fails for the same reason as before. Tests:
  tests/gate/test_check0.py plus the fixture contract (tests/gate/expected.yaml).
- `run_baselines.sh` used to compare the gate files with the prompt tag as well. It now checks only the prompt and
  inventory files: the gate is versioned on its own (`gate_version` in every row, behaviour pinned by the fixture
  tests). Without this, the approved gate v3 would have blocked the final eval.

## 2026-11-22 (night) Kirito: tidy-up before the 405B details arrive

### D-2026-11-22-9 — the final eval records the gate version and refuses mixed versions
- `forge/final_eval.py` (requires `FORGE_FINAL_EVAL=1`) is the final report over all four conditions. It refuses unless:
  - exactly teacher_ref, untuned, fewshot and tuned are given;
  - each covers all 15 held-out functions with the frozen prompt_version;
  - every harness is gated;
  - all gate rows of all four conditions carry the same `gate_version`, equal to the current one (**v3**).

  It writes the gate version, prompt version and toolchain id into `final_metrics.json`. Tests: tests/eval/test_final_eval.py.
- The same check runs per run in `run_baselines.sh` (completeness step; it writes `run_info.json`) and in
  `final_eval_teacher_ref.sh` after gating. A resumed gate file can't silently mix versions.

### D-2026-11-22-10 — SEALED line committed automatically on the 405B day
- `405b_day.sh` calls `scripts/commit_sealed.sh` right after a successful seal. It checks:
  - the checkout is on `main`;
  - `docs/DECISIONS.md` is the only change;
  - every added line is a SEALED record or its header.

  It then commits on its own branch `m405b-sealed-<timestamp>`, pushes, opens a PR and squash-merges it (standing
  permission; no force-push, no branch deletion). If any check fails it changes nothing and prints a warning.
  Tests use a throwaway local repo and a stub `gh` (tests/client/test_commit_sealed.py).

### Batch-resume test fix, and a race in Check 0 it found
- `tests/gate/test_batch_resume.sh` now kills the batch once `KILL_AT_ROWS` (5) rows exist, polling every 0.1 s with a
  180 s timeout, instead of after a fixed 6 s.
- **Real bug, found by running it 10× under `make test` load:** 9/10 passed. Check 0's `library_exports()` (PR #19)
  used one fixed scratch dir per library, so parallel gate workers or concurrent gate processes raced on it
  (FileExistsError / FileNotFoundError) and the batch crashed. With 3–4 gate workers this could have hit the 405B day.
- **Fixed:** a lock plus a fresh `mkdtemp` scratch dir per lookup. Regression test: 16 threads × fresh cache plus 6
  processes. The old code fails it 16/16; the new code passes. Gate verdicts are unchanged (gate_version stays 3; the
  fixture contract passes).
- **Also found under load:** 1 of 5 background `make test` runs failed the sandbox check "no fork-bomb processes left
  on host" (186 still listed). Containment held: 252 children, then EAGAIN. The check ran `pgrep` right after
  `sandbox_run` returned, while systemd was still tearing down the scope. It now waits up to 15 s and still fails if
  any process survives longer. No sandbox limit was changed.

## 2026-11-23 Kirito: the final eval as one rehearsed command, dataset report + thresholds, 405B-day backup

### D-2026-11-23-1 — `scripts/final_eval.sh`: the final eval is one resumable command
- **Was:** manual steps in PC_HANDOFF §6 across run_baselines.sh, final_eval_teacher_ref.sh, `forge.evaluate campaign`,
  compare_runs.py and `forge.final_eval`. Held-out runs only once, so a wrong hand-typed step can't be redone.
- **Now:** `FORGE_FINAL_EVAL=1 bash scripts/final_eval.sh` → `data/final_eval/`. Order: preflight → untuned + fewshot
  (run_baselines.sh, `config/student.local.yaml`, → `student/`) → tuned (run_baselines.sh, `config/student.tuned.yaml`,
  → `tuned/`) → teacher_ref (final_eval_teacher_ref.sh: verify the seal, then gate, → `teacher_ref/`) → campaign
  (`forge.evaluate campaign` over every passing harness of all four conditions, one process, one machine) → report
  (`forge.final_eval` → `results.md`, `final_metrics.json`; `forge.report review` → `review.md`). Rerunning resumes
  (generation and gating by sample_id, the campaign by (sample_id, run)). Eval sampling comes from config/models.yaml
  via run_baselines.sh/forge.client, unchanged.
- **Preflight, before anything runs, printing every failure at once** (`--check` runs only this):
  `FORGE_FINAL_EVAL=1` (checked first, alone); prompt files equal tag harness_v2; gate version 3 (`EXPECT_GATE=3`, so
  a future gate change has to be adopted by editing the script); held-out set = the frozen 15; untuned and tuned GGUFs
  exist with their configured SHA-256; the tuned config's `model_file`/`model_sha256` are not OPEN, it isn't
  `rehearsal_only`, its student is the G3 model, and it isn't the untuned file or model_id; the sealed teacher_ref
  exists and verifies against its SEALED record in docs/DECISIONS.md (the ledger can't be overridden on held-out);
  campaign exactly 3 × 300 s (SPEC E6); ≤ 4 gate/campaign workers (Rule 16); llama-server built; ≥ 5 GB free.
  `inputs.jsonl` records these inputs (hashes, git HEAD, machine) on every start.
- **`config/student.tuned.yaml`** (new, modelled on student.local.yaml): `model_file` and `model_sha256` OPEN.
  `model_id: qwen2.5-coder-1.5b-instruct-forge-v1-q4_k_m` is my label (it goes into every tuned sample_id).
- **`forge.final_eval`:** writes `results.md` (was `final_results.md`): E6 table with a campaign column, models per
  condition, failure stages incl. "defines target/library symbol", and a campaign table. `--campaign` refuses unless
  every passing harness of every condition has exactly R runs of S seconds, all with one `machine_id`; on held-out
  R × S must be 3 × 300. `--split dev` is the rehearsal: no FORGE_FINAL_EVAL, refuses non-dev rows, and the table is
  labelled "REHEARSAL … plumbing only, NOT results".
- **Campaign order (my change; no campaign has run for real, so nothing changes retroactively):** tasks are
  interleaved: every first run before any second run, and within a run ordered by sample_id (a hash) instead of by
  condition. Before, one condition's harnesses all ran before the next condition's, so a machine that slows down over
  hours (heat, background load) would have favoured whichever condition came first.
- **run_baselines.sh:** refuses a config whose `model_file`/`model_sha256` is OPEN; a `rehearsal_only: true` config is
  refused on held-out (and may use a non-G3 student on dev); the per-run table label shows the config's model_id
  (was hard-coded "Qwen2.5-Coder-1.5B-Instruct").
- **final_eval_teacher_ref.sh `--dev`** (rehearsal only): no FORGE_FINAL_EVAL; the seal is checked against
  `SEAL_LEDGER` instead of DECISIONS.md, and every row must be a dev function, so a private ledger can never be used
  for held-out data. The held-out path is unchanged.
- **Rehearsal (`--dev`) inputs — my choices:**
  - teacher_ref = the stand-in teacher (config/teacher.local.yaml, the same model standin_data.sh uses) run with
    condition `teacher_ref` and the eval sampling on the 13 dev functions (78 rows). `scripts/standin_data.sh` now also
    writes this file (`runs/standin_teacher_ref_harness_v2/gen_teacher_ref.jsonl`) and seals it into a rehearsal ledger
    next to it (`SEALED.md`), as 405b_day.sh does with the real file and DECISIONS.md. Its older outputs are condition
    `teacher` with 4 × T=0.8 and no greedy sample, which final_eval correctly refuses as teacher_ref.
  - tuned = the existing 0.5B CPU-smoke adapter GGUF from M6 (`runs/export/qwen2.5-coder-0.5b-smoke-lora-q4_k_m.gguf`,
    SHA-256 6ae17597…), via `config/student.tuned.rehearsal.yaml` (`rehearsal_only: true`). Not retrained: that adapter
    was trained on the harness_v1 stand-in data, which doesn't matter for plumbing, and retraining would overwrite it.
  - campaign 1 × 10 s; output `runs/final_eval_rehearsal/`.
- Tests (tests/eval/test_final_eval.py, test_final_eval_sh.py) run the shell script with `--check` only, so a test can
  never start a held-out run.

### D-2026-11-23-2 — rehearsal of the final eval on the 13 dev functions: PASS (plumbing only)
- `scripts/standin_data.sh` (unit forge-standin-ref, 08:48–09:00): stand-in teacher_ref on dev, 78/78 rows, sealed
  into `runs/standin_teacher_ref_harness_v2/SEALED.md` (sha256 5c71ef90…). The train/dev stand-in outputs were
  already complete and were skipped.
- `bash scripts/final_eval.sh --dev` (unit forge-final-eval-rehearsal, 09:00:38–09:38:17, exit 0) →
  `runs/final_eval_rehearsal/`: preflight OK → untuned 78 + fewshot 78 generated (1.5B student, ~13 + ~15 min) and
  gated → tuned 78 (0.5B smoke GGUF, 5 min) gated → teacher_ref seal verified, then 78 gated. 312 harnesses, all
  gate v3, 0 infra errors → campaign: 35 passing harnesses × 1 × 10 s on one machine (laptop-125h), 3.5 min →
  `results.md`, `final_metrics.json`, `review.md`.
- Plumbing numbers (stand-ins; they mean nothing): greedy 2/13 in every condition; functions with ≥ 1 pass: untuned 3,
  fewshot 5, tuned 3, teacher_ref 4.
- Rerunning the same command took 13.5 s: every step skipped (0 generated, 0 gated, 35/35 campaign runs done) and the
  output files were byte-identical.
- `405b_day.sh --dry-run` with the new backup step: rc 0, wrote
  `runs/405b_dryrun_backups/forge-mini-405b_dryrun-20261123-093935.tar.gz` + `.sha256`.
- Held-out refusals today (the real command, not --check): without `FORGE_FINAL_EVAL=1` → rc 2; with it → rc 2,
  listing "tuned model_file and model_sha256 still OPEN", "no SEALED record … in docs/DECISIONS.md" and "sealed file
  missing"; `data/final_eval/` not created. With a filled tuned config and an unsealed file (`--check`) → rc 2 with
  only the SEALED-record reason.
- Estimate for the real held-out run on this laptop: generation ~45–50 min (3 × 90 requests), gating ~5 min, campaign
  about 7.5 min per passing harness with 2 workers (3 × 5 min each), e.g. ~5 h for 40 passing harnesses.
  `CAMPAIGN_JOBS=4` (Rule 16 maximum with no model server) would halve it.

### D-2026-11-23-3 — dataset report; minimum dataset size OPEN (Kirito decides before the 405B day)
- `forge.dataset` (`make dataset`) prints a report after every build: per library the teacher rows, gated, passed,
  gate pass rate (before dedup), rows kept in train/val, and functions covered vs available (train and dev), plus
  totals and the train/val counts. Also written to `data/dataset/report.json`; `stats.json` gains `source`.
- `config/dataset.yaml`: `min_train_rows: OPEN`, `min_functions_covered: OPEN` (distinct train-split functions with
  ≥ 1 row in train.jsonl). A build from real teacher rows is refused while either is OPEN, or below them once
  decided; nothing is written then, so `data/dataset/` keeps the previous build.
- **My reading (Kirito may override):** the thresholds are for the real 405B data. A build whose rows all come from the
  local stand-in endpoint (`local-llamacpp`) is labelled PLUMBING and not held to them, because the stand-in data
  (10 train rows) would fail any sensible minimum and break the laptop plumbing (`make dataset` default,
  train-smoke, the notebook test). Any other endpoint counts as real (fail-safe). Mixing stand-in and real rows is
  always refused. So today `make dataset DATASET_RUNS=data/405b` refuses, and plain `make dataset` (stand-in) builds.
- **DECIDED 2026-11-23 by Kirito: 100 / 30, see D-2026-11-23-5.** The suggestion as first written:
  - `min_train_rows: 100`. With effective batch 16 (4 × grad_accum 4) and 3 epochs, 100 rows give about 19
    optimiser steps. Fewer than that, and "tuned ≈ untuned" would only show the adapter barely trained, not that the
    method failed. 100 is 23% of the 432-row maximum (108 train functions × 4 samples), so it needs roughly a 25%
    gate pass rate after dedup. For scale, the 1.5B stand-in passed 10.6% (17/160) with the same prompt.
  - `min_functions_covered: 30` of 108 train functions (28%). The claim is about libraries the student never saw;
    rows piled onto a few APIs teach templates for those APIs, not harness writing. The stand-in reached 10.
  - Optional, not added: at least one covered function in each of the 6 training libraries.
  - Both are floors for "worth training", not targets. Check them right after the run while the 405B is still
    available: a top-up would be more samples for uncovered functions (`forge.client --samples K` resumes past the
    first 4, no frozen file changes), which needs your OK.

### D-2026-11-23-4 — 405B-day backup
- `scripts/405b_day.sh` ends with `scripts/backup_405b.sh`: `~/forge-mini-backups/forge-mini-405b-<timestamp>.tar.gz`
  of `data/405b/` (sealed file included; it's only copied, not opened) plus `<archive>.sha256`. The archive is read
  back (`tar -tzf`) and the checksum verified before the reminder to copy both off the laptop is printed. Each
  completed run writes a new timestamped pair; nothing is overwritten or removed. A dry run backs up
  `runs/405b_dryrun` into `runs/405b_dryrun_backups/` instead. `FORGE_BACKUP_DIR` overrides the destination.
- docs/SERVER_DAY.md: new step 6, and "After the day" starts with copying the backup off the laptop and checking it.

## 2026-11-23 (later) Kirito: dataset thresholds decided, one extra teacher pass on the 405B day

### D-2026-11-23-5 — min_train_rows 100, min_functions_covered 30 (DECIDED before any 405B data exists)
- **Decided** by Kirito, 2026-11-23 09:45 IST: `config/dataset.yaml` `status: DECIDED`, `min_train_rows: 100`,
  `min_functions_covered: 30` (the values suggested in D-2026-11-23-3). A test pins them
  (`tests/dataset/test_dataset.py::test_thresholds_decided_and_pinned`).
- **Evidence that no 405B data exists yet** (checked 2026-11-23 09:47 IST, before the change): `data/405b/` holds only
  `405b_day.log`, whose two runs (2026-11-20, 2026-11-22) both stopped at "PREFLIGHT FAIL: config/teacher.405b.yaml still
  OPEN"; 0 files under `data/` and `runs/` contain a row with endpoint `405b`; `~/forge-mini-backups/` doesn't exist;
  `config/teacher.405b.yaml` is still OPEN (G1).
- **Fallback (Kirito):** if the 405B run comes in under either threshold and access time remains, `405b_day.sh` runs
  ONE extra pass: 4 more samples at T=0.8 for the train functions with 0 passing harnesses, then gates and rebuilds the
  dataset. If it's still under, it stops and reports. The thresholds are never lowered and the gate never loosened to
  get past them.
- **Implementation:** `scripts/dataset_fallback.sh`, called by `405b_day.sh` right after the teacher gate.
  - Builds the dataset (`forge.dataset --status-json`) into `data/dataset/` and compares the numbers with
    config/dataset.yaml. The real 405B build is refused (nothing written) below the thresholds, as before.
  - Under either one → targets = train functions the teacher run covered with no gate-passing harness
    (`zero_pass_train_fns`). The pass is `forge.client --condition teacher --samples 8 --fn-id …`: teacher samples
    0–7 with the teacher's T=0.8, so 0–3 are skipped as existing and exactly sample_idx 4–7 (seeds 5–8) are new. No
    frozen file changes (config/models.yaml, forge/client.py untouched). Rerunning can't start a second pass.
  - Then `forge.gate batch` (resumable) and a rebuild. Meets → exit 0. Still under → exit 4 with "STOP … Report to
    Kirito". 405b_day.sh then still writes the summary and the backup, and exits 4 with a STOPPED line.
  - **"Access time remains" (my reading):** `access_ends` in the teacher config, if it's a time, must be ≥ 10 min
    away, AND the endpoint must answer `GET /models` with 200. While `access_ends` is unknown (OPEN), only the health
    check decides. If the estimated pass time exceeds the time left, it warns and runs anyway: whatever completes is
    gated and kept, and a rerun resumes it. No access → no pass → exit 4.
  - **Guards:** thresholds only from `config/dataset.yaml`, no override; the gate only with `config/gate.yaml`
    (no `--config`). The script refuses (exit 2) if config/dataset.yaml, config/gate.yaml or config/min_gain.json
    differ from the committed version.
  - `--dry-run` (405b_day.sh --dry-run) reports the thresholds into `runs/405b_dryrun/dataset` and never runs the pass.
- **Tests:** tests/client/test_dataset_fallback.py runs without a model: dry run, access ended, endpoint unreachable,
  and no overrides. tests/client/test_dataset_fallback_standin.py runs the real flow with the stand-in teacher on
  2 train functions × 4 samples (far under 100/30): one extra pass with sample_idx 4–7 only for the 0-pass functions,
  gated, dataset rebuilt, exit 4, a rerun adds nothing, and config/ is unchanged. It's skipped if the stand-in model
  is missing or a model server is already running.

