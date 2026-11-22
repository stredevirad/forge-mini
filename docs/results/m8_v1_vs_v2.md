# M8 v1 vs v2 on the held-out set (+ harness_v2 dev check)

**Laptop CPU. Student = Qwen2.5-Coder-1.5B-Instruct Q4_K_M (same GGUF as v1). Eval protocol v1.1: 15 held-out
functions × (1 greedy + 5 @ T=0.8) per condition.**

- **v1** = prompt harness_v1 + gate v1 (2026-11-21; data/m8, tag `harness_v1`). Unchanged.
- **v1 harnesses, gate v1.2** = the same v1 harnesses re-gated with the per-function MIN_GAIN. No new generation;
  v1 files untouched (data/m8_regate_v12).
- **v2** = prompt harness_v2 (signature fix + setup-API context) + gate v1.2 (data/m8_harness_v2, tag `harness_v2`).
- All three changes were made **after** seeing the v1 held-out results. Each is one rule for every library; see
  DECISIONS D-2026-11-22-1..3. Nothing was changed after the dev check or after these results.

## Held-out (15 functions: cmp 10, libcsv 5)

| condition | metric | v1 (prompt v1, gate v1) | v1 harnesses, gate v1.2 | v2 (prompt v2, gate v1.2) |
|---|---|---|---|---|
| untuned | greedy working (Wilson 95%) | 0 / 15 (0.0%–20.4%) | 1 / 15 (1.2%–29.8%) | 0 / 15 (0.0%–20.4%) |
| untuned | sampled pass rate (T=0.8) | 0 / 75 (0.0%) | 1 / 75 (1.3%) | 1 / 75 (1.3%) |
| untuned | fns with ≥ 1 pass | 0 / 15 | 1 / 15 | 1 / 15 |
| untuned | compile rate (all) | 16 / 90 (18%) | 16 / 90 (18%) | 6 / 90 (7%) |
| untuned | harnesses gated | 90 / 90 | 90 / 90 | 90 / 90 |
| fewshot | greedy working (Wilson 95%) | 0 / 15 (0.0%–20.4%) | 1 / 15 (1.2%–29.8%) | 1 / 15 (1.2%–29.8%) |
| fewshot | sampled pass rate (T=0.8) | 2 / 75 (2.7%) | 6 / 75 (8.0%) | 5 / 75 (6.7%) |
| fewshot | fns with ≥ 1 pass | 2 / 15 | 3 / 15 | 2 / 15 |
| fewshot | compile rate (all) | 19 / 90 (21%) | 19 / 90 (21%) | 13 / 90 (14%) |
| fewshot | harnesses gated | 90 / 90 | 90 / 90 | 90 / 90 |

First failing gate stage (harnesses):

| condition | stage | v1 (prompt v1, gate v1) | v1 harnesses, gate v1.2 | v2 (prompt v2, gate v1.2) |
|---|---|---|---|---|
| untuned | no harness | 5 | 5 | 23 |
| untuned | build fail | 69 | 69 | 61 |
| untuned | crash < MIN_EXECS | 10 | 10 | 3 |
| untuned | gain < MIN_GAIN | 6 | 3 | 2 |
| untuned | input-insensitive | 0 | 1 | 0 |
| untuned | pass | 0 | 2 | 1 |
| fewshot | build fail | 71 | 71 | 77 |
| fewshot | crash < MIN_EXECS | 6 | 6 | 1 |
| fewshot | gain < MIN_GAIN | 11 | 6 | 6 |
| fewshot | pass | 2 | 7 | 6 |

Functions with ≥ 1 passing harness:

- untuned · v1 (prompt v1, gate v1): none
- untuned · v1 harnesses, gate v1.2: libcsv:csv_fwrite
- untuned · v2 (prompt v2, gate v1.2): libcsv:csv_fwrite
- fewshot · v1 (prompt v1, gate v1): libcsv:csv_write, libcsv:csv_write2
- fewshot · v1 harnesses, gate v1.2: libcsv:csv_fwrite, libcsv:csv_write, libcsv:csv_write2
- fewshot · v2 (prompt v2, gate v1.2): libcsv:csv_fwrite, libcsv:csv_write2

### What the numbers say (small pilot: no significance testing)
- **Gate v1.2 alone** (column 2): untuned 0 → 1 function, fewshot 2 → 3 functions, fewshot sampled 2/75 → 6/75.
  It credits small libcsv output functions (`csv_fwrite`, MIN_GAIN 1) whose harnesses already covered the target and
  were input-sensitive.
- **harness_v2 on top** (column 3 vs 2): no further gain on held-out. untuned 1 → 1 function; fewshot 3 → 2
  functions, sampled 6/75 → 5/75; fewshot greedy 1/15 in both (`csv_fwrite`). Compile rate **fell**: untuned
  16 → 6 of 90, fewshot 19 → 13 of 90.
- **cmp is still 0/120 in v2 and now builds 0/120** (v1: 11/120 built). The setup context removed the v1 errors it
  targeted. Counting each failed build's first compile error: wrong argument count (in v1 mostly `cmp_init`) fell
  from 33 to 3, and calls to invented functions from 18 to 4. New failures replaced them:
  - 23 untuned cmp replies contain a code block with function bodies but no `LLVMFuzzerTestOneInput`, so no harness
    could be extracted (v1: 4);
  - more undeclared identifiers and type mismatches;
  - missing standard headers remain the top libcsv build error.
