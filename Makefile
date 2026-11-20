# FORGE-Mini. Targets not yet implemented fail loudly with the milestone that adds them.
SHELL := /bin/bash
.PHONY: check-env test test-secret-scan hooks test-sandbox libs baselines inventory test-gate gen-smoke dataset test-eval baselines-run

check-env:
	@bash scripts/check_env.sh

hooks:
	@install -m 755 tools/pre-commit .git/hooks/pre-commit && echo "pre-commit hook installed"

test-secret-scan:
	@bash tests/secret_scan/test_secret_scan.sh

test: test-secret-scan test-sandbox

define TODO
	@echo "make $@: not implemented until $(1) (see MASTER.md Part H)" >&2; exit 2
endef
test-sandbox:
	@bash tests/sandbox/run_tests.sh
libs:
	@bash scripts/fetch_libs.sh && bash scripts/build_libs.sh
baselines:
	@python3 scripts/baselines.py
inventory: ; $(call TODO,M3)
test-gate: ; $(call TODO,M4)
gen-smoke: ; $(call TODO,M5)
dataset: ; $(call TODO,M6)
test-eval: ; $(call TODO,M7)
baselines-run: ; $(call TODO,M8)
