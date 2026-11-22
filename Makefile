# FORGE-Mini. Targets not yet implemented fail loudly with the milestone that adds them.
SHELL := /bin/bash
.PHONY: check-env test test-secret-scan test-py venv hooks train-smoke export-smoke test-sandbox libs baselines inventory test-gate gen-smoke dataset test-eval baselines-run colab-notebook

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
# Stand-in data on the laptop; on the 405B day override: make dataset DATASET_RUNS="data/405b"
DATASET_RUNS ?= runs/standin_train_harness_v2 runs/gen_smoke_harness_v2   # stand-in data (scripts/standin_data.sh), frozen prompt
DATASET_OUT ?= data/dataset
dataset:
	@test -x $(PY) || bash setup/python_env.sh
	@$(PY) -m forge.dataset $(foreach d,$(DATASET_RUNS),$(foreach f,$(wildcard $(d)/gen*.jsonl),--gen $(f))) \
	   $(foreach d,$(DATASET_RUNS),$(foreach f,$(wildcard $(d)/gate*.jsonl),--gate $(f))) --out-dir $(DATASET_OUT)

train-smoke:
	@test -x .venv-train/bin/python || bash setup/train_env.sh
	@.venv-train/bin/python train/train_qlora.py --cpu-smoke --train $(DATASET_OUT)/train.jsonl --out runs/train/cpu_smoke

export-smoke:
	@bash train/export_gguf.sh --base models/Qwen2.5-Coder-0.5B-Instruct --adapter runs/train/cpu_smoke/adapter --out runs/export/qwen2.5-coder-0.5b-smoke-lora-q4_k_m.gguf
test-eval:
	@test -x $(PY) || bash setup/python_env.sh
	@$(PY) -m pytest -q tests/eval
baselines-run:
	@bash scripts/run_baselines.sh
# M6b: regenerate the Colab/Kaggle T4 notebook from train/qlora_config.yaml + train/train_qlora.py
colab-notebook:
	@$(PY) scripts/build_colab_notebook.py
