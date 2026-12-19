"""XBRL company facts -> DuckDB, so the agent can look up exact reported numbers."""
from __future__ import annotations

import duckdb

SCHEMA = """
CREATE TABLE IF NOT EXISTS facts (
  ticker VARCHAR, cik BIGINT, taxonomy VARCHAR, concept VARCHAR, label VARCHAR, unit VARCHAR,
  value DOUBLE, start_date VARCHAR, end_date VARCHAR, fy INTEGER, fp VARCHAR, form VARCHAR,
  filed VARCHAR, accession VARCHAR
)"""


def flatten(ticker: str, facts_json: dict) -> list[tuple]:
    rows = []
    cik = int(facts_json["cik"])
    for taxonomy, concepts in facts_json.get("facts", {}).items():
        for concept, body in concepts.items():
            for unit, points in body.get("units", {}).items():
                for p in points:
                    rows.append((ticker.upper(), cik, taxonomy, concept, body.get("label"), unit, float(p["val"]),
                                 p.get("start"), p["end"], p.get("fy"), p.get("fp"), p.get("form"),
                                 p.get("filed"), p.get("accn")))
    return rows


def load(con: duckdb.DuckDBPyConnection, ticker: str, facts_json: dict) -> int:
    con.execute(SCHEMA)
    con.execute("DELETE FROM facts WHERE ticker = ?", [ticker.upper()])
    rows = flatten(ticker, facts_json)
    con.executemany("INSERT INTO facts VALUES (" + ",".join("?" * 14) + ")", rows)
    return len(rows)


def annual_value(con: duckdb.DuckDBPyConnection, ticker: str, concept: str, fiscal_year_end: str) -> float | None:
    """Value of a duration concept for the ~12-month period ending on `fiscal_year_end` (YYYY-MM-DD),
    or an instant concept at that date. Returns the latest-filed figure (restatements win)."""
    row = con.execute(
        """SELECT value FROM facts
           WHERE ticker = ? AND concept = ? AND end_date = ?
             AND (start_date IS NULL OR date_diff('day', CAST(start_date AS DATE), CAST(end_date AS DATE)) BETWEEN 350 AND 380)
           ORDER BY filed DESC LIMIT 1""",
        [ticker.upper(), concept, fiscal_year_end]).fetchone()
    return row[0] if row else None
