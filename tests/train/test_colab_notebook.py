"""M6b: the Colab/Kaggle T4 notebook parses, embeds the repo's QLoRA config + script verbatim, refuses held-out rows,
and its data-loading cells run on CPU against the stand-in dataset. The GPU cells are never run here."""
import ast
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
NB = ROOT / "train" / "colab_train.ipynb"
TRAIN_PY = ROOT / ".venv-train" / "bin" / "python"
DATASET = ROOT / "data" / "dataset"


def cells():
    return json.loads(NB.read_text())["cells"]


def src(c):
    return "".join(c["source"])


def test_notebook_structure_and_parse():
    nb = json.loads(NB.read_text())
    assert nb["nbformat"] == 4 and nb["metadata"]["kernelspec"]["language"] == "python"
    assert nb["metadata"]["colab"]["gpuType"] == "T4"
    ids = [c["id"] for c in nb["cells"]]
    assert len(ids) == len(set(ids))
    for c in nb["cells"]:
        assert c["cell_type"] in ("markdown", "code") and isinstance(c["source"], list)
        if c["cell_type"] != "code":
            continue
        assert c["outputs"] == [] and c["execution_count"] is None        # committed without outputs
        s = src(c)
        if s.startswith("%%writefile "):
            name, body = s.split("\n", 1)[0].split()[1], s.split("\n", 1)[1]
            yaml.safe_load(body) if name.endswith(".yaml") else ast.parse(body, filename=name)
        else:
            assert not any(l.lstrip().startswith(("!", "%")) for l in s.splitlines()), "magics outside %%writefile"
            ast.parse(s)
    tags = [t for c in nb["cells"] for t in c["metadata"].get("tags", [])]
    assert {"setup", "files", "data", "train", "gpu"} <= set(tags)


def test_embeds_repo_files_verbatim_and_is_current():
    wf = {src(c).split("\n", 1)[0].split()[1]: src(c).split("\n", 1)[1]
          for c in cells() if src(c).startswith("%%writefile ")}
    assert wf["train_qlora.py"] == (ROOT / "train" / "train_qlora.py").read_text()
    assert wf["qlora_config.yaml"] == (ROOT / "train" / "qlora_config.yaml").read_text()
    assert yaml.safe_load(wf["qlora_config.yaml"])["base_model"] == "Qwen/Qwen2.5-Coder-1.5B-Instruct"   # G3
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "build_colab_notebook.py"), "--check"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def run_cells(tmp_path, data_dir, tags=("files", "data")):
    """Execute the notebook's files+data cells on CPU in a fresh .venv-train interpreter (as a notebook would)."""
    if not TRAIN_PY.exists():
        pytest.skip(".venv-train missing (setup/train_env.sh)")
    tok = next((p for p in (ROOT / "models" / "Qwen2.5-Coder-1.5B-Instruct", ROOT / "models" / "Qwen2.5-Coder-0.5B-Instruct")
                if (p / "tokenizer.json").exists()), None)
    if tok is None:
        pytest.skip("no local Qwen2.5-Coder tokenizer")
    runner = tmp_path / "run_nb.py"
    runner.write_text(
        "import json, sys\n"
        "from pathlib import Path\n"
        "nb = json.loads(Path(sys.argv[1]).read_text())\n"
        "tags = set(sys.argv[2].split(','))\n"
        "ns = {'__name__': '__notebook__'}\n"
        "for c in nb['cells']:\n"
        "    if c['cell_type'] != 'code' or not tags & set(c['metadata'].get('tags', [])) or 'gpu' in c['metadata']['tags']:\n"
        "        continue\n"
        "    s = ''.join(c['source'])\n"
        "    if s.startswith('%%writefile '):\n"
        "        head, body = s.split('\\n', 1)\n"
        "        Path(head.split()[1]).write_text(body)\n"
        "    else:\n"
        "        exec(compile(s, c['id'], 'exec'), ns)\n"
        "print('NB-OK', json.dumps({k: len(v) for k, v in ns['rows'].items()}))\n")
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH",)}
    env.update(FORGE_DATA_DIR=str(data_dir), FORGE_TOKENIZER=str(tok), HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
               CUDA_VISIBLE_DEVICES="")
    work = tmp_path / "work"
    work.mkdir()
    return subprocess.run([str(TRAIN_PY), str(runner), str(NB), ",".join(tags)], cwd=work, env=env,
                          capture_output=True, text=True, timeout=600)


