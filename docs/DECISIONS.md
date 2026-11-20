# Architecture decisions and proposals

Seeded in M0 from MASTER.md Part I. Proposals that would change SPEC or MASTER are listed
under "Proposals" and need Kirito's approval.

## ADR-001: Where components run
As in MASTER Part B table. Laptop = everything CPU-verifiable; GPU PC = training (+ optional re-runs);
405B = data generation only and never in the final runtime.

## ADR-002: Sandbox = bubblewrap + systemd user scope, not Docker
- Why: Docker's socket is root-equivalent; an agent with access to it could get around the sandbox.
- Trade-off: less image-style portability, so the toolchain is pinned in `TOOLCHAIN.lock` and a
  rootless-Podman swap is kept behind the same `tools/sandbox_run` interface.

## ADR-003: Gate uses fixed executions and a fixed seed, not wall-clock time
- Why: verdicts must be the same on a throttling laptop and on the PC.
- The final eval campaign is time-based but runs every condition on one machine.

## ADR-004: One OpenAI-compatible client with pluggable adapters
The local llama.cpp server, the 405B and any other API differ only by config.

## ADR-005: Gate in Python first, behind a frozen CLI + fixture-test contract
Allows a C++ rewrite without changing anything else.

## Proposals (awaiting Kirito)
- **P-001 (G5): Gate Check 3(c) input-sensitivity is ON by default.** New relative to the earlier
  report. Kirito may veto. Status: OPEN.
- **P-002 (M0 finding): the agent runs as `root` in WSL.** MASTER assumes a normal user who lacks
  root (Rule 9, A10). Recommended: run OpenClaw as an unprivileged Debian user. Status: OPEN.

## Pending verifications (from SPEC)
- E1: uninstrumented harness adds no edges to `cov` — verify in M1/M4.
- E2: LeakSanitizer inside bwrap — verify in M1.
- E3: `-print_coverage=1` availability and exact `INITED cov:` line — verify in M4.
