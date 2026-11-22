#!/usr/bin/env bash
# Stress check (2026-11-23): 10 consecutive runs of tests/gate/test_batch_resume.sh while `make test` runs in a loop in the background (load).
cd "$(dirname "$0")/.."
rm -f runs/stop_load
( i=0; while [[ ! -e runs/stop_load ]]; do i=$((i+1)); make test > runs/logs/load_make_test_$i.log 2>&1; echo "make test #$i rc=$?" >> runs/logs/load_make_test.summary; done ) &
LOAD=$!
sleep 15                                    # let make test get going (sandbox + gate tests)
pass=0
for k in $(seq 1 10); do
  la=$(cut -d' ' -f1 /proc/loadavg)
  if bash tests/gate/test_batch_resume.sh > runs/logs/batch_resume_$k.log 2>&1; then pass=$((pass+1)); r=PASS; else r=FAIL; fi
  echo "run $k: $r  (load avg at start $la) $(grep -E 'killed after' runs/logs/batch_resume_$k.log)"
done
touch runs/stop_load; wait "$LOAD"
echo "PASSED $pass/10"; cat runs/logs/load_make_test.summary