def standin_copy(tmp_path, rows_extra=None):
    """The stand-in dataset (M6) was generated with harness_v1 prompts. Only the notebook's loading/format path is
    under test here, so a temp copy is relabelled with the current prompt_version (the notebook refuses others)."""
    from forge.prompts import PROMPT_VERSION
    d = tmp_path / "standin"
    d.mkdir()
    for n in ("train.jsonl", "val.jsonl"):
        rows = [json.loads(l) for l in (DATASET / n).read_text().splitlines() if l.strip()]
        rows = [dict(r, prompt_version=PROMPT_VERSION) for r in rows]
        if n == "train.jsonl" and rows_extra:
            rows += [dict(x, prompt_version=PROMPT_VERSION) for x in rows_extra(rows)]
        (d / n).write_text("".join(json.dumps(r) + "\n" for r in rows))
    return d


def test_data_cells_run_on_cpu_with_standin_dataset(tmp_path):
    if not (DATASET / "train.jsonl").exists():
        pytest.skip("data/dataset missing (make dataset)")
    r = run_cells(tmp_path, standin_copy(tmp_path))
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-3000:]
    n_train = sum(1 for l in (DATASET / "train.jsonl").read_text().splitlines() if l.strip())
    n_val = sum(1 for l in (DATASET / "val.jsonl").read_text().splitlines() if l.strip())
    assert f'NB-OK {{"train.jsonl": {n_train}, "val.jsonl": {n_val}}}' in r.stdout
    assert f"train.jsonl: {n_train} examples" in r.stdout and "assistant tokens with loss" in r.stdout
    assert (tmp_path / "work" / "train_qlora.py").read_text() == (ROOT / "train" / "train_qlora.py").read_text()


def test_data_cells_refuse_heldout_rows(tmp_path):
    if not (DATASET / "train.jsonl").exists():
        pytest.skip("data/dataset missing (make dataset)")
    bad = standin_copy(tmp_path, rows_extra=lambda rows: [dict(rows[0], lib="libcsv", fn_id="libcsv:csv_parse")])
    r = run_cells(tmp_path, bad)
    assert r.returncode != 0 and "HELD-OUT library" in r.stderr


def test_pick_precision():
    import importlib.util
    spec = importlib.util.spec_from_file_location("train_qlora", ROOT / "train" / "train_qlora.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    assert m.pick_precision((7, 5)) == "fp16"            # T4
    assert m.pick_precision((7, 0)) == "fp16"            # V100
    assert m.pick_precision((8, 0)) == "bf16" and m.pick_precision((8, 9)) == "bf16" and m.pick_precision((9, 0)) == "bf16"


def test_gpu_path_still_fails_loudly_without_cuda(tmp_path):
    if not TRAIN_PY.exists():
        pytest.skip(".venv-train missing")
    r = subprocess.run([str(TRAIN_PY), str(ROOT / "train" / "train_qlora.py"), "--train", str(tmp_path / "x.jsonl"),
                        "--out", str(tmp_path / "out")], capture_output=True, text=True, timeout=300,
                       env={**os.environ, "CUDA_VISIBLE_DEVICES": ""})
    assert r.returncode != 0 and "NotImplementedError: requires GPU PC" in r.stderr


def test_pins_come_from_requirements_train():
    req = {l.split("==")[0].strip().lower(): l.split("#")[0].strip() for l in
           (ROOT / "requirements-train.txt").read_text().splitlines() if "==" in l and not l.startswith("#")}
    code = next(src(c) for c in cells() if "PINS = " in src(c))
    pins = ast.literal_eval(code.split("PINS = ", 1)[1].split("\n", 1)[0])
    assert pins and all(p == req[p.split("==")[0].lower()] for p in pins)
    assert "bitsandbytes==0.50.2" in pins and "torch" not in req and not any(p.startswith("torch") for p in pins)


def test_laptop_train_env_skips_bitsandbytes():
    sh = (ROOT / "setup" / "train_env.sh").read_text()
    assert "grep -v '^bitsandbytes' requirements-train.txt" in sh and "-r requirements-train.txt\n" not in sh
