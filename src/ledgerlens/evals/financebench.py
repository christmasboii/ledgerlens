"""Loader for FinanceBench's open-source questions (https://github.com/patronus-ai/financebench).

Clone the repo into data/financebench, then:
    from ledgerlens.evals.financebench import load_questions
    qs = load_questions("data/financebench/data/financebench_open_source.jsonl")
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


@dataclass
class FBQuestion:
    id: str
    company: str
    doc_name: str
    question: str
    answer: str
    evidence: list[str]
    evidence_pages: list[int]


def load_questions(path: str | Path) -> list[FBQuestion]:
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            ev = r.get("evidence") or []
            out.append(FBQuestion(
                id=r.get("financebench_id", ""), company=r.get("company", ""), doc_name=r.get("doc_name", ""),
                question=r["question"], answer=r["answer"],
                evidence=[e.get("evidence_text", "") for e in ev],
                evidence_pages=[e.get("evidence_page_num", -1) for e in ev]))
    return out
