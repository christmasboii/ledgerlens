"""Tools the agent can call. Every result carries source ids so answers can cite them."""
from __future__ import annotations

import ast
import math
import operator
import re

import duckdb

from . import companies
import copy
import os

from .facts import METRICS, METRICS_V1, fiscal_value
from .search import HybridIndex

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos, ast.Mod: operator.mod}
_FUNCS = {"abs": abs, "round": round, "min": min, "max": max, "sqrt": math.sqrt}


def safe_eval(expr: str) -> float:
    """Arithmetic only: numbers, + - * / ** %, parentheses and a few functions. No names, no attributes."""
    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            if isinstance(node.op, ast.Pow) and abs(ev(node.right)) > 10:
                raise ValueError("exponent too large")
            return _OPS[type(node.op)](ev(node.left), ev(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](ev(node.operand))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCS:
            return _FUNCS[node.func.id](*[ev(a) for a in node.args])
        raise ValueError(f"not allowed: {ast.dump(node)[:60]}")
    if len(expr) > 300:
        raise ValueError("expression too long")
    expr = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", expr)   # drop thousands separators, keep argument commas
    return float(ev(ast.parse(expr.strip(), mode="eval")))


TOOL_SPECS = {
    "search_filings": {
        "type": "function", "function": {
            "name": "search_filings",
            "description": "Search the text of the companies' 10-K annual reports. Returns passages with source ids like [S1].",
            "parameters": {"type": "object", "properties": {
                "query": {"type": "string", "description": "What to look for, in plain words"},
                "ticker": {"type": "string", "description": "Optional company ticker, e.g. AMD"},
                "fiscal_year": {"type": "integer", "description": "Optional fiscal year of the report, e.g. 2022"}},
                "required": ["query"]}}},
    "get_financial_fact": {
        "type": "function", "function": {
            "name": "get_financial_fact",
            "description": "Exact figure the company reported to the SEC (XBRL) for one fiscal year. Metrics: "
                           + ", ".join(METRICS_V1) + ". Values are in USD (EPS in USD per share).",
            "parameters": {"type": "object", "properties": {
                "ticker": {"type": "string"}, "metric": {"type": "string", "enum": list(METRICS_V1)},
                "fiscal_year": {"type": "integer"}},
                "required": ["ticker", "metric", "fiscal_year"]}}},
    "calculate": {
        "type": "function", "function": {
            "name": "calculate",
            "description": "Evaluate an arithmetic expression, e.g. (1250-1116)/1116*100. Use it for every calculation.",
            "parameters": {"type": "object", "properties": {"expression": {"type": "string"}},
                           "required": ["expression"]}}},
}


class Toolbox:
    def __init__(self, index: HybridIndex | None, facts_con: duckdb.DuckDBPyConnection | None,
                 use_facts: bool = True, k: int = 4, max_chars: int = 1200, version: str | None = None):
        self.version = version or os.environ.get("LEDGERLENS_AGENT", "v2")
        self.trace: list[dict] = []
        self.seen: set[float] = set()
        self.index, self.con, self.k, self.max_chars = index, facts_con, k, max_chars
        self.use_facts = use_facts and facts_con is not None
        self.sources: dict[str, dict] = {}   # "S1" -> source record, for citation checks

    def metrics(self) -> list[str]:
        return METRICS_V1 if self.version == "v1" else list(METRICS)   # v2 and v3 share the extended list

    def specs(self) -> list[dict]:
        names = ["search_filings", "calculate"] + (["get_financial_fact"] if self.use_facts else [])
        out = [copy.deepcopy(TOOL_SPECS[n]) for n in names]
        for s in out:
            if s["function"]["name"] == "get_financial_fact" and self.version != "v1":   # v1 keeps the original spec
                fn = s["function"]
                fn["description"] = ("Exact figure the company reported to the SEC (XBRL) for one fiscal year. Metrics: "
                                     + ", ".join(self.metrics()) + ". Values are in USD (EPS in USD per share). "
                                     "Balance-sheet metrics are fiscal-year-end values; ask for fiscal_year - 1 to get "
                                     "the start of the year.")
                fn["parameters"]["properties"]["metric"]["enum"] = self.metrics()
        return out

    # --- v3: number provenance. A calculation may only use numbers that appeared in a tool result,
    # the question, or an earlier calculation (plus a few unit constants). Stops made-up inputs.
    CONSTANTS = {0.0, 0.5, 1.0, 2.0, 3.0, 4.0, 5.0, 10.0, 12.0, 52.0, 100.0, 360.0, 365.0, 1000.0}
    _NUM = re.compile(r"\d[\d,]*(?:\.\d+)?(?:[eE][+-]?\d+)?|\.\d+")

    def note_numbers(self, text: str) -> None:
        for m in self._NUM.finditer(text or ""):
            try:
                self.seen.add(abs(float(m.group(0).replace(",", ""))))
            except ValueError:
                pass

    def unsourced(self, expr: str) -> list[str]:
        bad = []
        for m in self._NUM.finditer(expr):
            x = abs(float(m.group(0).replace(",", "")))
            if x in self.CONSTANTS:
                continue
            ok = any(abs(x - y * s) <= 0.006 * max(abs(x), 1e-12)
                     for y in self.seen for s in (1, 1e-3, 1e-6, 1e-9, 1e3, 1e6, 1e9, 0.01, 100))
            if not ok:
                bad.append(m.group(0))
        return bad

    def _add_source(self, rec: dict) -> str:
        sid = f"S{len(self.sources) + 1}"
        self.sources[sid] = rec
        return sid

    def call(self, name: str, args: dict) -> str:
        n_before = len(self.sources)
        out = self._call(name, args)
        if not out.startswith("error"):
            self.note_numbers(out.split(" (warning:")[0])
        new = [self.sources[f"S{i}"] for i in range(n_before + 1, len(self.sources) + 1)]
        self.trace.append({"tool": name, "args": args, "result": out[:300],
                           "chunk_ids": " ".join(s.get("chunk_id") or "" for s in new)})
        return out

    def _call(self, name: str, args: dict) -> str:
        try:
            if name == "search_filings":
                return self.search_filings(**args)
            if name == "get_financial_fact" and self.use_facts:
                return self.get_financial_fact(**args)
            if name == "calculate":
                expr = str(args.get("expression", ""))
                bad = self.unsourced(expr) if self.version in ("v3", "v4") else []
                if bad and self.version == "v3":
                    return (f"error: {', '.join(bad[:5])} did not come from any tool result or the question. "
                            "Look the figure up with get_financial_fact or search_filings first; never estimate inputs.")
                result = f"{safe_eval(expr):.6g}"
                if bad:   # v4 warns instead of blocking: blocking cost as many right answers as it fixed
                    return (f"{result} (warning: {', '.join(bad[:5])} did not come from any tool result or the "
                            "question; look it up and recalculate if it was estimated)")
                return result
            return f"error: unknown tool {name}"
        except (TypeError, ValueError, KeyError, ZeroDivisionError, SyntaxError, OverflowError) as e:
            return f"error: {e}"

    def search_filings(self, query: str, ticker: str | None = None, fiscal_year: int | None = None) -> str:
        if ticker and ticker.upper() not in companies.scope():
            return f"error: {ticker} is not in the index. Companies: {', '.join(companies.scope())}"
        hits = self.index.search(query, k=self.k, ticker=ticker, fiscal_year=int(fiscal_year) if fiscal_year else None)
        if not hits:
            return "no passages found"
        out = []
        for h in hits:
            sid = self._add_source({"type": "passage", "chunk_id": h["chunk_id"], "doc_id": h.get("doc_id"),
                                    "page": h.get("page"), "ticker": h["ticker"]})
            where = f"page {h['page']}" if h.get("page") is not None else f"Item {h['item']}"
            doc = "10-K"
            if self.version == "v4" and h.get("page") is not None and h.get("doc_id"):
                doc = h["doc_id"]   # FinanceBench PDFs include 10-Qs and earnings releases, not only 10-Ks
            out.append(f"[{sid}] {h['ticker']} FY{h.get('fiscal_year')} {doc}, {where}:\n{h['text'][:self.max_chars]}")
        return "\n\n".join(out)

    def get_financial_fact(self, ticker: str, metric: str, fiscal_year: int) -> str:
        t = ticker.upper()
        if t not in companies.scope():
            return f"error: {ticker} is not in the index"
        if metric not in self.metrics():
            return f"error: unknown metric {metric}; choose from {', '.join(self.metrics())}"
        f = fiscal_value(self.con, t, metric, int(fiscal_year))
        if not f:
            return f"no reported {metric} for {t} FY{fiscal_year}"
        sid = self._add_source({"type": "xbrl", "ticker": t, "metric": metric, "fiscal_year": int(fiscal_year), **f})
        shown = f"{f['value']:,.2f}" if f["unit"] == "USD/shares" else f"{f['value']:,.0f}"   # exact, not rounded
        return (f"[{sid}] {t} {METRICS[metric]['label']} for the fiscal year ended {f['end_date']}: "
                f"{shown} {f['unit']} (XBRL {f['concept']}, filing {f['accession']})")
