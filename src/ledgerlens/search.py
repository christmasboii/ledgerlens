"""Hybrid retrieval: BM25 plus optional dense embeddings, fused with reciprocal-rank fusion."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Callable

import numpy as np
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


def load_chunks(path: str | Path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(l) for l in f]


class HybridIndex:
    """`embed` maps a list of texts to an (n, d) array; leave it None for BM25 only.
    Dense vectors can be cached to `vectors_path` (.npy) because embedding a corpus takes minutes."""

    def __init__(self, chunks: list[dict], embed: Callable[[list[str]], np.ndarray] | None = None,
                 vectors_path: str | Path | None = None):
        self.chunks = chunks
        self.bm25 = BM25Okapi([tokenize(c["text"] + " " + c.get("item_title", "")) for c in chunks])
        self.embed = embed
        self.vectors = None
        if embed is not None:
            vp = Path(vectors_path) if vectors_path else None
            if vp and vp.exists():
                self.vectors = np.load(vp)
            else:
                vecs = [embed([c["text"] for c in chunks[i:i + 64]]) for i in range(0, len(chunks), 64)]
                self.vectors = np.vstack(vecs) if vecs else np.zeros((0, 1))
                if vp:
                    np.save(vp, self.vectors)
            self.vectors = self.vectors / (np.linalg.norm(self.vectors, axis=1, keepdims=True) + 1e-9)

    @classmethod
    def from_jsonl(cls, path: str | Path, **kw) -> "HybridIndex":
        return cls(load_chunks(path), **kw)

    def _mask(self, ticker: str | None, fiscal_year: int | None) -> np.ndarray:
        m = np.ones(len(self.chunks), dtype=bool)
        if ticker:
            m &= np.array([c["ticker"] == ticker.upper() for c in self.chunks])
        if fiscal_year:
            m &= np.array([c.get("fiscal_year") == int(fiscal_year) for c in self.chunks])
        return m

    def search(self, query: str, k: int = 5, ticker: str | None = None, fiscal_year: int | None = None,
               rrf_k: int = 60) -> list[dict]:
        mask = self._mask(ticker, fiscal_year)
        if not mask.any():
            return []
        bm = np.asarray(self.bm25.get_scores(tokenize(query)))
        bm[~mask] = -np.inf
        rankings = [np.argsort(-bm)]
        if self.vectors is not None and len(self.vectors):
            q = self.embed([query])[0]
            q = q / (np.linalg.norm(q) + 1e-9)
            dense = self.vectors @ q
            dense[~mask] = -np.inf
            rankings.append(np.argsort(-dense))
        fused: dict[int, float] = {}
        n_ok = int(mask.sum())
        for order in rankings:
            for rank, i in enumerate(order[:max(k * 10, 50)]):
                if rank >= n_ok:
                    break
                fused[int(i)] = fused.get(int(i), 0.0) + 1.0 / (rrf_k + rank + 1)
        best = sorted(fused, key=lambda i: -fused[i])[:k]
        return [{**self.chunks[i], "score": fused[i]} for i in best]


# Backwards-compatible name used by week-0 code and tests.
BM25Index = HybridIndex
