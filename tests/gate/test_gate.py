"""M4 gate contract tests: every fixture gets its expected verdict (SPEC E5: tests define correctness)."""
import json
from pathlib import Path

import pytest
import yaml

from forge import gate

ROOT = Path(__file__).resolve().parents[2]
EXP = yaml.safe_load((ROOT / "tests/gate/expected.yaml").read_text())
CASES = [(lib, f.stem) for lib in EXP["targets"] for f in sorted((ROOT / "fixtures" / lib).glob("*.c"))]


@pytest.mark.parametrize("lib,name", CASES, ids=[f"{l}-{n}" for l, n in CASES])
def test_fixture_verdict(lib, name):
    cfg = gate.load_config()
    src = (ROOT / "fixtures" / lib / f"{name}.c").read_text()
    rec, code = gate.check(lib, EXP["targets"][lib], src, cfg, ROOT / "runs" / "pytest_gate" / f"{lib}-{name}")
    assert rec["verdict"] == EXP["expected"][name], rec["fail_reason"]
    assert code == (0 if rec["verdict"] == "pass" else 1)
    fam = EXP["reasons"].get(name)
    if fam:
        assert fam in (rec["fail_reason"] or "")
    import jsonschema
    jsonschema.validate(rec, json.loads((ROOT / "schemas/gate.schema.json").read_text()))
