"""ledgerlens fetch | index | search  (week 1 commands; `ask` arrives with the agent in week 3)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import duckdb

from . import facts as facts_mod
from .chunk import chunk_sections
from .edgar import EdgarClient
from .parse import split_items
from .search import BM25Index


def cmd_fetch(a):
    client = EdgarClient(cache_dir=a.data / "cache")
    con = duckdb.connect(str(a.data / "facts.duckdb"))
    out = a.data / "chunks.jsonl"
    n_chunks = 0
    with open(out, "a", encoding="utf-8") as f:
        for ticker in a.tickers:
            for filing in client.filings(ticker, tuple(a.forms), limit=a.limit):
                secs = split_items(client.document(filing))
                chunks = chunk_sections(secs, filing.ticker, filing.form, filing.report_date)
                for c in chunks:
                    f.write(json.dumps(c.to_dict()) + "\n")
                n_chunks += len(chunks)
                print(f"{filing.slug}: {len(secs)} sections, {len(chunks)} chunks")
            n = facts_mod.load(con, ticker, client.company_facts(ticker))
            print(f"{ticker}: {n} XBRL facts")
    print(f"wrote {n_chunks} chunks to {out}")


def cmd_search(a):
    idx = BM25Index.from_jsonl(a.data / "chunks.jsonl")
    for hit in idx.search(a.query, k=a.k, ticker=a.ticker):
        print(f"[{hit['score']:.1f}] {hit['ticker']} {hit['form']} {hit['period']} Item {hit['item']}: "
              f"{hit['text'][:200].replace(chr(10), ' ')}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="ledgerlens")
    p.add_argument("--data", type=Path, default=Path("data"))
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch", help="download filings + XBRL facts, parse and chunk")
    f.add_argument("tickers", nargs="+")
    f.add_argument("--forms", nargs="+", default=["10-K"])
    f.add_argument("--limit", type=int, default=2)
    f.set_defaults(fn=cmd_fetch)
    s = sub.add_parser("search", help="BM25 search over fetched chunks")
    s.add_argument("query")
    s.add_argument("--ticker")
    s.add_argument("-k", type=int, default=5)
    s.set_defaults(fn=cmd_search)
    a = p.parse_args(argv)
    a.data.mkdir(parents=True, exist_ok=True)
    a.fn(a)


if __name__ == "__main__":
    main()
