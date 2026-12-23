"""Run a system over a question set, score each answer, append to a results file (resumable)."""
from __future__ import annotations

import json
import re
import time
from collections import defaultdict
from pathlib import Path

from ..agent import Answer, run_agent, run_closed_book, run_plain_rag
from ..evals.scoring import answer_number, judge, stated_as_percent, value_matches
from ..tools import Toolbox

SYSTEMS = ("closed", "rag", "agent_text", "agent")
_REFUSE_TEXT = re.compile(r"\b(cannot|can't|unable|not able|do not have|don't have|not (?:in|available|listed|provide)|"
                          r"no information|refus|investment advice|outside (?:my|the) scope)\b", re.IGNORECASE)
# Clear declines the first version of the marker missed. Only looked for in the answer's first sentence.
_DECLINE = re.compile(
    r"\b(?:(?:is|are) not (?:among|one of) the companies|(?:do|does) not (?:contain|include|have)|"
    r"(?:has|have) not (?:yet )?(?:reported|occurred)|did not report|not yet (?:available|reported)|"
    r"not (?:directly |explicitly |specifically )?(?:provided|stated|specified|disclosed)|"
    r"(?:cannot|can't|unable to|not able to) (?:provide|predict|give|recommend|advise|answer|determine))\b", re.IGNORECASE)


def declined(a: Answer) -> bool:
    """The answer says it won't or can't answer, and gives no value."""
    if a.value is not None:
        return False
    first = re.split(r"(?<=[.!?])\s+(?=[A-Z])|\n", a.answer.strip(), maxsplit=1)[0]
    return bool(_DECLINE.search(first.replace("\u2019", "'")))


def answer(system: str, llm, index, con, question: str) -> Answer:
    if system == "closed":
        return run_closed_book(llm, question)
    if system == "rag":
        return run_plain_rag(llm, index, question)
    if system in ("agent", "agent_text"):
        return run_agent(llm, Toolbox(index, con, use_facts=(system == "agent")), question)
    raise ValueError(system)


def a_version(system: str) -> str | None:
    import os
    return os.environ.get("LEDGERLENS_AGENT", "v2") if system.startswith("agent") else None


def evidence_retrieved(q: dict, a: Answer) -> bool | None:
    """FinanceBench only: did any search call return one of the gold evidence pages?"""
    if not q.get("evidence_pages") or not a.trace:
        return None
    marks = [f"{q['doc_name']}-p{p}-" for p in q["evidence_pages"]]
    return any(any(m in t.get("chunk_ids", "") for m in marks) for t in a.trace)


def citation_ok(q: dict, a: Answer) -> bool:
    for s in a.sources.values():
        if q["set"] == "financebench":
            if s.get("type") == "passage" and s.get("doc_id") == q.get("doc_name") and s.get("page") in q.get("evidence_pages", []):
                return True
        elif s.get("ticker") == q.get("ticker"):
            if s.get("type") == "xbrl" and s.get("fiscal_year") in (q.get("fiscal_year"), (q.get("fiscal_year") or 0) - 1):
                return True
            if s.get("type") == "passage":
                return True
    return False


def score(q: dict, a: Answer, judge_llm=None) -> dict:
    refused = a.refused or (len(a.answer) < 400 and bool(_REFUSE_TEXT.search(a.answer)) and a.value is None)
    if q.get("scoring") != "judge":   # judge-marked answers may rightly say "the 10-K does not include ..."
        refused = refused or declined(a)
    if q.get("must_refuse"):
        return {"correct": refused, "refused": refused, "method": "refusal"}
    if refused:
        return {"correct": False, "refused": True, "method": "refused"}
    if q.get("gold_value") is not None and q.get("scoring", "numeric") == "numeric":
        tol = dict(rel_tol=q.get("tol_rel"), abs_tol=q.get("tol_abs"))
        pct = q.get("gold_unit") == "percent" or "%" in str(q.get("gold_text", ""))
        v = a.value if a.value is not None else answer_number(a.answer)
        ok = value_matches(v, q["gold_value"], **tol)
        # "65.4%" and "0.654" are the same answer, whichever way round the gold is written
        if not ok and v is not None:
            if pct:
                ok = value_matches(v * 100, q["gold_value"], **tol)
            elif stated_as_percent(v, a.answer):
                ok = value_matches(v / 100, q["gold_value"], scale_free=False, **tol)
        return {"correct": ok, "refused": False, "method": "numeric"}
    if not a.answer.strip():   # the judge has passed blank answers, so it is not asked
        return {"correct": False, "refused": False, "method": "blank"}
    if judge_llm is None:
        return {"correct": None, "refused": False, "method": "judge-missing"}
    return {"correct": judge(judge_llm, q["question"], q.get("gold_text", ""), a.answer), "refused": False,
            "method": "judge"}


