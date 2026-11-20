#!/usr/bin/env bash
# M4: `harness-gate batch` must resume after being killed mid-run: no duplicates, no losses, schema-valid output.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"
PY="$ROOT/.venv/bin/python"
W="$ROOT/runs/batchtest"
rm -rf "$W"; mkdir -p "$W"
"$PY" - "$W" <<'EOF'
import json, hashlib, sys
from pathlib import Path
w = Path(sys.argv[1])
exp = {"cjson": "cJSON_Parse", "inih": "ini_parse_string", "libyaml": "yaml_parser_parse"}
with open(w / "gen.jsonl", "w") as f:
    for lib, t in exp.items():
        for p in sorted(Path(f"fixtures/{lib}").glob("*.c")):
            f.write(json.dumps({"sample_id": hashlib.sha256(f"{lib}|{p.stem}".encode()).hexdigest(),
                                "fn_id": f"{lib}:{t}", "harness_code": p.read_text()}) + "\n")
    f.write(json.dumps({"sample_id": "noextract", "fn_id": "cjson:cJSON_Parse", "harness_code": None}) + "\n")
EOF
setsid "$PY" -m forge.gate batch --in "$W/gen.jsonl" --out "$W/gate.jsonl" --jobs 2 2>"$W/run1.err" &
P=$!
sleep "${KILL_AFTER:-6}"
kill -KILL -- "-$P" 2>/dev/null || kill -KILL "$P"
wait "$P" 2>/dev/null
n1=$(wc -l < "$W/gate.jsonl" 2>/dev/null || echo 0)
echo "killed after ${KILL_AFTER:-6}s with $n1 records written"
"$PY" -m forge.gate batch --in "$W/gen.jsonl" --out "$W/gate.jsonl" --jobs 2 2>"$W/run2.err"
rc=$?
tail -1 "$W/run2.err"
"$PY" - "$W" "$n1" "$rc" <<'EOF'
import json, sys, jsonschema
from pathlib import Path
w, n1, rc = Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
recs = [json.loads(l) for l in (w / "gate.jsonl").read_text().splitlines()]
gen = [json.loads(l) for l in (w / "gen.jsonl").read_text().splitlines()]
schema = json.loads(Path("schemas/gate.schema.json").read_text())
for r in recs:
    jsonschema.validate(r, schema)
ids = [r["sample_id"] for r in recs]
missing = {g["sample_id"] for g in gen} - set(ids)
dups = len(ids) - len(set(ids))
print(f"records={len(recs)} expected={len(gen)} dups={dups} missing={len(missing)} first_run={n1} rc={rc}")
ok = rc == 0 and dups == 0 and not missing and 0 < n1 < len(gen)
print("BATCH RESUME OK" if ok else "BATCH RESUME FAIL")
sys.exit(0 if ok else 1)
EOF
