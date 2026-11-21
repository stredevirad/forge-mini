"""M5 client tests against a tiny local mock server (errors, delays, malformed outputs, resume)."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import jsonschema
import pytest

from forge import client
from forge.prompts import build_messages, extract_harness

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((ROOT / "schemas" / "gen.schema.json").read_text())
GOOD = "Here:\n```c\n#include <stdint.h>\n#include <stddef.h>\nint LLVMFuzzerTestOneInput(const uint8_t *d, size_t n){(void)d;(void)n;return 0;}\n```\n"
REC = {"fn_id": "cjson:cJSON_Parse", "lib": "cjson", "lib_commit": "0" * 40, "split": "dev", "name": "cJSON_Parse",
       "signature": "cJSON * cJSON_Parse(const char *value)", "header": "cJSON.h",
       "header_excerpt": "CJSON_PUBLIC(cJSON *) cJSON_Parse(const char *value);", "fuzzable_reason": "c_string",
       "needs_nul_termination": True}
SAMPLING = {"base_seed": 1, "teacher": {"samples_per_fn": 3, "temperature": 0.8, "top_p": 0.95, "max_tokens": 64},
            "eval": {"greedy": {"samples_per_fn": 1, "temperature": 0.0, "top_p": 1.0, "max_tokens": 64},
                     "sampled": {"samples_per_fn": 5, "temperature": 0.8, "top_p": 0.95, "max_tokens": 64}}}


class Mock:
    """Script of responses consumed in order; after the script runs out every call succeeds."""

    def __init__(self, script=None):
        self.script = list(script or [])
        self.calls = 0
        self.lock = threading.Lock()

    def next(self):
        with self.lock:
            self.calls += 1
            return self.script.pop(0) if self.script else ("ok", None)


@pytest.fixture
def server():
    mock = Mock()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            n = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(n))
            kind, arg = mock.next()
            if kind == "delay":
                import time
                time.sleep(arg)
                kind = "ok"
            if kind == "status":
                self.send_response(arg)
                if arg == 429:
                    self.send_header("Retry-After", "0")
                self.end_headers()
                self.wfile.write(b'{"error":"x"}')
                return
            if kind == "malformed":
                payload = b'{"choices": [ broken'
            elif kind == "no_fence":
                payload = json.dumps({"choices": [{"message": {"content": "int main(){}"}, "finish_reason": "stop"}],
                                      "usage": {"prompt_tokens": 10, "completion_tokens": 5}}).encode()
            else:
                assert body["seed"] >= 1 and "messages" in body
                payload = json.dumps({"choices": [{"message": {"content": GOOD}, "finish_reason": "stop"}],
                                      "usage": {"prompt_tokens": 50, "completion_tokens": 40}}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(payload)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    cfg = {"adapter": "openai", "base_url": f"http://127.0.0.1:{srv.server_port}/v1", "model_id": "mock",
           "endpoint": "mock", "timeout_s": 1.0, "max_retries": 3, "backoff_base_s": 0.01, "concurrency": 2, "rpm": 0}
    yield mock, cfg
    srv.shutdown()


def jobs(cfg, cond="teacher", rec=REC):
    return client.plan([rec], cond, SAMPLING, cfg, None)


def read(p):
    return [json.loads(l) for l in p.read_text().splitlines()]


def nosleep(_):
    pass


def test_success_schema_and_seeds(server, tmp_path):
    mock, cfg = server
    out = tmp_path / "gen.jsonl"
    st = client.run(jobs(cfg), cfg, "teacher", out, sleep=nosleep, log=lambda m: None)
    rows = read(out)
    assert st["written"] == 3 and len(rows) == 3
    for r in rows:
        jsonschema.validate(r, SCHEMA)
        assert r["extract_ok"] and "LLVMFuzzerTestOneInput" in r["harness_code"]
    assert sorted(r["seed"] for r in rows) == [1, 2, 3]          # seed = base_seed + sample_idx
    assert len({r["sample_id"] for r in rows}) == 3


@pytest.mark.parametrize("script", [
    [("status", 429)], [("status", 500)], [("status", 503), ("status", 502)], [("malformed", None)], [("delay", 1.5)],
])
def test_transient_errors_are_retried(server, tmp_path, script):
    mock, cfg = server
    mock.script = list(script)
    out = tmp_path / "gen.jsonl"
    j = jobs(cfg)[:1]
    st = client.run(j, cfg, "teacher", out, sleep=nosleep, log=lambda m: None)
    rows = read(out)
    assert len(rows) == 1 and rows[0]["extract_ok"] and rows[0]["error"] is None
    assert mock.calls == len(script) + 1 and st["failed_transient"] == 0


def test_permanent_error_recorded(server, tmp_path):
    mock, cfg = server
    mock.script = [("status", 400)]
    out = tmp_path / "gen.jsonl"
    client.run(jobs(cfg)[:1], cfg, "teacher", out, sleep=nosleep, log=lambda m: None)
    (r,) = read(out)
    jsonschema.validate(r, SCHEMA)
    assert r["error"].startswith("HTTP 400") and not r["extract_ok"] and r["harness_code"] is None


def test_exhausted_retries_not_written_then_resumed(server, tmp_path):
    mock, cfg = server
    mock.script = [("status", 500)] * 4            # max_retries=3 -> 4 attempts, all fail
    out = tmp_path / "gen.jsonl"
    st = client.run(jobs(cfg)[:1], cfg, "teacher", out, sleep=nosleep, log=lambda m: None)
    assert st["failed_transient"] == 1 and not out.exists() or read(out) == []
    st2 = client.run(jobs(cfg)[:1], cfg, "teacher", out, sleep=nosleep, log=lambda m: None)
    assert st2["written"] == 1 and len(read(out)) == 1


def test_malformed_output_extract_fails(server, tmp_path):
    mock, cfg = server
    mock.script = [("no_fence", None)]
    out = tmp_path / "gen.jsonl"
    client.run(jobs(cfg)[:1], cfg, "teacher", out, sleep=nosleep, log=lambda m: None)
    (r,) = read(out)
    assert r["raw_text"] == "int main(){}" and not r["extract_ok"] and r["harness_code"] is None


def test_resume_no_duplicates_and_torn_line(server, tmp_path):
    mock, cfg = server
    out = tmp_path / "gen.jsonl"
    all_jobs = jobs(cfg)
    client.run(all_jobs[:2], cfg, "teacher", out, sleep=nosleep, log=lambda m: None)
    with open(out, "a") as f:
        f.write('{"sample_id": "torn')                # simulated kill mid-write
    st = client.run(all_jobs, cfg, "teacher", out, sleep=nosleep, log=lambda m: None)
    rows = read(out)
    assert st["skipped"] == 2 and st["written"] == 1
    assert len(rows) == 3 and len({r["sample_id"] for r in rows}) == 3


def test_rate_limiter_spacing():
    import time
    rl = client.RateLimiter(rpm=600)                    # 0.1 s apart
    t0 = time.monotonic()
    for _ in range(4):
        rl.wait()
    assert time.monotonic() - t0 >= 0.29


def test_heldout_guard():
    rec = dict(REC, split="heldout", fn_id="libcsv:csv_parse", lib="libcsv", name="csv_parse")
    with pytest.raises(PermissionError):
        client.plan([rec], "teacher", SAMPLING, {"model_id": "m"}, None)
    assert client.plan([rec], "teacher_ref", SAMPLING, {"model_id": "m"}, None)


def test_eval_sampling_v11():
    """SPEC E4 v1.1: 1 greedy (T=0, idx 0) + 5 at T=0.8 (idx 1..5), seed = base_seed + sample_idx."""
    js = client.plan([REC], "untuned", SAMPLING, {"model_id": "m"}, None)
    assert [j["sample_idx"] for j in js] == [0, 1, 2, 3, 4, 5]
    assert [j["params"]["temperature"] for j in js] == [0.0] + [0.8] * 5
    assert [j["params"]["top_p"] for j in js] == [1.0] + [0.95] * 5
    assert [j["params"]["seed"] for j in js] == [1, 2, 3, 4, 5, 6]
    assert len({j["sample_id"] for j in js}) == 6
    # identical settings across eval conditions; only the condition (and so the sample_id) differs
    for cond in ("teacher_ref", "fewshot", "tuned"):
        fs = [{"user": "u", "assistant": "a"}] if cond == "fewshot" else None
        other = client.plan([REC], cond, SAMPLING, {"model_id": "m"}, None, fs)
        assert [j["params"] for j in other] == [j["params"] for j in js]
    two = client.plan([REC], "untuned", SAMPLING, {"model_id": "m"}, 2)      # --samples overrides the T>0 count only
    assert [j["params"]["temperature"] for j in two] == [0.0, 0.8, 0.8]
    assert len(client.plan([REC], "teacher", SAMPLING, {"model_id": "m"}, None)) == 3


def test_eval_sampling_rejects_v1_config():
    old = dict(SAMPLING, eval={"samples_per_fn": 1, "temperature": 0.0, "top_p": 1.0, "max_tokens": 64})
    with pytest.raises(ValueError, match="v1.1"):
        client.plan([REC], "untuned", old, {"model_id": "m"}, None)


def test_repo_models_yaml_eval_protocol():
    import yaml
    m = yaml.safe_load((ROOT / "config" / "models.yaml").read_text())
    assert m["student"]["status"] == "DECIDED" and m["student"]["model"] == "Qwen/Qwen2.5-Coder-1.5B-Instruct"
    sched = client.sample_schedule("untuned", m["sampling"])
    assert [float(s["temperature"]) for s in sched] == [0.0] + [0.8] * 5


@pytest.mark.parametrize("text,ok", [
    (GOOD, True),
    ("```C\nint LLVMFuzzerTestOneInput(const unsigned char*d, unsigned long n){return 0;}\n```", True),
    ("```c\n#include <x.h>\n```\nthen\n```c\nint LLVMFuzzerTestOneInput(const uint8_t*d,size_t n){return 0;}\n```", True),
    ("```c\nint LLVMFuzzerTestOneInput(const uint8_t*d,size_t n){return 0;}\n", True),       # unterminated fence
    ("```c\nint LLVMFuzzerTestOneInput(const uint8_t*d,size_t n){ if (n) {\n", False),       # truncated
    ("no code at all", False), (None, False),
])
def test_extract(text, ok):
    assert (extract_harness(text) is not None) == ok


def test_prompt_uses_only_record():
    msgs = build_messages(REC)
    user = msgs[-1]["content"]
    assert "cJSON_Parse" in user and "cJSON.h" in user and "NUL-terminated" in user
    assert "{" + "name}" not in user and "{" + "nul_rule}" not in user
