# STATUS

## Disk baseline (Rule 15) — recorded in M0, 2026-11-20 16:10 IST
- `/` used: 12484001792 bytes (12 GB) per `df -B1 /` (virtual disk max 1007G; track growth, stop at +60 GB → 72.5 GB used)
- `~/forge-mini`: 480K per `du -sh`
- Stop if `~/forge-mini` > 40 GB.

## Milestones
| M | State | Notes |
|---|---|---|
| M0 | PASS | PR squash-merged into main |
| M1 | PASS | sandbox + toolchain; 14/14 sandbox tests |
| M2 | PASS | 5 libs built in sandbox; empty_cov=0 for all, stable |
| M3 | PASS | 41 functions (train 22, dev 4, heldout 15: cmp 10 sampled + libcsv 5) |
| M4 | PASS | G4 decided (option A); thresholds frozen |
| M3b | PASS | +lz4, zlib, miniz → 121 train+dev (train 108, dev 13); held-out 15 unchanged |
| M5 | PASS | client + stand-in teacher + 405b_day.sh; gen-smoke 52/52 extracted, 4 pass (plumbing only) |
| M6 | PASS | dataset builder, CPU LoRA smoke on 0.5B, GGUF export loads in llama-server |
| M7 | PASS | wilson/evaluate/report + campaign runner; make test-eval 10/10 |
| G3 + eval v1.1 | PASS | 2026-11-21: student = Qwen2.5-Coder-1.5B-Instruct; eval = 1 greedy + 5 @ T=0.8 per fn (before any held-out generation) |
| M8 | PASS | 180/180 gated; greedy 0/15 both; fewshot 2/75 sampled (2 fns), untuned 0/75; tag harness_v1 |
| M6b | PASS | train/colab_train.ipynb (generated, verbatim config+script); CPU data-loading test only, not run on a GPU |
| M6b cleanup | PASS | fp16 path: float16 compute + loss scaling (guarded, tested); bnb 0.50.2 pinned in requirements-train.txt; repo audit; scratch removed |
| M8 failure analysis | PASS | report only (docs/results/m8_failure_analysis.md); nothing fixed; `git gc --prune=now` run (.git 119M → 564K) |
| harness_v2 + gate v1.2 | PASS | signature fix, setup-API context (500 C-token budget), per-function MIN_GAIN; fixtures 20/20 |
| v2 dev check | PASS | untuned 2/13 greedy, 3/13 fns; fewshot 2/13 greedy, 6/13 fns (reported only) |
| M8 v2 held-out | PASS | fns ≥1 pass untuned 0→1→1, fewshot 2→3→2 (v1 → v1+gate v1.2 → v2); harness_v2 adds no held-out gain |
| prompt freeze + 405B preflight | PASS | harness_v2 frozen (tag); no v2.1 (no presentation bug); held-out only at final eval; stand-in data v2; dry run OK |
| gate v3 check 0 + sealing | PASS | teacher_ref sealed w/ sha256 verify; final-eval 'defines target/library symbol' category; check 0 (no lib symbol defined) |
| final-eval tidy-up | PASS | final_eval gate-version check; SEALED auto-commit; batch-resume test 10/10 under load (+ check-0 race fixed); methods DRAFT.md |
| final eval as one command | PASS | scripts/final_eval.sh (held-out refuses w/o FORGE_FINAL_EVAL=1, OPEN tuned GGUF, SEALED record); dev rehearsal 09:00–09:38 rc 0; dataset report + OPEN thresholds; 405B-day backup |
| dataset thresholds + fallback | PASS | 100 rows / 30 fns DECIDED before any 405B data; 405b_day.sh runs one extra pass (4 @ T=0.8 for 0-pass train fns) if under, then stops and reports |

## Run reports

