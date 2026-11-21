# M8 — real baselines on the laptop (untuned + fewshot)

Run 2026-11-21 17:27–17:49 IST, unit `forge-m8-baselines`, `scripts/run_baselines.sh` (resumable). Outputs in
`data/m8/` (gitignored): `gen_*.jsonl`, `gate_*.jsonl`, `metrics.json`, `results.md`, `review.md`, `summary.md`.
**Laptop CPU, prompt v1** (git tag `harness_v1` = f00ba9f: `prompts/harness_v1.md` + `prompts/fewshot_v1`).
Any later prompt change needs a new `prompt_version` and a re-run.

- Student (G3): Qwen/Qwen2.5-Coder-1.5B-Instruct @ 2e1fd397, converted with `train/export_gguf.sh` (f16 → Q4_K_M,
  llama.cpp 4783b114), GGUF SHA-256 6caaa27e…7b87 (`config/student.local.yaml`). Served with
  `llama-server --jinja -c 8192 -np 2 -t 8`.
- Eval protocol v1.1: 15 frozen held-out functions (cmp 10, libcsv 5) × (1 greedy + 5 @ T=0.8) × 2 conditions = 180
  harnesses. **All 180 gated** (0 ungated, 0 infra errors, schema-valid), 4 gate workers with the server stopped.
- Few-shot: 3 examples from training-library `good.c` fixtures only (cjson `cJSON_Parse`, inih `ini_parse_string`,
  libyaml `yaml_parser_parse`).

### Results (laptop CPU, prompt v1 (harness_v1 + fewshot_v1), Qwen2.5-Coder-1.5B-Instruct Q4_K_M via llama.cpp)

| condition | greedy working | greedy rate | 95% CI (Wilson) | sampled pass rate (T=0.8) | fns with ≥ 1 pass | compile rate (all) | mean edge gain (built) |
|---|---|---|---|---|---|---|---|
| fewshot | 0 / 15 | 0.0% | 0.0%–20.4% | 2 / 75 (2.7%) | 2 / 15 | 19 / 90 (21%) | 4.5 |
| untuned | 0 / 15 | 0.0% | 0.0%–20.4% | 0 / 75 (0.0%) | 0 / 15 | 16 / 90 (18%) | 1.6 |

Eval protocol v1.1 (SPEC E4/E6, see DECISIONS): per function, 1 greedy sample (T=0) + 5 samples at T=0.8, seed = base + sample_idx. **Greedy working** = functions whose greedy harness passes the gate / functions. **Sampled pass rate** = passing T=0.8 harnesses / T=0.8 harnesses (no CI: samples are clustered within functions). **Fns with ≥ 1 pass** = functions with at least one passing harness among all samples. **Compile rate** and **edge gain** are over all harnesses (greedy + sampled).

Small pilot study. The primary metric is the greedy working-harness rate with a Wilson 95% interval; no significance testing, and no bugs-found claims unless reproduced and confirmed by Kirito.

## Per library

## untuned (per library)
| lib | generated | extracted | gated | built | passed |
|---|---|---|---|---|---|
| cmp | 60 | 56 | 60 | 5 | 0 |
| libcsv | 30 | 29 | 30 | 11 | 0 |
| TOTAL | 90 | 85 | 90 | 16 | 0 |

tokens_out=15349, summed request time=1192s, per-request tokens/s=12.9

## fewshot (per library)
| lib | generated | extracted | gated | built | passed |
|---|---|---|---|---|---|
| cmp | 60 | 60 | 60 | 6 | 0 |
| libcsv | 30 | 30 | 30 | 13 | 2 |
| TOTAL | 90 | 90 | 90 | 19 | 2 |

tokens_out=11320, summed request time=1326s, per-request tokens/s=8.5

## Why harnesses failed (gate fail_reason, all 90 per condition)
| fail reason | untuned | fewshot |
|---|---|---|
| build_error | 69 | 71 |
| early_crash | 10 | 6 |
| low_gain (incl. with target_not_covered / input_insensitive) | 6 | 11 |
| no_harness_extracted | 5 | 0 |
| **pass** | **0** | **2** |

Most common first compile error in both conditions: a call to an undeclared standard-library function
(27 / 69 untuned, 27+3 / 71 fewshot). clang 23 rejects implicit declarations in C99+, so a missing `<stdlib.h>`,
`<string.h>` or `<stdio.h>` is a build failure. Next: wrong argument counts (e.g. one argument passed to a
5-parameter function) and undeclared or invented identifiers. cmp built only 5/60 (untuned) and 6/60 (fewshot): the model rarely sets up a
`cmp_ctx_t` with `cmp_init` and a reader callback. **Observation only; nothing was changed after seeing these results.**

The 2 passes are both sampled (T=0.8) few-shot harnesses for libcsv output functions: `csv_write` (sample_idx 5,
final cov 13 vs first-input cov 10) and `csv_write2` (sample_idx 1, cov 14 vs 9). Both clear the gate (MIN_GAIN 10
"did it run" floor, target covered, input-sensitive) by small margins.

## Throughput (measured)
| condition | requests | wall | tokens out | aggregate tok/s | per-request tok/s | mean tokens out |
|---|---|---|---|---|---|---|
| untuned | 90 | 597 s | 15,349 | 25.7 | 12.9 | 171 |
| fewshot | 90 | 666 s | 11,320 | 17.0 | 8.5 | 126 |

2 parallel slots. Few-shot prompts are about 1.9k tokens (untuned about 350). llama-server's prefix cache reuses the
shared few-shot prefix, so only about 340 new prompt tokens are evaluated per function (~84 tok/s prefill). MASTER
expected ~30 tok/s for the 1.5B. Measured: 25.7 aggregate, 12.9 per request. Gating: 10 s (untuned), 22 s (fewshot),
because most harnesses fail at build.

## Provenance (SHA-256 of the gitignored outputs in data/m8/)
- `gen_untuned.jsonl` 026b37460a84fb2c853dd15f718313e4f97c23a7b791219b8bbca7e7ee04337f
- `gate_untuned.jsonl` abf62a5a56a86f88f0b0b604d5eee350b36a204cae7c7bd65f662d24088bf187
- `gen_fewshot.jsonl` aba6e5cefeb879141bf4fb8b51cf9f51756e9ac4ede8fdce4ccb2c5858652683
- `gate_fewshot.jsonl` 749b33c4926e25b9900a683ca83f3a31dbb82bfb026ba450d5bf0e83f2dfd667

Small pilot study: no significance testing, no bugs-found claims.
