"""Offline check, no model: replay saved agent traces through v3's calculator rule and count what it would reject.

    python scripts/replay_v3.py runs/compare/out/test_v2.jsonl data
    python scripts/replay_v3.py runs/compare/out/holdout_v2.jsonl data_dev --questions data_dev/dev_questions.jsonl

Shows which v2 calculations v3 would have blocked. It cannot show whether the agent would then recover.
Traces keep only 300 characters of each result, so search passages are rebuilt from their chunk ids.
"""
import argparse
import json
from collections import Counter
from pathlib import Path

from ledgerlens.tools import Toolbox

p = argparse.ArgumentParser()
p.add_argument("results", type=Path)
p.add_argument("data", type=Path)
p.add_argument("--questions", type=Path)
p.add_argument("--verbose", action="store_true")
a = p.parse_args()


def rows(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f]


chunks = {c["chunk_id"]: c for c in rows(a.data / "chunks.jsonl")}
questions = {q["id"]: q["question"] for q in rows(a.questions or a.data / "questions.jsonl")}
n_calc = n_bad = 0
answers = Counter()   # (set, blocked, correct) -> answers that used the calculator
for r in rows(a.results):
    tb = Toolbox(None, None, version="v3")
    tb.note_numbers(questions[r["id"]])
    calcs, blocked = 0, []
    for t in r.get("trace") or []:
        if t["tool"] == "calculate":
            calcs += 1
            expr = str(t["args"].get("expression", ""))
            bad = tb.unsourced(expr)
            if bad:
                blocked.append((expr, bad))
                continue   # v3 returns an error, so this result never becomes a known number
        if t["result"].startswith("error"):
            continue
        tb.note_numbers(t["result"])
        for cid in t["chunk_ids"].split():
            tb.note_numbers(chunks[cid]["text"][:tb.max_chars])
    n_calc, n_bad = n_calc + calcs, n_bad + len(blocked)
    if calcs:
        answers[(r["set"], bool(blocked), bool(r["correct"]))] += 1
    if blocked and a.verbose:
        print(r["id"], "right" if r["correct"] else "WRONG", blocked)
print(f"{a.results}: {n_calc} calculations, {n_bad} would be rejected")
for s in sorted({k[0] for k in answers}):
    print(f"  {s}: with a rejection {answers[(s, True, False)]} wrong / {answers[(s, True, True)]} right; "
          f"no rejection {answers[(s, False, False)]} wrong / {answers[(s, False, True)]} right")
