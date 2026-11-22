# FORGE-Mini — draft write-up (METHODS ONLY; no results yet)

Status: draft, 2026-11-22. Every statement below comes from the repository: MASTER.md, docs/SPEC.md (v1.3),
docs/DECISIONS.md, config/, forge/, scripts/. Anything not yet known is marked **TODO**. No results are reported here;
the held-out numbers obtained during development (M8 v1/v2) are provisional and deliberately left out (see §6.4).

## 1. Problem and claim

Writing libFuzzer harnesses for C libraries is skilled, repetitive work. FORGE-Mini tests one narrow claim in a small
student pilot:

> A small open code model, fine-tuned on libFuzzer harnesses written by a large teacher model and kept only if they
> pass a sandboxed check, writes more *working* harnesses for C libraries it never saw than the same model untuned or
> prompted with a few examples.

This is a pilot study, not a research claim. Honest measurement takes priority over impressive numbers: we make no
significance claims and no claims of bugs found (MASTER Part B, SPEC E6).

## 2. Pipeline overview: teacher → gate → SFT → eval

1. **Inventory** (`forge/inventory.py`). Public function declarations are extracted mechanically from each library's
   exported header(s) with libclang and classified as fuzzable by fixed rules:
   - *buffer+length*: a byte pointer followed by an integer length;
   - *c_string*: a `const char *`;
   - *other*: reads through the library's input context.

   Training-library functions are split per library into train (~90%) and dev (~10%) with a fixed seed.
2. **Teacher generation** (`scripts/405b_day.sh`, `forge/client.py`). A large "teacher" model (the college-hosted 405B)
   writes 4 harnesses per train+dev function at T = 0.8. The OpenAI-compatible client is resumable by `sample_id`.
   **TODO:** exact teacher model name/version and API details (G1, pending the operator).
3. **Gate** (`forge/gate.py`, §4). Every harness is built and run in a sandbox and kept only if it passes checks 0–3.
4. **Dataset** (`forge/dataset.py`):
   - keeps only gate passes of the `teacher` condition from train/dev functions, refusing held-out functions and eval
     conditions;
   - deduplicates by whitespace-normalised SHA-256;
   - rebuilds each prompt from the function record and drops samples whose prompt hash no longer matches;
   - writes chat-format `train.jsonl` / `val.jsonl`.
5. **SFT** (`train/train_qlora.py`): QLoRA on the student, configured in `train/qlora_config.yaml`:
   - student: Qwen/Qwen2.5-Coder-1.5B-Instruct (Apache-2.0) @ `2e1fd397`;
   - 4-bit NF4 with double quantisation;
   - LoRA r = 16, α = 32, dropout 0.05 on q, k, v, o, gate, up and down projections;
   - 3 epochs, lr 2e-4 cosine, warmup 3%, batch 4 × grad-accum 4, max_seq_len 2048, loss on the assistant turn only;
   - bf16 on GPUs with compute capability ≥ 8; otherwise float16 compute with dynamic loss scaling (e.g. a free T4
     via `train/colab_train.ipynb`).

   **TODO:** which hardware ran the real training (GPU PC or Colab/Kaggle), and the dataset size.
6. **Export and serve.** `train/export_gguf.sh` merges the adapter, converts it to f16 GGUF and quantises it to
   Q4_K_M with llama.cpp @ `4783b114`. The untuned baseline went through the same export path from the same HF
   snapshot, so the conditions differ only by the adapter.
7. **Final eval** (§5): all four conditions on the held-out functions, once, with the frozen prompt and gate v3.

## 3. Libraries, prompt and sandbox

### 3.1 Libraries (commits pinned in `config/libs.yaml`)
- **Training libraries:** cJSON `6d9f2443`, inih `18d8e283`, libyaml `90a56d45`, lz4 `e5b51744`, zlib `99623ef7`,
  miniz `2c50092b`. Totals: 121 fuzzable functions, of which train 108 and dev 13.