### 2026-11-20 — M0
FORGE-Mini · M0 bootstrap · PARTIAL
Done:
- `make check-env` → report prints (Debian 12, WSL2, 18 CPUs, 10 GiB RAM, no NVIDIA)
- `make test` → secret scan 15/15 pass (runtime-built dummies blocked incl. hook mode; MASTER.md + docs pass)
- Part F skeleton, GLOSSARY/SPEC copied verbatim, ADR-001…005 seeded, `setup/system_packages.sh` written (not run)
- Disk baseline above
Assumed: LLVM_N=23 (overridable); local git identity "FORGE-Mini agent <forge-mini-agent@localhost>"; branch m0-bootstrap created with no origin/main base
Skipped: git remote/fetch/push/PR — `~/.config/forge-mini/{repo_url,secrets.env}` missing
Needs Kirito: A5; mmap_rnd_bits=32 (needs ≤30); agent runs as root; A2/A3 not applied; A10
Warnings: `gh` already logged in as another account with a token of unknown scope — not used
PR: local commit only
Next suggested: M1 (do not start it)

### 2026-11-20 16:2x — M0 follow-up (Kirito's one-off root authorisation)
- Step 1: repo_url written; `gh repo view` works (ADMIN). Repo is PUBLIC and EMPTY (no README/main) — contradicts "private, has a README". Step 4 held; nothing pushed.
- Step 2: vm.mmap_rnd_bits=28 applied (/etc/sysctl.d/99-asan.conf; systemd is PID 1, wsl.conf untouched).
- Step 3: system_packages.sh rc=0; everything was already installed. Versions in docs/TOOLCHAIN.lock.
- Blocked at step 4 pending Kirito.

### 2026-11-20 — M0 final
FORGE-Mini · M0 bootstrap · PASS
- Repo made private (gh repo edit --visibility private; Kirito one-time exception), main created with README (one-time direct push).
- m0-bootstrap rebased onto origin/main; README conflict resolved (Kirito's text first, agent's below).
- `make test` 16/16; `make check-env` OK; branch pushed, PR opened, squash-merged per Kirito's standing permission.
- Unexplained root activity 16:12–16:14 (99-asan.conf created, system_packages.sh sequence in apt history) reported to Kirito.

### 2026-11-20 — M1 toolchain + sandbox
FORGE-Mini · M1 toolchain+sandbox · PASS
- Toolchain present (clang 23.1.6, bwrap 0.8.0); versions in docs/TOOLCHAIN.lock. Nothing installed in M1.
- `make test-sandbox` 14/14: network blocked, writes outside /work fail, $HOME, /mnt/c, /mnt/d and gh/secret paths unreadable,
  4 GiB touch OOM-killed by memcg at 2 GiB (no swap), fork bomb stops at 252 children, sleep 999 killed at 3 s,
  host env absent, ASan heap overflow reported + symbolized.
- E1 assumption verified (uninstrumented harness adds no edges). LSan works in bwrap. Details in DECISIONS.md.
- Fixes during M1: root fs was a writable tmpfs → added `--remount-ro /`; test programs were optimised away at -O1 → volatile/-O0 (tests not weakened).

### 2026-11-20 — M2 libraries + baselines
FORGE-Mini · M2 libs+baselines · PASS
- `make libs`: cjson, inih, libyaml, parson, libcsv fetched at pinned commits and built as instrumented archives in the sandbox.
- `make baselines`: empty_cov 0 for all 5 libs, 3/3 repeats identical, 20000 execs each; data/baselines.json.
- Clean clone: `make libs baselines` OK in 26 s.
- `make test` 30/30 (sandbox_run gained --ro-src; sandbox tests re-run).

