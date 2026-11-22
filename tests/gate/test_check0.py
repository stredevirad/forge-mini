"""Gate check 0 (SPEC E3 changed v1.3): a harness may not define any symbol the library under test exports."""
from pathlib import Path

from forge import gate as G

ROOT = Path(__file__).resolve().parents[2]


def test_parse_nm():
    out = "0000000000000000 T LLVMFuzzerTestOneInput\n0000000000000010 T cJSON_Parse\n                 U malloc\n" \
          "0000000000000008 C counter\n0000000000000000 D table\n"
    assert G.parse_nm(out) == {"LLVMFuzzerTestOneInput", "cJSON_Parse", "counter", "table"}   # U (undefined) excluded


def test_library_exports_cjson():
    ex = G.library_exports("cjson")
    assert "cJSON_Parse" in ex and "cJSON_Delete" in ex
    assert not any(n.startswith("__") for n in ex) and "LLVMFuzzerTestOneInput" not in ex


def test_check0_rejects_before_link():
    cfg = G.load_config()
    src = (ROOT / "fixtures" / "cjson" / "redefines_target.c").read_text()
    rec, code = G.check("cjson", "cJSON_Parse", src, cfg, ROOT / "runs" / "pytest_gate" / "check0-redefines")
    assert code == 1 and rec["fail_reason"] == "defines_library_symbol" and not rec["build"]["ok"]
    assert "check0: harness defines symbol(s) exported by libcjson.a: cJSON_Parse" in rec["build"]["stderr_tail"]
    assert rec["gate_version"] == "3" and rec["run"]["execs"] == 0       # never linked or run
    src = (ROOT / "fixtures" / "libyaml" / "defines_lib_symbol.c").read_text()
    rec, _ = G.check("libyaml", "yaml_parser_parse", src, cfg, ROOT / "runs" / "pytest_gate" / "check0-libsym")
    assert rec["fail_reason"] == "defines_library_symbol" and "yaml_emitter_flush" in rec["build"]["stderr_tail"]


def test_library_exports_is_safe_under_concurrency():
    """Regression (found by the batch-resume load test): parallel workers/processes looking up exports at once
    raced on a shared scratch dir (FileExistsError). Many threads x fresh caches must all succeed."""
    import concurrent.futures as cf
    def fresh(_):
        G._EXPORTS.pop("cjson", None)
        return G.library_exports("cjson")
    with cf.ThreadPoolExecutor(max_workers=8) as ex:
        res = list(ex.map(fresh, range(16)))
    assert all("cJSON_Parse" in r for r in res)
    import subprocess, sys
    code = "from forge import gate as G; assert 'cJSON_Parse' in G.library_exports('cjson')"
    procs = [subprocess.Popen([sys.executable, "-c", code], cwd=ROOT) for _ in range(6)]   # cross-process
    assert all(p.wait(timeout=120) == 0 for p in procs)
