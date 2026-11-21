"""forge.client — resumable generation client with pluggable adapters (ADR-004, SPEC E4 gen.jsonl).

  python -m forge.client --config config/teacher.local.yaml --condition teacher --split dev \
      --out runs/gen/smoke.jsonl [--limit N] [--samples K] [--fn-id ID ...]

- Adapters: `openai` (OpenAI-compatible /v1/chat/completions) first; others register in ADAPTERS.
- Per-request timeout; retries with exponential backoff + jitter on timeouts, connection errors, 429 and 5xx
  (honours Retry-After); a token-bucket rate limiter; a bounded worker pool (batching).
- Resume: sample_ids already in --out are skipped; each result is appended and fsync'd as it arrives.
  Requests that exhaust their retries are NOT written, so the next run retries them.
- Held-out guard (MASTER Rule 5): condition `teacher` (training data) refuses held-out functions.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import json
import os
import random
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import yaml

from forge.prompts import PROMPT_VERSION, build_messages, extract_harness, prompt_sha256

ROOT = Path(__file__).resolve().parent.parent
EVAL_CONDITIONS = {"teacher_ref", "untuned", "fewshot", "tuned"}
CONDITIONS = EVAL_CONDITIONS | {"teacher"}


class TransientError(Exception):
    def __init__(self, msg: str, retry_after: float | None = None):
        super().__init__(msg)
        self.retry_after = retry_after


class PermanentError(Exception):
    pass


@dataclass
class Response:
    text: str | None
    finish_reason: str | None
    tokens_in: int
    tokens_out: int


# ------------------------------------------------------------------ adapters
def openai_adapter(cfg: dict, messages: list[dict], params: dict, timeout: float) -> Response:
    body = {"model": cfg["model_id"], "messages": messages, "temperature": params["temperature"],
            "top_p": params["top_p"], "max_tokens": params["max_tokens"], "seed": params["seed"], "stream": False}
    req = urllib.request.Request(cfg["base_url"].rstrip("/") + "/chat/completions",
                                 data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    key_env = cfg.get("api_key_env")
    if key_env and os.environ.get(key_env):
        req.add_header("Authorization", f"Bearer {os.environ[key_env]}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        ra = e.headers.get("Retry-After") if e.headers else None
        if e.code == 429 or e.code >= 500:
            raise TransientError(f"HTTP {e.code}", float(ra) if ra and ra.replace('.', '', 1).isdigit() else None)
        raise PermanentError(f"HTTP {e.code}: {e.read()[:300]!r}")
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
        raise TransientError(f"{type(e).__name__}: {e}")
    try:
        d = json.loads(raw)
        ch = d["choices"][0]
        usage = d.get("usage") or {}
        return Response(ch["message"].get("content"), ch.get("finish_reason"),
                        int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0))
    except (json.JSONDecodeError, KeyError, IndexError, TypeError, AttributeError) as e:
        raise TransientError(f"malformed response: {type(e).__name__}: {raw[:200]!r}")


ADAPTERS: dict[str, Callable[..., Response]] = {"openai": openai_adapter}


# ------------------------------------------------------------------ rate limiter
@dataclass
class RateLimiter:
    rpm: float
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _next: float = 0.0

    def wait(self) -> None:
        if not self.rpm or self.rpm <= 0:
            return
        gap = 60.0 / self.rpm
        with self._lock:
            now = time.monotonic()
            t = max(now, self._next)
            self._next = t + gap
        if t > now:
            time.sleep(t - now)


# ------------------------------------------------------------------ core
def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def make_sample_id(fn_id: str, condition: str, prompt_sha: str, model_id: str, temperature: float, seed: int, idx: int) -> str:
    key = f"{fn_id}|{condition}|{PROMPT_VERSION}|{prompt_sha}|{model_id}|{temperature}|{seed}|{idx}"
    return hashlib.sha256(key.encode()).hexdigest()


def load_done(out: Path) -> set[str]:
    done: set[str] = set()
    if not out.exists():
        return done
    good = []
    for line in out.read_text().splitlines():
        try:
            done.add(json.loads(line)["sample_id"])
            good.append(line)
        except (json.JSONDecodeError, KeyError):
            continue   # torn last line from a kill: dropped and re-requested
    out.write_text("".join(l + "\n" for l in good))
    return done


def sample_schedule(condition: str, sampling: dict, samples: int | None = None) -> list[dict]:
    """Per-function list of sampling settings, one entry per sample_idx (0, 1, ...).

    teacher: samples_per_fn draws of `teacher`.
    eval conditions (SPEC E4 v1.1): sample_idx 0 = `eval.greedy` (T=0), then `eval.sampled.samples_per_fn` draws
    of `eval.sampled` (T=0.8). `samples` overrides the teacher count, or the number of sampled (T>0) eval draws.
    """
    if condition == "teacher":
        s = sampling["teacher"]
        return [s] * (samples if samples is not None else int(s["samples_per_fn"]))
    ev = sampling["eval"]
    if "greedy" not in ev or "sampled" not in ev:
        raise ValueError("config/models.yaml sampling.eval must have `greedy` and `sampled` (eval protocol v1.1)")
    if int(ev["greedy"]["samples_per_fn"]) != 1 or float(ev["greedy"]["temperature"]) != 0.0:
        raise ValueError("sampling.eval.greedy must be exactly 1 sample at temperature 0")
    if float(ev["sampled"]["temperature"]) <= 0.0:
        raise ValueError("sampling.eval.sampled must have temperature > 0 (greedy rows are identified by T == 0)")
    k = samples if samples is not None else int(ev["sampled"]["samples_per_fn"])
    return [ev["greedy"]] + [ev["sampled"]] * k


def plan(records: list[dict], condition: str, sampling: dict, cfg: dict, samples: int | None,
         fewshot: list[dict] | None = None) -> list[dict]:
    if condition not in CONDITIONS:
        raise ValueError(f"unknown condition {condition}")
    if (condition == "fewshot") != (fewshot is not None):
        raise ValueError("few-shot examples are required for, and only for, condition `fewshot`")
    schedule = sample_schedule(condition, sampling, samples)
    jobs = []
    for rec in records:
        if condition == "teacher" and rec["split"] == "heldout":
            raise PermissionError(f"Rule 5: held-out function {rec['fn_id']} cannot be used for teacher (training) data")
        msgs = build_messages(rec, fewshot=fewshot)
        psha = prompt_sha256(msgs)
        for idx, s in enumerate(schedule):
            seed = int(sampling.get("base_seed", 1)) + idx
            jobs.append({"rec": rec, "messages": msgs, "prompt_sha256": psha, "sample_idx": idx,
                         "params": {"temperature": float(s["temperature"]), "top_p": float(s["top_p"]),
                                    "max_tokens": int(s["max_tokens"]), "seed": seed},
                         "sample_id": make_sample_id(rec["fn_id"], condition, psha, cfg["model_id"],
                                                     float(s["temperature"]), seed, idx)})
    return jobs


def run(jobs: list[dict], cfg: dict, condition: str, out: Path, adapter: Callable[..., Response] | None = None,
        sleep: Callable[[float], None] = time.sleep, log: Callable[[str], None] = lambda m: print(m, file=sys.stderr)) -> dict:
    adapter = adapter or ADAPTERS[cfg.get("adapter", "openai")]
    out.parent.mkdir(parents=True, exist_ok=True)
    done = load_done(out)
    todo = [j for j in jobs if j["sample_id"] not in done]
    limiter = RateLimiter(float(cfg.get("rpm", 0) or 0))
    lock = threading.Lock()
    stats = {"planned": len(jobs), "skipped": len(jobs) - len(todo), "written": 0, "failed_transient": 0,
             "failed_permanent": 0, "extract_ok": 0, "tokens_out": 0, "gen_seconds": 0.0}
    max_retries = int(cfg.get("max_retries", 5))
    timeout = float(cfg.get("timeout_s", 300))
    base = float(cfg.get("backoff_base_s", 2.0))

    def one(j: dict) -> None:
        rec, err, resp = j["rec"], None, None
        req_ts = now_iso()
        t0 = time.monotonic()
        for attempt in range(max_retries + 1):
            limiter.wait()
            try:
                resp = adapter(cfg, j["messages"], j["params"], timeout)
                break
            except TransientError as e:
                if attempt == max_retries:
                    with lock:
                        stats["failed_transient"] += 1
                    log(f"give up {rec['fn_id']}#{j['sample_idx']}: {e} (will retry on next run)")
                    return
                delay = e.retry_after if e.retry_after is not None else base * (2 ** attempt) * (0.5 + random.random())
                log(f"retry {attempt + 1}/{max_retries} {rec['fn_id']}#{j['sample_idx']} in {delay:.1f}s: {e}")
                sleep(delay)
            except PermanentError as e:
                err = str(e)
                with lock:
                    stats["failed_permanent"] += 1
                break
        latency = round(time.monotonic() - t0, 3)
        harness = extract_harness(resp.text) if resp else None
        row = {"sample_id": j["sample_id"], "fn_id": rec["fn_id"], "condition": condition,
               "endpoint": cfg.get("endpoint", "unknown"), "model_id": cfg["model_id"],
               "prompt_version": PROMPT_VERSION, "prompt_sha256": j["prompt_sha256"],
               **j["params"], "sample_idx": j["sample_idx"], "request_ts": req_ts, "response_ts": now_iso(),
               "latency_s": latency, "tokens_in": resp.tokens_in if resp else 0,
               "tokens_out": resp.tokens_out if resp else 0, "finish_reason": resp.finish_reason if resp else None,
               "raw_text": resp.text if resp else None, "harness_code": harness, "extract_ok": harness is not None,
               "error": err}
        line = json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n"
        with lock:
            with open(out, "a") as f:
                f.write(line)
                f.flush()
                os.fsync(f.fileno())
            stats["written"] += 1
            stats["extract_ok"] += int(harness is not None)
            stats["tokens_out"] += row["tokens_out"]
            stats["gen_seconds"] += latency
            log(f"[{stats['written'] + stats['skipped']}/{stats['planned']}] {rec['fn_id']}#{j['sample_idx']} "
                f"{row['tokens_out']} tok {latency:.1f}s extract={'ok' if harness else 'FAIL'}")

    with cf.ThreadPoolExecutor(max_workers=max(1, int(cfg.get("concurrency", 2)))) as ex:
        list(ex.map(one, todo))
    return stats


def select(records: list[dict], split: str | None, fn_ids: list[str] | None, limit: int | None) -> list[dict]:
    sel = [r for r in records if (split is None or r["split"] == split) and (not fn_ids or r["fn_id"] in fn_ids)]
    return sel[:limit] if limit else sel


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="forge.client")
    ap.add_argument("--config", required=True)
    ap.add_argument("--functions", default=str(ROOT / "data" / "functions.jsonl"))
    ap.add_argument("--condition", required=True, choices=sorted(CONDITIONS))
    ap.add_argument("--split", choices=["train", "dev", "heldout"])
    ap.add_argument("--fn-id", action="append")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--samples", type=int,
                    help="override: teacher samples per function, or the number of T>0 eval samples (greedy is always sample 0)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    cfg = yaml.safe_load(Path(a.config).read_text())
    for k in ("base_url", "model_id"):
        if str(cfg.get(k, "OPEN")) == "OPEN":
            print(f"forge.client: {a.config}: {k} is OPEN", file=sys.stderr)
            return 2
    sampling = yaml.safe_load((ROOT / "config" / "models.yaml").read_text())["sampling"]
    records = [json.loads(l) for l in Path(a.functions).read_text().splitlines()]
    fewshot = None
    if a.condition == "fewshot":   # M8: training-library good.c fixtures only (forge/fewshot.py re-checks on load)
        from forge.fewshot import load as load_fewshot
        fewshot = load_fewshot()
    jobs = plan(select(records, a.split, a.fn_id, a.limit), a.condition, sampling, cfg, a.samples, fewshot)
    stats = run(jobs, cfg, a.condition, Path(a.out))
    tps = stats["tokens_out"] / stats["gen_seconds"] if stats["gen_seconds"] else 0
    stats["tokens_per_s_per_request"] = round(tps, 2)
    print(json.dumps(stats))
    return 0 if stats["failed_transient"] == 0 else 3


if __name__ == "__main__":
    sys.exit(main())
