# M8 failure analysis (from the existing gate files; no new generation, nothing fixed)

Source: `data/m8/gen_*.jsonl`, `data/m8/gate_*.jsonl`, the gate job logs in `runs/gate/` (libFuzzer/sanitizer output)
and the held-out inventory records (the M8 task input). **No library source was opened.** Edge counts below come from
libFuzzer's `COVERED_FUNC` output. Prompt, few-shot set, gate and thresholds are unchanged. Any fix to the prompt
needs `prompt_version` harness_v2 and a re-run of both conditions (Rule 5).

## 1. Where harnesses fail (first failing gate stage; 90 per condition)
| stage | untuned | fewshot |
|---|---|---|
| no harness extracted | 5 | 0 |
| Check 1: build fail | 69 | 71 |
| Check 2: run crash before MIN_EXECS (= "MIN_EXECS not met") | 10 | 6 |
| Check 2: timeout / OOM / no exec | 0 | 0 |
| Check 3a: gain < MIN_GAIN (10) | 6 | 11 |
| Check 3b: target not reached (as first failure) | 0 | 0 |
| Check 3c: input-insensitive (as first failure) | 0 | 0 |
| **pass** | **0** | **2** |

Every run failure was a crash at exec 1–3, so "run fail/crash" and "MIN_EXECS not met" are the same harnesses.
Among the harnesses that got past Check 2 (untuned 6, fewshot 13), each Check 3 test counted separately:
3a failed 6 / 11, 3b (target not covered) failed 2 / 2, 3c (input-insensitive) failed 3 / 2. Target-in-source never
failed.

By library: **cmp: 0 of 120 harnesses got past Check 2** (untuned 4 no-extract + 51 build + 5 crash; fewshot
54 build + 6 crash). libcsv: untuned 1 / 18 / 5 crash / 6 low-gain; fewshot 17 build / 11 low-gain / 2 pass.

## 2. Build failures (140): top causes, first error per harness
| # | cause | untuned | fewshot | example |
|---|---|---|---|---|
| 1 | missing standard header (implicit memcpy/free/malloc/printf/strlen/memset) | 27 | 30 | `call to undeclared library function 'memcpy' with type 'void *(void *, const void *, unsigned long)'; ISO C99 and later do not support implicit function declarations` |
| 2 | wrong argument count, mostly `cmp_init` (5 params) called with 0–2 args, `csv_init` with 1 of 2, targets with extra args | 13 | 21 | `too few arguments to function call, expected 5, have 1` (note: `cmp_init` declared here) |
| 3 | invented library functions (`cmp_destroy` ×43, `cmp_free`, `cmp_fini`, `csv_delete`, `csv_parser_initialize`, …) | 14 | 8 | `call to undeclared function 'cmp_destroy'; ISO C99 and later do not support implicit function declarations` |
| 4 | invented identifiers / struct members (`CMP_HEADER_SIZE`, `CSV_BUFFER_SIZE`, `ctx.buffer`, `parser.data`) | 13 | 3 | `no member named 'data' in 'struct csv_parser'` |
| 5 | type mismatches (`int *` → `int8_t *`, `size_t *` → `uint32_t *`) | 1 | 8 | `incompatible pointer types passing 'int *' to parameter of type 'int8_t *'` |
| – | other syntax | 1 | 1 | `expected expression` |

- 37 harnesses (untuned 15, fewshot 22) show **only** missing-standard-header errors in their (1,500-char) stderr tail.
  They are probably one `#include` away from compiling.
- 0 "file not found" errors and 0 errors located inside `csv.h` / `cmp.h`. The headers named in the prompt exist in
  `/deps/<lib>/include` and compile on their own under the gate's flags.

## 3. Crashes before MIN_EXECS (16)
- cmp (11): ASan `SEGV on unknown address 0xfffffffffffffff8` or UBSan `member access within null pointer of type
  'cmp_ctx_t'`. The context was never set up with a reader callback.
- libcsv (5): heap-buffer-overflow (`csv_fwrite`), double-free (`csv_fwrite2`), and `store to null pointer`
  ×3 (`csv_parse`). These are harness bugs.

## 4. Prompt / plumbing bugs vs. model weakness
1. **Prompt bug (real): wrong signatures.** `forge/inventory.py` parses headers with libclang using only
   `-x c -std=c11 -I<include>`, with no system include path. `size_t` and `bool` therefore become invalid types and
   are rendered as `int`, and function-pointer parameters render as invalid C. Example: csv_parse's prompt signature
   is `int csv_parse(struct csv_parser * p, const void * s, int len, void (*)(void *, int, void *) cb1, …)`, while the
   header excerpt in the same prompt says
   `size_t csv_parse(struct csv_parser *p, const void *s, size_t len, void (*cb1)(void *, size_t, void *), …)`.
   - **Affects all 15 held-out prompts** (cmp `bool`→`int` ×10, libcsv `size_t`→`int` ×5) but only 15 of 121 train+dev
     records (miniz 11, cjson 2, inih 1, lz4 1). That asymmetry biases the eval.
   - Measured M8 impact is small: no build error traced to it. The conversions are harmless, and the one csv_parse
     callback found used `size_t` from the excerpt.
   - It should be fixed before the 405B day, because teacher prompts would carry it too.
2. **Prompt-content gap (structural): the setup API is never shown.** The prompt is built only from the target's
   record (MASTER M5).
   - All 10 cmp targets need a `cmp_ctx_t` made with `cmp_init(ctx, buf, reader, skipper, writer)` plus a reader
     callback. The model has to guess: 41 `cmp_init` arity errors, the invented `cmp_destroy`/`cmp_free`/…, and all
     11 cmp crashes come from this.
   - The same applies to `csv_parse` (`csv_init`/`csv_fini`).
   - This is a prompt-design limit, not purely a weak model: a 1.5B model can't know cmp's API. Adding companion
     declarations would be a design change (Kirito; harness_v2).
3. **Gate calibration (not prompt or model): MIN_GAIN vs tiny targets.**
   - `csv_fwrite` is a 1-edge wrapper over `csv_fwrite2` (14 edges). Every harness for them that ran saturated at
     6/14 (+1) = cov 6–7. They are input-sensitive (7 > 5) and cover the target, yet fail only the MIN_GAIN = 10 floor
     (untuned 4, fewshot 9).
   - With the frozen G4 thresholds and this seed corpus, these two functions are effectively unpassable. Flagged only.
4. **Model weakness:** missing standard headers (rule 2 of the prompt asks for them, and the few-shot examples
   show them), invented identifiers and members, pointer-type mismatches, and the libcsv crash bugs.

## 5. The 2 few-shot passes: do they resemble the examples? Yes.
- `csv_write` (T=0.8, idx 5, cov 13): includes exactly `<stdint.h>`, `<stddef.h>`, `"csv.h"` and the comment
  "Feeds the fuzz bytes as a length-delimited input and …". Both are near-verbatim from the libyaml `good.c` example.
- `csv_write2` (T=0.8, idx 1, cov 14): `malloc` → `if (!dest) return 0;` → call → `free`, the cjson/inih `good.c` shape.
- Both targets are single-call buffer+length functions needing no setup API, the held-out functions closest to the
  examples (like `yaml_parser_set_input_string(&p, Data, Size)`).
- Few-shot copying also shows up in failures: `csv_parser_initialize` / `csv_parser_set_input_string` mirror the
  libyaml example's API names.
- Both passes are shallow (12–14 of `csv_write2`'s 27 edges).
