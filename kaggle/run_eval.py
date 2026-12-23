"""Kaggle kernel: run LedgerLens evaluations on a free Kaggle GPU instead of the laptop.

Pre-registered plan (decided before any run):
  The 62 practice questions (FinanceBench, none from the 50 test questions) are split by a hash of their id
  into a decision half and a held-out half. Nobody has looked at the held-out half's answers.
  1. Decision half: agent v1 vs agent v2, same index.
  2. Only if v2 gets strictly more decision-half questions right than v1:
     a. held-out half, v1 and v2: the cleanest number, since nothing was tuned on it;
     b. the original test set (180 questions), v1 and v2 on the ORIGINAL index, both on this GPU.
        Its FinanceBench part is no longer unseen (v2's fixes were chosen after reading its errors), so the
        first run's 60% stays the headline untouched result.
Outputs land in /kaggle/working/out/.
Needs the kernel's internet ON (to install Ollama and pull the models) and the private dataset attached.
"""
import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

MODEL = os.environ.get("LEDGERLENS_MODEL", "qwen3.5:9b")
ON_KAGGLE = Path("/kaggle/input").exists()
# Locally (laptop): run from the repo root, `python kaggle/run_eval.py`; outputs go to runs/compare/out.
WORK = Path("/kaggle/working") if ON_KAGGLE else Path(__file__).resolve().parents[1]
OUT = WORK / "out" if ON_KAGGLE else WORK / "runs" / "compare" / "out"
OUT_REL = "out" if ON_KAGGLE else "runs/compare/out"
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


if ON_KAGGLE:
    # --- inputs: the private dataset holds the code archive and two data folders ---------------------------
    src = Path(glob.glob("/kaggle/input/*/ledgerlens-src.tar.gz")[0]).parent
    for name in ("data", "data_dev"):
        if not (WORK / name).exists():
            shutil.copytree(src / name, WORK / name)
    sh(f"mkdir -p {WORK}/code && tar xzf {src}/ledgerlens-src.tar.gz -C {WORK}/code")
    sh(f"pip install -q -e {WORK}/code")
    # --- Ollama ---------------------------------------------------------------------------------------------
    if not shutil.which("ollama"):
        sh("apt-get -qq update && apt-get -qq install -y zstd > /dev/null", check=False)
        sh("curl -fsSL https://ollama.com/install.sh | sh")
    subprocess.Popen("ollama serve > /kaggle/working/out/ollama.log 2>&1", shell=True)
    time.sleep(8)
    sh(f"ollama pull {MODEL} && ollama pull nomic-embed-text")
log(sh("nvidia-smi --query-gpu=name,memory.used,memory.total --format=csv", check=False))

LL = f'cd {"/d " if os.name == "nt" else ""}"{WORK}" && "{sys.executable}" -m ledgerlens.cli'



def acc(path, system="agent"):
    rows = [json.loads(l) for l in open(path)] if Path(path).exists() else []
    rows = [r for r in rows if r["system"] == system and r["correct"] is not None]
    return sum(r["correct"] for r in rows), len(rows)


# --- 1. practice set ---------------------------------------------------------------------------------------------
if not (WORK / "data_dev" / "vectors.npy").exists():
    sh(f"{LL} --data data_dev embed")
if ON_KAGGLE:
    shutil.copy(WORK / "data_dev" / "vectors.npy", OUT / "data_dev_vectors.npy")
dev = dict(LEDGERLENS_SCOPE="dev")
qs = [json.loads(l) for l in open(WORK / "data_dev" / "dev_questions.jsonl")]
half = lambda q: int(hashlib.sha1(q["id"].encode()).hexdigest(), 16) % 2   # 0 = decision, 1 = held out
for name, h in (("decide", 0), ("holdout", 1)):
    with open(WORK / "data_dev" / f"{name}_questions.jsonl", "w") as f:
        for q in qs:
            if half(q) == h:
                f.write(json.dumps(q) + "\n")
for v in ("v1", "v2"):
    sh(f"{LL} --data data_dev eval --model {MODEL} --system agent --questions data_dev/decide_questions.jsonl "
       f"--out {OUT_REL}/decide_{v}.jsonl", env={**dev, "LEDGERLENS_AGENT": v})
d1, d2 = acc(OUT / "decide_v1.jsonl"), acc(OUT / "decide_v2.jsonl")
log(f"decision half: v1 {d1[0]}/{d1[1]}, v2 {d2[0]}/{d2[1]}")
decision = {"decide_v1": d1, "decide_v2": d2, "v2_wins": d2[0] > d1[0]}
(OUT / "decision.json").write_text(json.dumps(decision, indent=1))

# --- 2. held-out half and test set, only if v2 won on the decision half -----------------------------------
if decision["v2_wins"]:
    for v in ("v1", "v2"):
        sh(f"{LL} --data data_dev eval --model {MODEL} --system agent --questions data_dev/holdout_questions.jsonl "
           f"--out {OUT_REL}/holdout_{v}.jsonl", env={**dev, "LEDGERLENS_AGENT": v})
    decision["holdout_v1"], decision["holdout_v2"] = acc(OUT / "holdout_v1.jsonl"), acc(OUT / "holdout_v2.jsonl")
    (OUT / "decision.json").write_text(json.dumps(decision, indent=1))
    log(f"held-out half: v1 {decision['holdout_v1']}, v2 {decision['holdout_v2']}")
    for v in ("v1", "v2"):
        sh(f"{LL} --data data eval --model {MODEL} --system agent --out {OUT_REL}/test_{v}.jsonl",
           env={"LEDGERLENS_AGENT": v})
    for v in ("v1", "v2"):
        log(sh(f"{LL} report {OUT_REL}/test_{v}.jsonl", check=False))
else:
    log("v2 did not beat v1 on the decision half; nothing else run (pre-registered rule)")
log("done")
