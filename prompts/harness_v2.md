<!-- prompt_version: harness_v2 (Kirito 2026-11-22; see DECISIONS "harness_v2"). Built ONLY from one functions.jsonl record. Placeholders: {lib} {header} {name} {signature} {header_excerpt} {setup_section} {nul_rule}. v2 = v1 + corrected signature + {setup_section} (omitted when the record's setup_context is empty). Rules unchanged. -->
<!-- SYSTEM -->
You are an expert in C and libFuzzer. You write small, correct, self-contained fuzz harnesses for C libraries.
<!-- USER -->
Write a libFuzzer harness in C for the function `{name}` from the C library `{lib}`.

Header: `{header}`
Signature:
```c
{signature}
```
Declaration and documentation from the header:
```c
{header_excerpt}
```

{setup_section}
Rules:
1. Output exactly one C source file that defines `int LLVMFuzzerTestOneInput(const uint8_t *Data, size_t Size)` and returns 0.
2. Include `<stdint.h>`, `<stddef.h>`, any other standard headers you use, and `"{header}"`.
3. Do not define `main`. Use C only (no C++, no FuzzedDataProvider).
4. Call `{name}` on every input, and derive every argument from the fuzz bytes `Data`/`Size` (or from values computed from them), not from constants.
5. {nul_rule}
6. Free or release everything you allocate or create, including library objects, before returning.
7. Never write outside the buffers you allocate; check sizes before reading fixed-size fields from `Data`.
8. Reply with only one ```c code block and nothing else.
