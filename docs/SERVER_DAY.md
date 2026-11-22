# SERVER_DAY — the 405B teacher run

One prepared script does the whole run: `scripts/405b_day.sh`. It's resumable, so if anything stops, just rerun it.

## Before the day (needs Kirito)
- [ ] A1 answers from the operator. Fill in `config/teacher.405b.yaml`: `base_url`, `model_id`, `concurrency`, `rpm`,
      `context_length`; set `status: DECIDED`. If the API isn't OpenAI-compatible, an adapter is needed in `forge/client.py`
      (ADAPTERS registry) — ask the agent to add it *before* the day.
- [ ] Put the key in an environment variable, never in a file:  `export FORGE_405B_KEY=...`
- [ ] Laptop plugged in, sleep disabled (A2). No local model server running: `scripts/serve_local.sh stop`.
- [ ] `make test` green on `main`; `data/functions.jsonl` present (`make inventory`).
- [ ] Rehearsal already done: `scripts/405b_day.sh --dry-run` (uses the local stand-in; passed in M5).

## On the day
```
cd ~/forge-mini
export FORGE_405B_KEY=...            # the operator's key
systemd-run --user --unit=forge-405b-day --working-directory=$HOME/forge-mini -- bash scripts/405b_day.sh
journalctl --user -u forge-405b-day -f     # or: tail -f data/405b/405b_day.log
```
What it does:
1. **Preflight:** `GET /models` must return 200; ≥5 GB free; a 3-prompt smoke test (needs ≥1 extracted harness);
   prints measured tok/s and the estimated total duration.
2. **Teacher run** (training data): every train + dev function × 4 samples at T=0.8 (`config/models.yaml`)
   → `data/405b/gen_teacher.jsonl`.
3. **teacher_ref run** (evaluation reference): every frozen held-out function (libcsv 5 + cmp 10) × (1 greedy sample at T=0
   + 5 samples at T=0.8; eval protocol v1.1, `config/models.yaml`) = 90 requests → `data/405b/sealed/gen_teacher_ref.jsonl`.
   Held-out records go only into this eval condition (Rule 5). **SEALED** (Kirito 2026-11-22, DECISIONS D-2026-11-22-5):
   it's generated today because the 405B is only available today, but it is not gated, summarised or opened until
   the final eval, where all four conditions are gated once together.
   When all 90 rows are written, the script seals the file: its SHA-256 and row count are appended to
   `docs/DECISIONS.md`, and `scripts/commit_sealed.sh` commits that line on its own branch, opens a PR and
   squash-merges it (nothing to commit by hand). It refuses safely (and says so) if the checkout isn't on a clean
   `main`. The final eval refuses to gate the file unless the hash still matches.
4. **Gate** the teacher file (resumable) → `gate_teacher.jsonl`.
5. **Summary** per library → `summary_teacher.md`.

**Prompt:** the frozen eval/teacher prompt `harness_v2` (git tag `harness_v2`). The preflight refuses to run if the
prompt or inventory code differs from that tag.

If it stops (network, rate limit, laptop): rerun the same command. Generated and gated samples are skipped.

## After the day
- Copy `data/405b/` somewhere safe (it's gitignored and the only copy of the teacher data).
- `make dataset DATASET_RUNS="data/405b"` → `data/dataset/{train,val}.jsonl` + `stats.json`.
- Then follow `docs/PC_HANDOFF.md` for training on the GPU PC.
