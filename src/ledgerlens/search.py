"""BM25 baseline retriever over chunks (embeddings and reranking come in week 2)."""
from __future__ import annotations

import json
import re
from pathlib import Path

from rank_bm25 import BM25Okapi

TOKEN = re.compile(r"[a-z0-9]+(?:\.[0-9]+)?")


def _stem(tok: str) -> str:
    """Tiny suffix stripper so 'increased' matches 'increase'; swap for a real stemmer if needed."""
    if len(tok) > 4 and not tok[0].isdigit():
        for suf in ("ing", "ed", "es", "s"):
            if tok.endswith(suf) and len(tok) - len(suf) >= 3:
                tok = tok[: -len(suf)]
                break
        if tok.endswith("e"):
            tok = tok[:-1]
    return tok


def tokenize(text: str) -> list[str]:
    return [_stem(t) for t in TOKEN.findall(text.lower())]


class BM25Index:
    def __init__(self, chunks: list[dict]):
        self.chunks = chunks
        self.bm25 = BM25Okapi([tokenize(c["text"] + " " + c.get("item_title", "")) for c in chunks])

    @classmethod
    def from_jsonl(cls, path: str | Path) -> "BM25Index":
        with open(path, encoding="utf-8") as f:
            return cls([json.loads(l) for l in f])

    def search(self, query: str, k: int = 5, ticker: str | None = None, period_prefix: str | None = None) -> list[dict]:
        scores = self.bm25.get_scores(tokenize(query))
        ranked = sorted(range(len(scores)), key=lambda i: -scores[i])
        out = []
        for i in ranked:
            c = self.chunks[i]
            if ticker and c["ticker"] != ticker.upper():
                continue
            if period_prefix and not c["period"].startswith(period_prefix):
                continue
            out.append({**c, "score": float(scores[i])})
            if len(out) == k:
                break
        return out
