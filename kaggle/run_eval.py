"""Kaggle kernel: run LedgerLens evaluations on a free Kaggle GPU instead of the laptop.

Pre-registered plan (decided before any run):
  1. Practice set (62 FinanceBench questions, none from the test set): agent v1 vs agent v2, same index.
  2. Only if v2 gets strictly more practice questions right than v1, run the test set (180 questions)
     with agent v1 and agent v2 on the ORIGINAL index, both on this GPU, so the comparison is like for like.
Outputs land in /kaggle/working/out/.
Needs the kernel's internet ON (to install Ollama and pull the models) and the private dataset attached.
"""
import glob
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

MODEL = os.environ.get("LEDGERLENS_MODEL", "qwen3.5:9b")
WORK = Path("/kaggle/working")
OUT = WORK / "out"
OUT.mkdir(parents=True, exist_ok=True)
LOG = open(OUT / "run.log", "a", buffering=1)


def log(*a):
    msg = time.strftime("%H:%M:%S ") + " ".join(map(str, a))
    print(msg, flush=True)
    LOG.write(msg + "\n")


def sh(cmd, env=None, check=True):
    log("$", cmd)
    r = subprocess.run(cmd, shell=True, env={**os.environ, **(env or {})}, text=True,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    LOG.write(r.stdout[-20000:])
    if check and r.returncode:
        log(r.stdout[-3000:])
        raise SystemExit(f"failed: {cmd}")
    return r.stdout


# --- inputs: the private dataset holds the code archive and two data folders -------------------------------
src = Path(glob.glob("/kaggle/input/*/ledgerlens-src.tar.gz")[0]).parent
for name in ("data", "data_dev"):
    if not (WORK / name).exists():
        shutil.copytree(src / name, WORK / name)
sh(f"mkdir -p {WORK}/code && tar xzf {src}/ledgerlens-src.tar.gz -C {WORK}/code")
sh(f"pip install -q -e {WORK}/code")

# --- Ollama ---------------------------------------------------------------------------------------------------
if not shutil.which("ollama"):
    sh("apt-get -qq update && apt-get -qq install -y zstd > /dev/null", check=False)
    sh("curl -fsSL https://ollama.com/install.sh | sh")
subprocess.Popen("ollama serve > /kaggle/working/out/ollama.log 2>&1", shell=True)
time.sleep(8)
sh(f"ollama pull {MODEL} && ollama pull nomic-embed-text")
log(sh("nvidia-smi --query-gpu=name,memory.used,memory.total --format=csv", check=False))

LL = f"cd {WORK} && python -m ledgerlens.cli"


def acc(path, system="agent"):
    rows = [json.loads(l) for l in open(path)] if Path(path).exists() else []
    rows = [r for r in rows if r["system"] == system and r["correct"] is not None]
    return sum(r["correct"] for r in rows), len(rows)


# --- 1. practice set ---------------------------------------------------------------------------------------------
if not (WORK / "data_dev" / "vectors.npy").exists():
    sh(f"{LL} --data data_dev embed")
shutil.copy(WORK / "data_dev" / "vectors.npy", OUT / "data_dev_vectors.npy")
dev = dict(LEDGERLENS_SCOPE="dev")
for v in ("v1", "v2"):
    sh(f"{LL} --data data_dev eval --model {MODEL} --system agent --questions data_dev/dev_questions.jsonl "
       f"--out out/dev_{v}.jsonl", env={**dev, "LEDGERLENS_AGENT": v})
d1, d2 = acc(OUT / "dev_v1.jsonl"), acc(OUT / "dev_v2.jsonl")
log(f"practice set: v1 {d1[0]}/{d1[1]}, v2 {d2[0]}/{d2[1]}")
decision = {"practice_v1": d1, "practice_v2": d2, "run_test": d2[0] > d1[0]}
(OUT / "decision.json").write_text(json.dumps(decision, indent=1))

# --- 2. test set, only if v2 won on practice ----------------------------------------------------------------
if decision["run_test"]:
    for v in ("v1", "v2"):
        sh(f"{LL} --data data eval --model {MODEL} --system agent --out out/test_{v}.jsonl",
           env={"LEDGERLENS_AGENT": v})
    for v in ("v1", "v2"):
        log(sh(f"{LL} report out/test_{v}.jsonl", check=False))
else:
    log("v2 did not beat v1 on the practice set; test set not run (pre-registered rule)")
log("done")