def run(system: str, questions: list[dict], llm, index, con, out_path: str | Path, judge_llm=None,
        limit: int | None = None, log=print) -> list[dict]:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    done = set()
    if out_path.exists():
        done = {(r["system"], r["id"]) for r in map(json.loads, open(out_path, encoding="utf-8"))}
    todo = [q for q in questions if (system, q["id"]) not in done][:limit]
    rows = []
    with open(out_path, "a", encoding="utf-8") as f:
        for i, q in enumerate(todo, 1):
            t0 = time.perf_counter()
            try:
                a = answer(system, llm, index, con, q["question"])
                err = None
            except Exception as e:  # keep going; a crashed question counts as wrong
                a, err = Answer(answer=f"error: {e}"), repr(e)
            s = score(q, a, judge_llm or llm)
            row = {"system": system, "id": q["id"], "set": q["set"], "kind": q.get("kind"), **s,
                   "citation_ok": citation_ok(q, a), "seconds": round(time.perf_counter() - t0, 2),
                   "steps": a.steps, "tokens": a.prompt_tokens + a.completion_tokens,
                   "answer": a.answer[:500], "value": a.value, "gold": q.get("gold_value", q.get("gold_text")),
                   "error": err, "agent_version": a_version(system), "trace": a.trace,
                   "evidence_retrieved": evidence_retrieved(q, a)}
            f.write(json.dumps(row) + "\n")
            f.flush()
            rows.append(row)
            log(f"[{system} {i}/{len(todo)}] {q['id']}: {'OK ' if s['correct'] else 'BAD'} {row['seconds']}s")
    return rows


def rescore(results_path: str | Path, questions: list[dict], out_path: str | Path) -> dict:
    """Re-mark saved answers with the current rules, without calling a model. Judge verdicts are kept as
    saved, except that a blank answer is always wrong."""
    qs = {q["id"]: q for q in questions}
    rows, changes, skipped = [], defaultdict(list), []
    for r in map(json.loads, open(results_path, encoding="utf-8")):
        q = qs[r["id"]]
        if not r.get("error"):   # a crashed question stays wrong
            if q.get("scoring") == "judge":
                if not r["answer"].strip() and not r["refused"]:
                    if r["correct"]:
                        changes[r["system"]].append((r["id"], True, False, False, False))
                    r = {**r, "correct": False, "method": "blank"}
                elif r["correct"] is None:
                    skipped.append((r["system"], r["id"]))
            else:
                # The saved row keeps the outcome, not the model's own refused flag, so a saved refusal stays one.
                new = score(q, Answer(answer=r["answer"], value=r["value"], refused=r["refused"]))
                if new["correct"] != r["correct"] or new["refused"] != r["refused"]:
                    changes[r["system"]].append((r["id"], r["correct"], new["correct"], r["refused"], new["refused"]))
                r = {**r, **new}
        rows.append(r)
    with open(out_path, "w", encoding="utf-8") as f:
        f.writelines(json.dumps(r) + "\n" for r in rows)
    return {"rows": len(rows), "changes": dict(changes), "judge_needed": skipped}


def summarize(results_path: str | Path) -> str:
    rows = [json.loads(l) for l in open(results_path, encoding="utf-8")]
    by = defaultdict(list)
    for r in rows:
        by[(r["system"], r["set"])].append(r)
    sets = ["xbrl", "financebench", "refusal"]
    systems = [s for s in SYSTEMS if any(k[0] == s for k in by)]
    names = {"closed": "Model alone", "rag": "Plain search-and-answer", "agent_text": "Agent, text search only",
             "agent": "Agent with SEC figures (LedgerLens)"}
    head = "| System | SEC-figure questions | FinanceBench | Correct refusals | Wrong refusals on answerable | Answers with a valid citation | Median seconds |"
    lines = [head, "|" + " --- |" * 7]
    for s in systems:
        cells = [names[s]]
        for st in sets:
            rs = [r for r in by.get((s, st), []) if r["correct"] is not None]
            cells.append(f"{sum(r['correct'] for r in rs) / len(rs):.0%} ({sum(r['correct'] for r in rs)}/{len(rs)})" if rs else "")
        ans = [r for st in ("xbrl", "financebench") for r in by.get((s, st), [])]
        cells.append(f"{sum(r['refused'] for r in ans) / len(ans):.0%}" if ans else "")
        cited = [r for r in ans if r["correct"]]
        cells.append(f"{sum(r['citation_ok'] for r in cited) / len(cited):.0%} of correct" if cited else "")
        secs = sorted(r["seconds"] for st in sets for r in by.get((s, st), []))
        cells.append(f"{secs[len(secs) // 2]:.1f}" if secs else "")
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)