- **Held-out libraries:** cmp `e564b7a0` (MIT) and libcsv `b1d52128` (LGPL-2.1).
- **Held-out set (15 functions, frozen 2026-11-20 before any generation):**
  - libcsv: all 5 fuzzable functions;
  - cmp: a random sample of 10 of its 65 fuzzable functions, `random.Random(2026112001)`. The cap was
    min(25, 2 × libcsv's count), per Kirito's balance rule.
  - Frozen copy: `config/heldout_sample.json`.

### 3.2 Prompt (frozen: `harness_v2`, git tag `harness_v2`)
One template is used for every condition (teacher, teacher_ref, untuned, fewshot, tuned) and is built only from the
function's inventory record. It contains:
- the signature, rendered from a libclang parse with system include paths and with parameters exactly as written in
  the header;
- the header declaration with its doc comment (≤ 1,500 chars);
- a "related declarations" section, extracted by one rule for every library: functions that create, initialise or
  free the target's argument types, plus their type definitions, capped at 500 C tokens (budget chosen on train+dev
  only);
- eight fixed rules (one C file, include the header, no `main`, derive every argument from the fuzz bytes,
  NUL-terminate C strings, free everything, check sizes, reply with one ```c block).

The `fewshot` condition adds 3 examples taken only from training-library `good.c` gate fixtures (cJSON_Parse,
ini_parse_string, yaml_parser_parse).

### 3.3 Toolchain and sandbox
- **Toolchain:** clang/LLVM 23.1.6 from apt.llvm.org (`toolchain_id clang-23.1.6+5b10d2d74929-deb12-20261116`).
  - Libraries are built as instrumented static archives (`-fsanitize=fuzzer-no-link,address,undefined
    -fno-sanitize-recover=undefined`).
  - Harnesses are compiled with ASan+UBSan but no coverage instrumentation, so coverage counts library edges only.
    We verified that an uninstrumented harness adds no edges.
- **Sandbox** (`tools/sandbox_run`): bubblewrap inside a systemd user scope:
  - no network; read-only root; only the job directory is writable; the home directory is invisible; the environment
    is cleared;
  - limits: MemoryMax 2 GiB with no swap, TasksMax 256, CPUQuota 200%, an outer timeout.
  - Every limit is demonstrated by `tests/sandbox/` (network blocked, 4 GiB allocation killed, fork bomb contained,
    and so on).

## 4. The gate (gate_version 3; SPEC E3)

Each harness is checked against its library and target function, using a fixed seed corpus per library. Held-out
seeds are generic only (empty, `{}`, `a`, `\n`). Verdicts use a fixed execution count and seed, never wall-clock
time, so they don't depend on machine speed (ADR-003).

| check | what it does | why it exists |
|---|---|---|
| **0 — symbol soundness** (v1.3) | After compiling, the harness object's defined external symbols (`llvm-nm`) must not overlap the symbols the library archive exports. Otherwise the harness is not linked → `defines_library_symbol`. | A harness that defines the target or another library function can replace library code. The pre-v1.3 gate caught a redefined target via link errors or check 3, but a harness that also defined a symbol living in an archive member it never pulled in could pass (shown by fixture `libyaml/defines_lib_symbol.c`). It can only reject. |
| **1 — build** | Compiles and links per E1 in the sandbox within 60 s. | Unbuildable code is not a harness. |
| **2 — run** | `-runs=20000 -seed=1 -max_len=4096 -timeout=5 -rss_limit_mb=1536`. A crash, timeout or OOM before MIN_EXECS = 1000 executions, or zero executions, fails. A crash after that passes with `late_crash` and is saved for triage, never counted as a bug. Hitting the wall-clock cap is an infrastructure error, not a verdict. | Separates harness bugs (crashing at once) from genuine findings, deterministically. |
| **3a — gain** | `final_cov − empty_cov ≥ MIN_GAIN(target)`, with MIN_GAIN = min(10, ⌈0.5 × instrumented edges of the target function⌉), frozen per function in `config/min_gain.json` (v1.2). | A "did it run" floor. A fixed 10 was impossible to meet for tiny wrapper functions (e.g. a 1-edge wrapper), whatever the harness quality. |
| **3b — target reached** | The target name appears in the harness source (comments stripped), and libFuzzer's `-print_coverage` lists the target as covered. | Rejects harnesses that never call the target (fixture `no_call.c`). |
| **3c — input-sensitive** | Final coverage > coverage of a run on the first seed only (`INITED cov`). | Rejects harnesses that ignore the fuzz bytes (fixture `ignores_input.c`). |

- **Fixture contract:** 22 hand-written fixtures in 3 training libraries (`tests/gate/expected.yaml`): good, crash,
  hang, oom, no_call, ignores_input, missing_nul, redefines_target and defines_lib_symbol. All get their expected
  verdict, 3/3 repeats with no flips.
- **Calibration note (G4):** empty_cov = 0 for every library, so 3a is a liveness floor; 3b and 3c do the real
  filtering. Thresholds were frozen before any model-generated harness was gated.

## 5. Evaluation protocol and metrics

- **Conditions:**
  - `untuned`: the student with the plain prompt;
  - `fewshot`: the student with 3 training examples;
  - `tuned`: the student plus the QLoRA adapter;
  - `teacher_ref`: the teacher on held-out, as a reference.
- **Sampling (eval protocol v1.1; identical for every condition):** per held-out function, 1 greedy sample (T = 0,
  `sample_idx` 0) plus 5 samples at T = 0.8, top_p 0.95 (`sample_idx` 1–5), `seed = 1 + sample_idx`,
  max_tokens 1200. That gives 15 × 6 = 90 harnesses per condition.
- **Serving:** llama.cpp `llama-server`, 2 slots, context 16,384, CPU, the same Q4_K_M export path for untuned and
  tuned. **TODO:** confirm the final-eval machine (laptop vs GPU PC) and that all conditions ran on it.
- **Metrics (SPEC E6 v1.1):**
  - *primary:* greedy working-harness rate = functions whose greedy harness passes ÷ 15, with a Wilson 95% interval
    and raw counts;
  - mean pass rate over the sampled harnesses: pooled passing T = 0.8 harnesses ÷ 75. No CI, because samples are
    clustered within functions;
  - number of functions (of 15) with ≥ 1 passing harness;
  - secondary: compile rate, mean edge gain of harnesses that build;
  - failure stages per condition, including a separate **"defines target/library symbol"** category: check-0
    rejections plus replies that define the target or another library function instead of a harness;
  - final fuzz campaign: each passing harness 3 × 5 min, all conditions on the same machine, mean and min–max coverage;
  - a hand-review sheet: 10 random harnesses per condition, scored for argument handling, NUL termination and cleanup.
- **Consistency guards:**
  - `forge.final_eval` refuses unless all four conditions cover the 15 functions with the frozen prompt and every
    harness is gated with the same, current gate version (v3);
  - the gate version is recorded in every gate row and in the final metrics.

## 6. Contamination and leakage controls

1. **Held-out choice (A7/G2).** Candidates were rejected if public libFuzzer harnesses existed (GitHub code search,
   OSS-Fuzz, in-repo fuzz directories, harness PRs):
   - parson: an OSS-Fuzz-gen harness in PR #214;
   - tinyexpr: PR #114, and a harness printed in an OSS-Fuzz blog post;
   - tomlc17 and tinycbor: public harnesses.

   No public harness was found for libcsv. cmp has one indirect hit: a harness in Bitkey's firmware that fuzzes its own
   msgpack layer through cmp's context type. We record that as a low contamination risk.
2. **No held-out source in prompts or training (Rule 5).**
   - Held-out source files were never opened to write prompts, examples or harnesses.
   - The task input for a held-out function is its mechanically extracted record (signature, header excerpt,
     setup-API context from its public header).
   - The client refuses held-out functions for the `teacher` (training data) condition, and the dataset builder refuses
     them as well.
   - Few-shot examples come only from training-library fixtures.
3. **Prompt freeze.** harness_v2 is frozen at a git tag before the 405B day. Tests and every run script check that the
   prompt files equal the tag, and any change needs a new `prompt_version`.
4. **Sealed teacher_ref.** The teacher's held-out outputs are generated on the 405B day, the only time the teacher is
   available, into `data/405b/sealed/`. They are not gated, summarised or opened until the final eval:
   - their SHA-256 and row count are recorded in DECISIONS.md and committed automatically;
   - the final eval verifies that hash before gating.
5. **Held-out runs.** Held-out runs only once, at the final eval, enforced by `FORGE_FINAL_EVAL=1`.
6. **Held-out viewed twice during development** (disclosed):
   - **M8 v1** (2026-11-21): results plus a failure analysis. This led to the signature fix, the setup-API context
     (harness_v2) and the per-function MIN_GAIN (gate v1.2).
   - **M8 v2** (2026-11-22): results plus a read-only log check. This led to no prompt change. A later audit added
     gate check 0 (a soundness fix that can only reject).

   Every change after viewing is a single general rule, applied to all libraries and the teacher. They are listed
   with their reasons in DECISIONS (D-2026-11-22-1 … -8).

## 7. Threats to validity

- **Small n.** 15 held-out functions from 2 libraries (cmp 10, libcsv 5): wide intervals (e.g. Wilson 0/15 →
  0–20.4%). The 6 samples per function are not independent.
- **Development choices after viewing held-out.** The prompt (harness_v2) and the gate (v1.2, v1.3) changed after
  held-out results were seen twice. All changes are general rules and are disclosed, but an influence on design
  choices cannot be excluded. The final eval is the only clean held-out measurement.
- **Single teacher.** One 405B model generates all the training data, so results may not transfer to other teachers.
  It may also have seen the training (or held-out) libraries during pre-training. **TODO:** teacher identity and
  training-data cutoff.
- **Gate as a proxy.** Passing the gate (builds, runs 20,000 inputs without an early crash, reaches the target,
  responds to input) is evidence of a working harness, not of a good one. Hand review covers part of the gap.
  3a is only a liveness floor.
- **Held-out library traits.** cmp needs a context with a reader callback; libcsv's output functions are tiny. Either
  can dominate the rates. The held-out set is also small and specific.
- **Quantised CPU inference.** The student is evaluated as Q4_K_M GGUF on CPU (llama.cpp), not at full precision.
  The same export path applies to every student condition.
- **Contamination residue.** cmp's indirect public harness (§6.1). Public fuzzers exist for the training libraries
  (allowed, but never used as training data).
- **Prompt context window.** v2 runs used a larger server context (16,384) than v1 (8,192), because few-shot prompts
  grew. This shouldn't matter for prompts that fit either window; not verified directly.

## 8. Final results (placeholders — to be filled once, at the final eval)

Table 1 — held-out (15 functions), gate v3, prompt harness_v2. **TODO**

| condition | greedy working (Wilson 95%) | sampled pass rate (T=0.8) | fns with ≥ 1 pass | compile rate | mean edge gain |
|---|---|---|---|---|---|
| untuned | TODO | TODO | TODO / 15 | TODO | TODO |
| fewshot | TODO | TODO | TODO / 15 | TODO | TODO |
| tuned | TODO | TODO | TODO / 15 | TODO | TODO |
| teacher_ref | TODO | TODO | TODO / 15 | TODO | TODO |

Table 2 — first failing gate stage per condition (harnesses of 90). **TODO**

| stage | untuned | fewshot | tuned | teacher_ref |
|---|---|---|---|---|
| defines target/library symbol | TODO | TODO | TODO | TODO |
| no harness | TODO | TODO | TODO | TODO |
| build fail | TODO | TODO | TODO | TODO |
| crash < MIN_EXECS | TODO | TODO | TODO | TODO |
| gain < MIN_GAIN | TODO | TODO | TODO | TODO |
| target not reached | TODO | TODO | TODO | TODO |
| input-insensitive | TODO | TODO | TODO | TODO |
| pass | TODO | TODO | TODO | TODO |

Table 3 — fuzz campaign, 3 × 5 min per passing harness, same machine: mean (min–max) coverage. **TODO**

Table 4 — training data: teacher harnesses generated / passing the gate / kept after dedup (train, val). **TODO**

Table 5 — hand-review sheet scores (args / nul / cleanup), 10 per condition. **TODO**