- **libcsv:** v2 fewshot builds 13/30 (same as v1), untuned 6/30 (v1 11/30).
- The v2 fewshot held-out generation was interrupted by a power loss at ~16:35 (35/90 written). It was resumed at
  22:06 by sample_id; the 35 kept rows were valid and not regenerated. Same tag, model and settings.

## Dev check (13 dev functions of training libraries; harness_v2 + gate v1.2) — reported only, nothing changed

| condition | metric | v2 (prompt v2, gate v1.2) |
|---|---|---|
| untuned | greedy working (Wilson 95%) | 2 / 13 (4.3%–42.2%) |
| untuned | sampled pass rate (T=0.8) | 6 / 65 (9.2%) |
| untuned | fns with ≥ 1 pass | 3 / 13 |
| untuned | compile rate (all) | 23 / 78 (29%) |
| untuned | harnesses gated | 78 / 78 |
| fewshot | greedy working (Wilson 95%) | 2 / 13 (4.3%–42.2%) |
| fewshot | sampled pass rate (T=0.8) | 9 / 65 (13.8%) |
| fewshot | fns with ≥ 1 pass | 6 / 13 |
| fewshot | compile rate (all) | 40 / 78 (51%) |
| fewshot | harnesses gated | 78 / 78 |

First failing gate stage (harnesses):

| condition | stage | v2 (prompt v2, gate v1.2) |
|---|---|---|
| untuned | build fail | 55 |
| untuned | crash < MIN_EXECS | 8 |
| untuned | gain < MIN_GAIN | 6 |
| untuned | input-insensitive | 1 |
| untuned | pass | 8 |
| fewshot | no harness | 1 |
| fewshot | build fail | 37 |
| fewshot | crash < MIN_EXECS | 7 |
| fewshot | gain < MIN_GAIN | 11 |
| fewshot | target not reached | 8 |
| fewshot | input-insensitive | 3 |
| fewshot | pass | 11 |

Functions with ≥ 1 passing harness:

- untuned · v2 (prompt v2, gate v1.2): lz4:LZ4F_createCDict, miniz:mz_zip_extract_archive_file_to_heap, zlib:crc32_z
- fewshot · v2 (prompt v2, gate v1.2): cjson:cJSON_DeleteItemFromObjectCaseSensitive, cjson:cJSON_DetachItemFromObject, inih:ini_parse, lz4:LZ4F_createCDict, miniz:mz_zip_extract_archive_file_to_heap, zlib:crc32_z

There is no v1 dev run on the student to compare with. The M5 gen-smoke used the stand-in teacher and teacher
sampling, so it is not comparable. Dev is easier than held-out here: the training libraries are well known and
fewshot examples come from three of them.

## Throughput (laptop, 2 slots, ctx 16384)
| run | tokens out | per-request tok/s | wall |
|---|---|---|---|
| dev untuned | 17,407 | 11.4 | 769 s |
| dev fewshot | 13,446 | 5.8 | 1,155 s |
| held-out untuned | 19,270 | 10.9 | 889 s |
| held-out fewshot | 13,318 | 6.8 | ~6 min + 609 s (interrupted, resumed) |

## Provenance (SHA-256 of the gitignored outputs)
- `data/m8_harness_v2/gen_untuned.jsonl` eda6b0b63c505ada3ef5e84cf0925c1e6c634f98703ddb31583b16aa75d57cbf
- `data/m8_harness_v2/gen_fewshot.jsonl` 0ca91b68ee35914744ca50b34e26689209ea802ac3a5ba7e6eb0e9c95271e184
- `data/m8_harness_v2/gate_untuned.jsonl` 906bd8b98d341d0ab682b57459b45b35a63cf8f3eaf00e55e4ca64e806dcb7be
- `data/m8_harness_v2/gate_fewshot.jsonl` 561e6961cc7712f899dda2c25f136f43119967903b1392c4aa653f67ef8e6039
- `data/m8_regate_v12/gate_untuned.jsonl` c4c6157d6f8cc3d13b89a06bc1ef3febf3c0608893ca7e17a64e1e0b9e033412
- `data/m8_regate_v12/gate_fewshot.jsonl` cdd5f984877aab209f28bafdc680bc498155c0dfa6753e4addbfa033ba524032
- `data/dev_harness_v2/gen_untuned.jsonl` 44afa794a617104da3f02099a9da7cf50768dce5d776b012b2e2d5e94efa990d
- `data/dev_harness_v2/gen_fewshot.jsonl` 8b6a9d738e4669ef3a13826f47011dd03ce7aad0d2c0c5456ec2935f0d54cd56
- `data/dev_harness_v2/gate_untuned.jsonl` 552e4f37aca6255a1be650c0501fa25b4dcb2f66b03cd0bd73d1d7570d56efd4
- `data/dev_harness_v2/gate_fewshot.jsonl` 9d294baa5fae4b4a8de070db844be02ee4da4a244266bd2fd473b0a57e4030cf
- v2 held-out review sheet: docs/results/m8_v2_review_sheet.md. Tables: `scripts/compare_runs.py`.

Small pilot study: no significance testing, no bugs-found claims.
