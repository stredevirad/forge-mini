<!-- Copied verbatim from MASTER.md Part C in M0. Do not edit here; MASTER.md is the source. -->

## PART C — Glossary (use these meanings exactly; M0 copies this into `docs/GLOSSARY.md`)

| Term | Meaning |
|---|---|
| Teacher | The large model that writes training harnesses. Later: the college-hosted 405B. Now: a local **stand-in teacher** (small model via llama.cpp) used only to test plumbing. Stand-in yield numbers mean nothing. |
| Student | The small open code model to be fine-tuned later on the GPU PC. |
| Harness | One C file defining `int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size)` that feeds fuzz bytes to one target library function and returns 0. Pure C: no `FuzzedDataProvider` (C++ only). |
| Target function | The public library function a harness is meant to exercise. |
| Empty harness | A harness that links the instrumented library but calls nothing: `int LLVMFuzzerTestOneInput(const uint8_t *d, size_t n){(void)d;(void)n;return 0;}`. Its coverage is the per-library baseline. |
| Gate | The sandboxed three-check filter in Part E (build, run, coverage). A harness "passes" only if all three checks pass. |
| Coverage / `cov` | libFuzzer's edge count (`cov:` in its output) over instrumented code. Only library code is instrumented; the harness is compiled without coverage instrumentation. |
| Edge gain | Harness final `cov` minus the library's empty-harness `cov`. |
| Training libraries | Libraries whose functions may be used for prompts, examples and training. |
| Held-out libraries | Libraries used only for final evaluation. See the rules in Part D. |
| Dev split | About 10% of training-library functions, kept out of training, used to iterate on prompts. |
| Condition | One eval setting: `untuned`, `fewshot`, `tuned`, `teacher_ref`. |
| Working-harness rate | Passing harnesses ÷ functions attempted, per condition, reported with a Wilson 95% interval. |
| 405B day | The session when the real teacher is available; it runs `scripts/405b_day.sh`. |

