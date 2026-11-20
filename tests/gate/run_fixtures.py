"""Run every fixture through the gate N times; print a calibration table; write runs/gate_fixtures.json."""
import json, sys, time, statistics
import concurrent.futures as cf
from pathlib import Path
import yaml
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from forge import gate

def main(repeats: int = 3, jobs: int = 4) -> int:
    exp = yaml.safe_load((ROOT / "tests/gate/expected.yaml").read_text())
    cfg = gate.load_config()
    tasks = []
    for lib, target in exp["targets"].items():
        for f in sorted((ROOT / "fixtures" / lib).glob("*.c")):
            for rep in range(repeats):
                tasks.append((lib, target, f.stem, rep))
    def run(t):
        lib, target, name, rep = t
        src = (ROOT / "fixtures" / lib / f"{name}.c").read_text()
        t0 = time.monotonic()
        try:
            rec, code = gate.check(lib, target, src, cfg, ROOT / "runs" / "gate_fixtures" / f"{lib}-{name}-{rep}")
        except gate.InfraError as e:
            rec, code = {"verdict": "infra", "fail_reason": str(e), "coverage": {}, "run": {}}, 2
        return t, rec, code, round(time.monotonic() - t0, 1)
    with cf.ThreadPoolExecutor(max_workers=jobs) as ex:
        results = list(ex.map(run, tasks))
    rows, ok = {}, True
    for (lib, target, name, rep), rec, code, secs in results:
        rows.setdefault((lib, name), []).append((rec, code, secs))
    out = []
    for (lib, name), rs in sorted(rows.items()):
        verdicts = [r[0]["verdict"] for r in rs]
        covs = [r[0].get("coverage", {}).get("final_cov") for r in rs]
        firsts = [r[0].get("coverage", {}).get("first_input_cov") for r in rs]
        reasons = sorted({str(r[0].get("fail_reason")) for r in rs})
        want = exp["expected"][name]
        good = all(v == want for v in verdicts)
        fam = exp["reasons"].get(name)
        if fam and not all(fam in str(r[0].get("fail_reason")) for r in rs):
            good = False
        ok &= good
        nums = [c for c in covs if c is not None]
        var = statistics.pvariance(nums) if len(nums) > 1 else 0
        print(f"{'ok  ' if good else 'FAIL'} {lib:8s} {name:14s} want={want:4s} got={verdicts} cov={covs} first={firsts} var={var} secs={[r[2] for r in rs]} reasons={reasons}")
        out.append({"lib": lib, "fixture": name, "want": want, "verdicts": verdicts, "final_cov": covs,
                    "first_input_cov": firsts, "variance": var, "seconds": [r[2] for r in rs], "reasons": reasons,
                    "execs": [r[0].get("run", {}).get("execs") for r in rs]})
    (ROOT / "runs").mkdir(exist_ok=True)
    (ROOT / "runs" / "gate_fixtures.json").write_text(json.dumps(out, indent=2))
    print("ALL FIXTURES AS EXPECTED" if ok else "SOME FIXTURES WRONG")
    return 0 if ok else 1

if __name__ == "__main__":
    sys.exit(main(int(sys.argv[1]) if len(sys.argv) > 1 else 3))
