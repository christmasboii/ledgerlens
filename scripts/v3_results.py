"""Helpers for wait_and_run_v3.ps1; they call no model.

    python scripts/v3_results.py drop-crashes runs/v3                 (backs up, then removes crashed rows)
    python scripts/v3_results.py summary runs/v3 runs/compare/out     (v3 against v2 -> runs/v3/summary.md)
"""
import json
import shutil
import sys
from pathlib import Path

FILES = ("practice_v3.jsonl", "test_v3.jsonl")


def rows(path):
    if not path.exists():   # not reached before the time cap
        return []
    with open(path, encoding="utf-8") as f:
        rs = [json.loads(line) for line in f]
    for r in rs:
        if r["method"] == "judge" and not r["answer"].strip():   # the judge passed some blank answers
            r["correct"] = False
    return rs


def drop_crashes(d):
    for name in FILES:
        rs = rows(d / name)
        bad = [r["id"] for r in rs if r.get("error")]
        print(f"{name}: {len(rs)} rows, {len(bad)} crashed {bad}")
        if bad:
            shutil.copy2(d / name, d / f"{name}.before_retry")
            with open(d / name, "w", encoding="utf-8") as f:
                f.writelines(json.dumps(r) + "\n" for r in rs if not r.get("error"))


def summary(d, v2_dir):
    v3 = {r["id"]: r for name in FILES for r in rows(d / name)}
    groups = {}
    for label, name, wanted in (("Practice, decision half", "decide_v2", None),
                                ("Practice, held-out half", "holdout_v2", None),
                                ("Test: FinanceBench", "test_v2", "financebench"),
                                ("Test: SEC figures", "test_v2", "xbrl"),
                                ("Test: correct refusals", "test_v2", "refusal")):
        groups[label] = [r for r in rows(v2_dir / f"{name}.jsonl") if wanted in (None, r["set"])]
    out = ["# Agent v3 against v2", "",
           "Only questions v3 has finished are compared. Same questions, model and laptop; v2's rows are from 23 December 2026. All these questions had been "
           "used and read before v3 was written, so this is not an unseen test. Two runs of the same agent have "
           "differed by 3 of 50.", "",
           "| Question set | v2 | v3 | Wrong to right | Right to wrong |", "| --- | --- | --- | --- | --- |"]
    details, missing = [], []
    for label, old in groups.items():
        both = [(r, v3[r["id"]]) for r in old if r["id"] in v3]
        missing += [r["id"] for r in old if r["id"] not in v3]
        up = [a["id"] for a, b in both if b["correct"] and not a["correct"]]
        down = [a["id"] for a, b in both if a["correct"] and not b["correct"]]
        n = len(both)
        out.append(f"| {label} | {sum(bool(a['correct']) for a, _ in both)}/{n} | "
                   f"{sum(bool(b['correct']) for _, b in both)}/{n} | {len(up)} | {len(down)} |")
        details += [f"- {label}, wrong to right: {', '.join(up) or 'none'}",
                    f"- {label}, right to wrong: {', '.join(down) or 'none'}"]
    blank = [i for i, r in v3.items() if not r["answer"].strip()]
    calcs = [t for r in v3.values() for t in r.get("trace") or [] if t["tool"] == "calculate"]
    rejected = sum("did not come from" in t["result"] for t in calcs)
    out += ["", *details, "",
            f"- Calculations: {len(calcs)}, of which {rejected} were rejected for a number that was never looked up",
            f"- Blank v3 answers, counted as wrong: {', '.join(blank) or 'none'}",
            f"- Still crashed after one retry: {', '.join(i for i, r in v3.items() if r.get('error')) or 'none'}",
            f"- Not finished by v3 ({len(missing)}): {', '.join(missing) or 'none'}"]
    (d / "summary.md").write_text("\n".join(out) + "\n", encoding="utf-8")
    print("\n".join(out))


if __name__ == "__main__":
    if sys.argv[1] == "drop-crashes":
        drop_crashes(Path(sys.argv[2]))
    else:
        summary(Path(sys.argv[2]), Path(sys.argv[3]))
