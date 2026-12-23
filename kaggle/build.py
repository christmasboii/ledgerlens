"""Package LedgerLens for a Kaggle run: a private dataset (code archive + data folders) and a private,
GPU + internet kernel. Run from the repo root on the laptop, then use the printed kaggle commands.

    python kaggle/build.py --user <kaggle-username>
"""
import argparse
import json
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KEEP = ["chunks.jsonl", "vectors.npy", "facts.duckdb", "questions.jsonl", "dev_questions.jsonl", "edgar_years.json"]


def copy_data(src: Path, dst: Path):
    dst.mkdir(parents=True, exist_ok=True)
    for name in KEEP:
        if (src / name).exists():
            shutil.copy2(src / name, dst / name)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--user", required=True)
    p.add_argument("--out", type=Path, default=ROOT / "kaggle" / "build")
    a = p.parse_args()
    ds, kn = a.out / "dataset", a.out / "kernel"
    shutil.rmtree(a.out, ignore_errors=True)
    copy_data(ROOT / "data", ds / "data")
    copy_data(ROOT / "data_dev", ds / "data_dev")
    subprocess.run(["git", "archive", "--format=tar.gz", "-o", str(ds / "ledgerlens-src.tar.gz"), "HEAD"],
                   cwd=ROOT, check=True)
    (ds / "dataset-metadata.json").write_text(json.dumps({
        "title": "ledgerlens-eval-data", "id": f"{a.user}/ledgerlens-eval-data",
        "licenses": [{"name": "other"}], "isPrivate": True}, indent=1))
    kn.mkdir(parents=True)
    shutil.copy2(ROOT / "kaggle" / "run_eval.py", kn / "run_eval.py")
    (kn / "kernel-metadata.json").write_text(json.dumps({
        "id": f"{a.user}/ledgerlens-eval", "title": "ledgerlens-eval", "code_file": "run_eval.py",
        "language": "python", "kernel_type": "script", "is_private": True, "enable_gpu": True,
        "enable_internet": True, "dataset_sources": [f"{a.user}/ledgerlens-eval-data"],
        "competition_sources": [], "kernel_sources": []}, indent=1))
    print(f"""Built {a.out}. Next:
  kaggle datasets create -p {ds} --dir-mode zip      (first time; later: kaggle datasets version -p {ds} -m "update" --dir-mode zip)
  kaggle kernels push -p {kn} --accelerator NvidiaTeslaT4
  kaggle kernels status {a.user}/ledgerlens-eval
  kaggle kernels output {a.user}/ledgerlens-eval -p runs/kaggle""")


if __name__ == "__main__":
    main()
