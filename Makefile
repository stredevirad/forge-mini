# FORGE-Mini. Targets not yet implemented fail loudly with the milestone that adds them.
SHELL := /bin/bash
.PHONY: check-env test test-secret-scan test-py venv hooks test-sandbox libs baselines inventory test-gate gen-smoke dataset test-eval baselines-run

check-env:
	@bash scripts/check_env.sh

hooks:
	@install -m 755 tools/pre-commit .git/hooks/pre-commit && echo "pre-commit hook installed"

test-secret-scan:
	@bash tests/secret_scan/test_secret_scan.sh

test: test-secret-scan test-sandbox test-py

define TODO
	@echo "make $@: not implemented until $(1) (see MASTER.md Part H)" >&2; exit 2
endef
test-sandbox:
	@bash tests/sandbox/run_tests.sh
libs:
	@bash scripts/fetch_libs.sh && bash scripts/build_libs.sh
baselines:
	@python3 scripts/baselines.py
PY := .venv/bin/python

venv:
	@bash setup/python_env.sh

inventory:
	@test -x $(PY) || bash setup/python_env.sh
	@$(PY) -m forge.inventory && $(PY) -m pytest -q tests/inventory

test-py:
	@test -x $(PY) || bash setup/python_env.sh
	@$(PY) -m pytest -q tests
test-gate:
	@test -x $(PY) || bash setup/python_env.sh
	@$(PY) -m pytest -q tests/gate
	@bash tests/gate/test_batch_resume.sh
gen-smoke:
	@bash scripts/gen_smoke.sh
dataset: ; $(call TODO,M6)
test-eval: ; $(call TODO,M7)
baselines-run: ; $(call TODO,M8)
