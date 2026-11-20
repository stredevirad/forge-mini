# FORGE-Mini

Fine-tuning a small code model to write libFuzzer harnesses. Student pilot project.

---

Small student pilot study: does a small open code model, fine-tuned on libFuzzer
harnesses written by a large "teacher" model (kept only if they pass a sandboxed
gate), write more *working* harnesses for unseen C libraries than the same model
untuned or few-shot prompted? Honest measurements over impressive ones.

## Where things are
- `MASTER.md` — the owner's instruction file (source of truth; not edited by the agent).
- `docs/SPEC.md` — frozen experiment spec (gate, data contracts, metrics).
- `docs/GLOSSARY.md` — terms. `docs/DECISIONS.md` — ADRs and proposals. `docs/STATUS.md` — progress log.
- `tools/sandbox_run` — the only way harness code is compiled/run (bubblewrap + systemd scope).
- `forge/` — Python pipeline (inventory, client, gate, dataset, eval).

## For the C++ co-builder
The gate (`harness-gate`) is defined by the CLI contract in `docs/SPEC.md` §E5 and by
the fixture tests in `tests/gate/`. Any implementation that passes those tests is a
drop-in replacement for the Python one.

## Running
```
make check-env          # environment report (M0)
make test               # all tests that exist so far
```
Other targets (`test-sandbox libs baselines inventory test-gate gen-smoke dataset
test-eval baselines-run`) are wired up milestone by milestone; until then they fail
loudly with the milestone that implements them.

## Status
Laptop groundwork phase, milestone M0 (bootstrap). See `docs/STATUS.md`.
