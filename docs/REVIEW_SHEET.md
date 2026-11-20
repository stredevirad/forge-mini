# REVIEW_SHEET — hand review of harnesses (SPEC E6)

Generate (10 random harnesses per condition, fixed seed, deterministic):
```
.venv/bin/python -m forge.report review --gen <gen files...> --gate <gate files...> --out runs/review.md --seed 1
```
Score each harness 0/1/2 in the table:
- **args:** every argument is derived from the fuzz bytes sensibly (sizes checked, no constants standing in for input).
- **nul:** C-string APIs get a NUL-terminated copy; buffer+length APIs get the exact length.
- **cleanup:** everything allocated or created is freed/released on every path.
The gate verdict is shown for context only; reviewers should score without trying to match it.
