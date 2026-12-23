"""Minimal SEC EDGAR client: ticker -> CIK, filing lists, documents, XBRL company facts.

SEC fair-access rules: identify yourself with a User-Agent ("Name email") and stay
well under 10 requests per second. Every response is cached on disk so reruns are free.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc_nodash}/{doc}"

# company_tickers.json only lists current filers; these left it but their filings are still on EDGAR.
DELISTED_CIKS = {"AES": 874761,    # deregistered December 2026
                 "ATVI": 718877,   # Activision Blizzard, acquired by Microsoft in 2023
                 "SQ": 1512673}    # Block, Inc. (now trades as XYZ)


@dataclass(frozen=True)
class Filing:
    cik: int
    ticker: str
    form: str
    accession: str
    filing_date: str
    report_date: str
    primary_doc: str

    @property
    def url(self) -> str:
        return ARCHIVE_URL.format(cik=self.cik, acc_nodash=self.accession.replace("-", ""), doc=self.primary_doc)

    @property
    def slug(self) -> str:
        return f"{self.ticker}_{self.form.replace('/', '')}_{self.report_date or self.filing_date}"


class EdgarClient:
    def __init__(self, cache_dir: str | Path = "data/cache", user_agent: str | None = None,
                 min_interval: float = 0.2, transport: httpx.BaseTransport | None = None):
        ua = user_agent or os.environ.get("SEC_USER_AGENT")
        if not ua:
            raise ValueError("Set SEC_USER_AGENT (e.g. 'Your Name you@example.com'); SEC rejects anonymous clients.")
        self.cache = Path(cache_dir)
        self.cache.mkdir(parents=True, exist_ok=True)
        self.min_interval = min_interval
        self._last = 0.0
        self.http = httpx.Client(headers={"User-Agent": ua, "Accept-Encoding": "gzip, deflate"},
                                 timeout=30, follow_redirects=True, transport=transport)

    # -- low level -------------------------------------------------------
    def _get(self, url: str, cache_name: str) -> bytes:
        path = self.cache / cache_name
        if path.exists():
            return path.read_bytes()
        wait = self.min_interval - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        for attempt in range(4):
            r = self.http.get(url)
            self._last = time.monotonic()
            if r.status_code in (429, 503):
                time.sleep(2 ** attempt)
                continue
            r.raise_for_status()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(r.content)
            return r.content
        raise RuntimeError(f"Gave up on {url} after retries")

    def _json(self, url: str, cache_name: str) -> dict:
        return json.loads(self._get(url, cache_name))

    # -- public API ------------------------------------------------------
    def cik_for(self, ticker: str) -> int:
        table = self._json(TICKERS_URL, "company_tickers.json")
        for row in table.values():
            if row["ticker"].upper() == ticker.upper():
                return int(row["cik_str"])
        if ticker.upper() in DELISTED_CIKS:
            return DELISTED_CIKS[ticker.upper()]
        raise KeyError(f"Unknown ticker {ticker}")

    def filings(self, ticker: str, forms: tuple[str, ...] = ("10-K",), limit: int = 3) -> list[Filing]:
        cik = self.cik_for(ticker)
        sub = self._json(SUBMISSIONS_URL.format(cik=cik), f"submissions/{cik}.json")
        pages = [sub["filings"]["recent"]]
        older = [f["name"] for f in sub["filings"].get("files", [])]
        out: list[Filing] = []
        while pages:
            block = pages.pop(0)
            for i, form in enumerate(block["form"]):
                if form in forms:
                    out.append(Filing(cik, ticker.upper(), form, block["accessionNumber"][i],
                                      block["filingDate"][i], block["reportDate"][i], block["primaryDocument"][i]))
                    if len(out) >= limit:
                        return out
            if not pages and older:   # busy filers push old 10-Ks out of "recent" into extra pages
                name = older.pop(0)
                pages.append(self._json(f"https://data.sec.gov/submissions/{name}", f"submissions/{name}"))
        return out

    def document(self, filing: Filing) -> str:
        raw = self._get(filing.url, f"docs/{filing.slug}.html")
        return raw.decode("utf-8", errors="replace")

    def company_facts(self, ticker: str) -> dict:
        cik = self.cik_for(ticker)
        return self._json(FACTS_URL.format(cik=cik), f"facts/{cik}.json")