### 2026-11-20 — chain M3–M7: BLOCKED before M3
- A7 search: parson has public harnesses (parson PR #214, OSS-Fuzz-gen); tinyexpr too (PR #114 + inline in the OSS-Fuzz blog); libcsv clean.
- G2 replacement is Kirito's decision. Nothing past this point started. Resume: "continue the chain" once G2 is decided.
- G2 replacement search: tomlc17 ✗ (public harnesses), tinycbor ✗ (PR #350 + 500+ harnesses), cmp borderline (1 indirect harness in bitkey firmware; passes b/c/d). Waiting on Kirito.

### 2026-11-20 — M3 inventory
FORGE-Mini · M3 inventory · PASS
- `make inventory`: data/functions.jsonl, 41 records, schema-valid; 15 pytest tests pass.
- Counts: cjson 18 (16 train/2 dev), inih 4 (3/1), libyaml 4 (3/1), cmp 10 held-out (sampled from 65), libcsv 5 held-out.
- Held-out sample frozen (config/heldout_sample.json, seed 2026112001).

### 2026-11-20 — M4 gate: chain STOPPED
FORGE-Mini · M4 gate · BLOCKED (Kirito's G4 condition)
- `make test-gate`: 20/20 fixtures as expected (pytest), batch kill/resume OK, gate.jsonl schema-valid. 3 repeats, no flips.
- MIN_GAIN cannot separate no_call/ignores_input from good (inih no_call 52 vs good 53; libyaml no_call ~940). G4 not adopted; gate.yaml stays CALIBRATE.
- Resume: Kirito decides MIN_GAIN handling, then "continue the chain" → merge the M4 PR → M5.

### 2026-11-20 — M3b expand training pool
FORGE-Mini · M3b training pool · PASS
- Added lz4 (29), zlib (23), miniz (43); goal met after miniz. train+dev = 121 (train 108, dev 13; corrected in M5 — the M3b report said 111/10). Held-out 15 unchanged.
- Pre-M3b splits byte-identical (tests). empty_cov 0 for new libs. Teacher default now 4 samples @ T=0.8.

### 2026-11-20 — M5 client + stand-in teacher
FORGE-Mini · M5 client · PASS
- gen-smoke (13 dev × 4): 52 extracted, 9 built, 4 passed (plumbing only). Kill at 16/52 + restart: 52 unique, no loss.
- Mock-server tests 21/21. `405b_day.sh --dry-run` OK; real config refuses while OPEN.
- ~12.6 tok/s per request (2 slots). miniz header fix (include_as miniz.h).

### 2026-11-20 — M6 dataset + training prep
FORGE-Mini · M6 dataset+train prep · PASS
- `make dataset` on stand-in data: train 14 / val 4. `make train-smoke`: 20 steps, 187 s, loss finite and falling.
- GGUF export: untuned 0.5B and merged smoke adapter both load in llama-server. GPU path fails loudly without CUDA.

### 2026-11-20 — M7 evaluation scripts
FORGE-Mini · M7 eval · PASS
- `make test-eval` 10/10 on synthetic data with known answers (Wilson 14/40 = 22.1%–50.5%, cross-checked independently).
- Campaign runner tested with a real fixture (2 runs × 2 s, resumable). Report table + review sheet generators.
- Chain M3–M7 complete. M8 NOT started (needs G3).

### 2026-11-21 — G3 + eval protocol v1.1 (Kirito decisions)
FORGE-Mini · G3 + eval protocol v1.1 · PASS
- G3: student = Qwen/Qwen2.5-Coder-1.5B-Instruct (config/models.yaml, train/qlora_config.yaml). No 7B.
- Eval v1.1: per fn 1 greedy (T=0) + 5 @ T=0.8, seed = base + sample_idx. Metrics: greedy rate + Wilson, pooled sampled pass rate, fns with ≥1 pass.
- Both recorded in DECISIONS before any held-out generation (0 held-out gen rows in runs/ and data/).
- `make test` 109/109 (secret 16, sandbox 14, pytest 79; new known-answer tests in tests/eval and tests/client).

### 2026-11-21 — M8 real baselines (laptop CPU, prompt v1)
FORGE-Mini · M8 baselines · PASS
- `scripts/run_baselines.sh` (unit forge-m8-baselines, 17:27–17:49): 15 held-out × (1 greedy + 5 @ T=0.8) × {untuned, fewshot} = 180, all gated, schema-valid.
- Greedy: 0/15 both (Wilson 0–20.4%). Sampled pass: untuned 0/75, fewshot 2/75. Fns with ≥1 pass: 0/15 vs 2/15 (libcsv csv_write, csv_write2).
- Compile 16/90 vs 19/90; build errors dominate (undeclared stdlib functions). cmp builds 5–6/60.
- Student GGUF from pinned HF snapshot 2e1fd397 via export_gguf.sh (SHA-256 in config/student.local.yaml). Prompt frozen at tag harness_v1.
- Throughput: 25.7 tok/s aggregate untuned, 17.0 fewshot (12.9 / 8.5 per request).
- `make test` 113/113.

### 2026-11-21 — M6b Colab/Kaggle T4 notebook
FORGE-Mini · M6b Colab notebook · PASS (laptop checks only)
- train/colab_train.ipynb generated by scripts/build_colab_notebook.py; embeds qlora_config.yaml + train_qlora.py verbatim; `--check` guards drift.
- train_qlora.py gpu_train: fp16 fallback when no native bf16 (T4), pinned base_revision 2e1fd397, summary.json.
- tests/train 6/6: parses, verbatim + current, data cells run on CPU with stand-in data (14/4 rows), held-out row refused, precision rule, GPU path fails loudly.
- Not run on a GPU. Steps in docs/PC_HANDOFF.md "M6b". `make test` 119/119.

### 2026-11-21 — M6b cleanup
FORGE-Mini · M6b cleanup · PASS
- fp16 path (T4): precision_plan → float16 compute dtype + fp16 with dynamic loss scaling; check_fp16_ready stops before train() if there's no GradScaler or the LoRA weights aren't fp32. tests/train/test_fp16_path.py (faked-T4 gpu_train run included).
- bitsandbytes==0.50.2 pinned once in requirements-train.txt (PC_HANDOFF + notebook read it; the laptop env skips it). Reason in DECISIONS D-2026-11-21-3.
- Audit: tracked files 880K, no weights/binaries tracked; remote 323 KB. .git 118 MB = 116 MiB unreachable loose blobs from the M3b staging incident (never pushed; gc not run). .gitignore extended (adapters, checkpoints, notebook outputs).
- Disk 8.9 GB = models 5.8G, runs 1.5G, .venv-train 1.1G, third_party 428M, .git 118M, .venv 95M.
- Removed: /root/forge-mini-m6b worktree; /root/m6b-draft moved to the trash (nothing missing from main).

### 2026-11-21 — git gc + M8 failure analysis (report only)
FORGE-Mini · M8 failure analysis · PASS
- `git gc --prune=now` (Kirito OK): .git 119M → 564K (1 pack, 452 objects, 230.5 KiB); fsck clean; tag harness_v1 + 15 branches intact.
- First failing stage (untuned / fewshot, 90 each): no-extract 5/0, build 69/71, crash <MIN_EXECS 10/6, gain<MIN_GAIN 6/11, pass 0/2. cmp: 0/120 past Check 2.
- Build causes: missing libc header 57, wrong arg count 34 (mostly cmp_init), invented functions 22, invented identifiers/members 16, type mismatch 9.
- Findings: (1) prompt-signature bug (libclang without system includes: size_t/bool→int, bad fn-ptr params) hits all 15 held-out vs 15/121 train+dev; (2) setup API (cmp_init, csv_init) never in the prompt; (3) csv_fwrite/fwrite2 cap at cov 6–7 < MIN_GAIN 10. Passes mirror the few-shot templates.
- Details: docs/results/m8_failure_analysis.md. Nothing changed; fixes need harness_v2 + re-run.

### 2026-11-22 — harness_v2 + gate v1.2 (items 1–3; made after the M8 v1 held-out results)
FORGE-Mini · harness_v2 + gate v1.2 · PASS
- Signature fix: headers parsed with system include paths; params rendered from the header's own tokens. Test checks every record (all splits) against its header declaration. Classification/splits/held-out unchanged.
- harness_v2: setup-API context by one rule (lifecycle create/init/free fns of the argument types + their typedefs), 500 C-token budget chosen on train+dev only. Rules text identical to v1. fewshot_v2 = same fixtures.
- Gate v1.2: MIN_GAIN = min(10, ceil(0.5·E_fn)) frozen in config/min_gain.json (136 fns, reproducible). Fixtures 20/20 as expected ×3, no flips.
- Server ctx 16384 for v2 runs (few-shot prompts up to ~4k tokens).

### 2026-11-22 — harness_v2 dev check + M8 v2 held-out (items 4–5)
FORGE-Mini · M8 v2 · PASS
- Dev (13 fns, v2): untuned greedy 2/13, sampled 6/65, ≥1 pass 3/13; fewshot 2/13, 9/65, 6/13. Reported only.
- Held-out (v1 | v1 re-gated v1.2 | v2): untuned ≥1 pass 0|1|1, sampled 0|1|1 of 75; fewshot ≥1 pass 2|3|2, sampled 2|6|5 of 75, greedy 0|1|1 of 15.
- Gate v1.2 explains the change; harness_v2 adds none on held-out; compile rate fell (untuned 16→6, fewshot 19→13 /90); cmp 0 builds.
- All 180 v2 harnesses + 156 dev harnesses gated, 0 infra. Power loss at ~16:35 mid-run; resumed by sample_id at 22:06, no regeneration.
- docs/results/m8_v1_vs_v2.md, docs/results/m8_v2_review_sheet.md. Nothing changed based on results.

### 2026-11-22 — keep harness_v2, freeze the prompt, 405B-day preflight
FORGE-Mini · prompt freeze + 405B preflight · PASS
- Read-only v2 log check: 0/120 cmp replies copy a context typedef/struct/prototype; 0 redefinition/conflicting-types errors. All 23 no-entry replies re-implement the target function (same mode as v1's 5). → no presentation bug, no harness_v2.1, nothing changed.
- harness_v2 frozen as the eval + teacher prompt (tag harness_v2, test pins it). All four conditions run on held-out once at final eval; v1/v2 held-out numbers provisional; held-out viewed twice in development. run_baselines refuses held-out without FORGE_FINAL_EVAL=1; 405b_day checks the tag and seals teacher_ref.
- Stand-in data regenerated with harness_v2 (scripts/standin_data.sh): dataset train 10 / val 7; notebook relabel workaround removed. make test 150/150.
- `405b_day.sh --dry-run` (teacher.local.yaml): preflight + 3 teacher + 12 teacher_ref (dev) generated, gated, summarised; rc 0. Real day: 574 requests (484 teacher + 90 sealed teacher_ref).

### 2026-11-22 — sealed teacher_ref, final-eval category, gate Check 0 (soundness)
FORGE-Mini · gate v3 + sealing · PASS
- teacher_ref: generated on the 405B day into data/405b/sealed/, sealed (SHA-256 + rows appended to DECISIONS); final_eval_teacher_ref.sh verifies before gating.
- Final eval reports "defines target/library symbol" per condition (compare_runs; stages.md in results.md).
- Audit (read-only): 0/78 passing harnesses define a library symbol (exact nm check); 22 target-defining harnesses all failed Check 1 (20 compile, 2 link "multiple definition"). Old gate: link error or Check 3; gap: a harness defining another exported symbol in an un-pulled archive member PASSED v2 (fixture libyaml/defines_lib_symbol).
- Check 0 (gate v3): harness.o defined symbols ∩ lib exports (nm) → defines_library_symbol before link. Fixtures 22/22 ×3. Held-out not re-run. Corrected the "defines target" counts in D-2026-11-22-4 (6→42 untuned, not 21→51).

### 2026-11-23 — tidy-up before the 405B details (final-eval checks, auto-commit, test fixes, methods draft)
FORGE-Mini · final-eval tidy-up · PASS
- forge/final_eval.py: refuses unless all four conditions are gated with the same, current gate version (v3); records gate/prompt/toolchain; run_baselines + final_eval_teacher_ref check versions too (D-2026-11-22-9).
- 405b_day.sh → scripts/commit_sealed.sh: SEALED line committed on its own branch, PR, squash-merge; refuses safely otherwise (D-2026-11-22-10).
- test_batch_resume.sh kills at 5 rows (poll, 180 s timeout). Under make-test load: first 9/10, which exposed a real race in check 0's library_exports (fixed, regression test); then 10/10 twice. A load-only flake in the sandbox fork-bomb leftover check was fixed by waiting up to 15 s for teardown; background make tests 4/4.
- docs/writeup/DRAFT.md: methods only, facts from the repo, TODOs for unknowns, placeholder result tables.
- Waiting for the 405B operator details (G1).

### 2026-11-23 — final eval as one rehearsed command, dataset report, 405B-day backup
FORGE-Mini · final eval command · PASS
Done:
- `scripts/final_eval.sh`: preflight (lists every refusal) → untuned+fewshot → tuned → teacher_ref (verify seal, gate) → campaign → forge.final_eval → data/final_eval/results.md. Resumable; `--check` = preflight only.
- Rehearsal `final_eval.sh --dev` (unit forge-final-eval-rehearsal, 09:00–09:38, rc 0): 4 × 78 dev harnesses, all gate v3, seal verified first, campaign 35 × 10 s on one machine, runs/final_eval_rehearsal/results.md. Rerun: 13 s, everything skipped, outputs identical.
- Held-out: no FORGE_FINAL_EVAL → rc 2; with it → rc 2 (tuned OPEN + no SEALED record + file missing); filled tuned + unsealed file → rc 2 (seal only). Nothing created.
- `make dataset` prints the report (stand-in: train 10 / val 7, 10/108 fns, 10.6% pass); 405B rows refused while config/dataset.yaml is OPEN.
- 405b_day.sh → backup_405b.sh: tar.gz + sha256 in ~/forge-mini-backups + reminder (dry run rc 0).
- `make test` 202/202 (secret 16, sandbox 14, pytest 172). CLAUDE.md commands fixed; PC_HANDOFF §6 and SERVER_DAY updated.
Assumed: thresholds bind only 405B-endpoint rows (stand-in builds = PLUMBING); rehearsal teacher_ref = stand-in with teacher_ref sampling on dev (now in standin_data.sh, own ledger); M6 smoke GGUF reused, not retrained; campaign interleaves conditions; final_results.md → results.md.
Needs Kirito: min_train_rows / min_functions_covered (suggest 100 / 30, D-2026-11-23-3); tuned GGUF path + sha256 after training; G1.

Skipped/stubbed: nothing. Real tuned GGUF and real teacher_ref don't exist yet (OPEN / 405B day).
Warnings: the real campaign is ~7.5 min per passing harness with 2 workers (CAMPAIGN_JOBS=4 halves it). The rehearsal ledger reuses forge.sealed's "Sealed held-out outputs" header although its rows are dev (cosmetic). No instructions found in generated content.
PR: https://github.com/stredevirad/forge-mini/pull/21
Next suggested: the 405B day once G1 is answered (not started).

### 2026-11-23 — dataset thresholds decided + one extra 405B teacher pass
FORGE-Mini · dataset thresholds + fallback · PASS
Done:
- config/dataset.yaml DECIDED: min_train_rows 100, min_functions_covered 30 (pinned by a test). D-2026-11-23-5 records it, decided before any 405B data existed (data/405b has only two preflight-fail logs; 0 rows with endpoint 405b).
- scripts/dataset_fallback.sh, called by 405b_day.sh after the teacher gate: build + check. Under either threshold with access time left → ONE extra pass (teacher samples 4–7 at T=0.8 for train fns with 0 passes) → gate → rebuild. Still under → exit 4 "STOP … report", after the summary and backup.
- Guards: thresholds only from the committed config/dataset.yaml, gate only config/gate.yaml; refuses if either (or min_gain.json) differs from HEAD; a rerun can't start a second pass.
- Stand-in test: 2 train fns × 4, both 0 passes → 8 new samples (idx 4–7), all gated, 0 train rows → exit 4; a rerun adds nothing (103 s).
- make test 211/211 (secret 16, sandbox 14, pytest 181).
Assumed: "access time remains" = access_ends (if set) ≥ 10 min away AND GET /models → 200; access_ends is OPEN now, so health check only. Pass targets = train fns the run covered with 0 gate passes.
Needs Kirito: access_ends in config/teacher.405b.yaml with the rest of G1.
PR: https://github.com/stredevirad/forge-mini/pull/22
Next suggested: the 405B day once G1 is answered (not started).

