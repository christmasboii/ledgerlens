import duckdb
import httpx
import pytest

from ledgerlens import facts
from ledgerlens.edgar import EdgarClient
from ledgerlens.parse import split_items


def test_item_headings_inside_one_row_tables():
    html = ("<html><body><table><tr><td>Item 1.</td><td>Business</td><td>4</td></tr></table>"
            "<table><tr><td>Item 1. Business</td></tr></table><p>We sell phones.</p>"
            "<table><tr><td>Item 7.</td><td>Management's Discussion</td></tr></table><p>Revenue grew.</p></body></html>")
    secs = {s.item: s for s in split_items(html)}
    assert secs["1"].text == "We sell phones." and secs["1"].title == "Business"
    assert secs["7"].text == "Revenue grew."


def test_delisted_ticker_falls_back_to_known_cik(tmp_path):
    server = httpx.MockTransport(lambda req: httpx.Response(200, json={}))
    client = EdgarClient(cache_dir=tmp_path, user_agent="Test test@example.com", min_interval=0, transport=server)
    assert client.cik_for("aes") == 874761
    with pytest.raises(KeyError):
        client.cik_for("NOPE")


def test_revenue_is_the_total_when_a_part_is_tagged_too():
    def point(v):
        return {"units": {"USD": [{"val": v, "start": "2023-05-29", "end": "2024-05-26", "fy": 2024, "fp": "FY",
                                   "form": "10-K", "filed": "2024-06-26", "accn": "a"}]}}
    con = duckdb.connect()
    facts.load(con, "GIS", {"cik": 1, "facts": {"us-gaap": {
        "Revenues": point(2038), "RevenueFromContractWithCustomerExcludingAssessedTax": point(19857)}}})
    assert facts.fiscal_value(con, "GIS", "revenue", 2024)["value"] == 19857
