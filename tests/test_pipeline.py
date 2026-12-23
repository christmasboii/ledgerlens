import json
from pathlib import Path

import duckdb
import httpx
import pytest

from ledgerlens import facts
from ledgerlens.chunk import chunk_sections
from ledgerlens.edgar import EdgarClient
from ledgerlens.evals.scoring import numbers_match, parse_number
from ledgerlens.parse import split_items
from ledgerlens.search import BM25Index

FIX = Path(__file__).parent / "fixtures"
HTML = (FIX / "mini_10k.html").read_text()
FACTS = json.loads((FIX / "companyfacts.json").read_text())


def test_split_items_skips_table_of_contents():
    secs = {s.item: s for s in split_items(HTML)}
    assert {"1", "1A", "7", "8"} <= set(secs)
    assert "anvils" in secs["1"].text
    assert "increased 12%" in secs["7"].text


def test_tables_become_markdown_with_negative_numbers():
    item8 = next(s for s in split_items(HTML) if s.item == "8").text
    assert "| Net sales | 1,250 | 1,116 |" in item8
    assert "(12" in item8


def test_chunks_keep_tables_whole_and_carry_metadata():
    chunks = chunk_sections(split_items(HTML), "ACME", "10-K", "2025-12-31", max_words=5)
    table_chunks = [c for c in chunks if c.has_table]
    assert len(table_chunks) == 1 and table_chunks[0].text.count("|") > 10
    assert all(c.ticker == "ACME" and c.period == "2025-12-31" for c in chunks)


def test_bm25_finds_the_mdna_chunk():
    chunks = [c.to_dict() for c in chunk_sections(split_items(HTML), "ACME", "10-K", "2025-12-31")]
    hit = BM25Index(chunks).search("why did net sales increase", k=1)[0]
    assert hit["item"] == "7"


def test_xbrl_annual_value_ignores_quarters():
    con = duckdb.connect()
    assert facts.load(con, "ACME", FACTS) == 5
    assert facts.annual_value(con, "ACME", "Revenues", "2025-12-31") == 1_250_000_000
    assert facts.annual_value(con, "ACME", "Assets", "2025-12-31") == 900_000_000


@pytest.mark.parametrize("text,val", [("$1,250 million", 1.25e9), ("(12)", -12), ("12.5%", 12.5), ("about 3.1 billion", 3.1e9)])
def test_parse_number(text, val):
    assert parse_number(text) == pytest.approx(val)


def test_numbers_match_tolerance():
    assert numbers_match("Revenue was $1.25 billion", "$1,250 million")
    assert not numbers_match("$1.3 billion", "$1,250 million")


def test_edgar_client_needs_user_agent(monkeypatch):
    monkeypatch.delenv("SEC_USER_AGENT", raising=False)
    with pytest.raises(ValueError):
        EdgarClient()


def test_edgar_client_lists_filings_and_caches(tmp_path):
    calls = []
    def handler(req: httpx.Request):
        calls.append(str(req.url))
        assert req.headers["User-Agent"] == "Test test@example.com"
        if req.url.path.endswith("company_tickers.json"):
            return httpx.Response(200, json={"0": {"cik_str": 1234, "ticker": "ACME", "title": "Acme"}})
        if "submissions" in req.url.path:
            return httpx.Response(200, json={"filings": {"recent": {
                "form": ["8-K", "10-K", "10-K"], "accessionNumber": ["a", "0001-25", "0001-24"],
                "filingDate": ["x", "2026-02-10", "2025-02-10"], "reportDate": ["", "2025-12-31", "2024-12-31"],
                "primaryDocument": ["", "acme-2025.htm", "acme-2024.htm"]}}})
        return httpx.Response(200, text=HTML)
    c = EdgarClient(cache_dir=tmp_path, user_agent="Test test@example.com", min_interval=0,
                    transport=httpx.MockTransport(handler))
    fs = c.filings("acme", limit=1)
    assert [f.report_date for f in fs] == ["2025-12-31"]
    assert fs[0].url.endswith("/1234/000125/acme-2025.htm")
    c.document(fs[0]); c.document(fs[0])
    assert sum("acme-2025" in u for u in calls) == 1  # second call served from cache
