"""XBRL company facts -> DuckDB, so the agent can look up exact reported numbers."""
from __future__ import annotations

import duckdb

SCHEMA = """
CREATE TABLE IF NOT EXISTS facts (
  ticker VARCHAR, cik BIGINT, taxonomy VARCHAR, concept VARCHAR, label VARCHAR, unit VARCHAR,
  value DOUBLE, start_date VARCHAR, end_date VARCHAR, fy INTEGER, fp VARCHAR, form VARCHAR,
  filed VARCHAR, accession VARCHAR
)"""
COLUMN_TYPES = ["VARCHAR", "BIGINT", "VARCHAR", "VARCHAR", "VARCHAR", "VARCHAR", "DOUBLE", "VARCHAR", "VARCHAR",
                "INTEGER", "VARCHAR", "VARCHAR", "VARCHAR", "VARCHAR"]   # same order as SCHEMA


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
    if rows:  # one bulk insert: row-by-row executemany takes over a minute per company in DuckDB
        con.execute("INSERT INTO facts SELECT " + ", ".join(f"unnest(?::{t}[])" for t in COLUMN_TYPES),
                    [list(col) for col in zip(*rows)])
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


# Metric -> XBRL concepts to try, in order (companies tag the same line item differently).
METRICS: dict[str, dict] = {
    "revenue": {"label": "total revenue", "unit": "USD", "largest": True, "concepts": [
        "Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet",
        "RevenuesNetOfInterestExpense", "RevenueFromContractWithCustomerIncludingAssessedTax"]},
    "net_income": {"label": "net income attributable to the company", "unit": "USD", "concepts": ["NetIncomeLoss"]},
    "operating_income": {"label": "operating income", "unit": "USD", "concepts": ["OperatingIncomeLoss"]},
    "gross_profit": {"label": "gross profit", "unit": "USD", "concepts": ["GrossProfit"]},
    "rnd": {"label": "research and development expense", "unit": "USD", "concepts": [
        "ResearchAndDevelopmentExpense", "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost"]},
    "operating_cash_flow": {"label": "net cash provided by operating activities", "unit": "USD", "concepts": [
        "NetCashProvidedByUsedInOperatingActivities"]},
    "capex": {"label": "capital expenditure (purchases of property, plant and equipment)", "unit": "USD", "concepts": [
        "PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"]},
    "total_assets": {"label": "total assets at fiscal year end", "unit": "USD", "concepts": ["Assets"]},
    "total_liabilities": {"label": "total liabilities at fiscal year end", "unit": "USD", "concepts": ["Liabilities"]},
    "cash": {"label": "cash and cash equivalents at fiscal year end", "unit": "USD", "concepts": [
        "CashAndCashEquivalentsAtCarryingValue"]},
    "long_term_debt": {"label": "long-term debt, non-current portion, at fiscal year end", "unit": "USD", "concepts": [
        "LongTermDebtNoncurrent"]},
    "eps_diluted": {"label": "diluted earnings per share", "unit": "USD/shares", "concepts": ["EarningsPerShareDiluted"]},
    # --- v2: statement line items needed for standard ratios (added after the first evaluation) ---
    "cost_of_revenue": {"label": "cost of revenue / cost of goods sold", "unit": "USD", "concepts": [
        "CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold", "CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization"]},
    "current_assets": {"label": "total current assets at fiscal year end", "unit": "USD", "concepts": ["AssetsCurrent"]},
    "current_liabilities": {"label": "total current liabilities at fiscal year end", "unit": "USD", "concepts": ["LiabilitiesCurrent"]},
    "inventory": {"label": "inventories, net, at fiscal year end", "unit": "USD", "concepts": ["InventoryNet", "InventoryFinishedGoodsNetOfReserves"]},
    "accounts_receivable": {"label": "accounts receivable, net, current, at fiscal year end", "unit": "USD", "concepts": [
        "AccountsReceivableNetCurrent", "ReceivablesNetCurrent", "AccountsNotesAndLoansReceivableNetCurrent"]},
    "accounts_payable": {"label": "accounts payable, current, at fiscal year end", "unit": "USD", "concepts": [
        "AccountsPayableCurrent", "AccountsPayableTradeCurrent", "AccountsPayableAndAccruedLiabilitiesCurrent"]},
    "short_term_investments": {"label": "short-term investments / marketable securities, current", "unit": "USD", "concepts": [
        "ShortTermInvestments", "MarketableSecuritiesCurrent", "AvailableForSaleSecuritiesDebtSecuritiesCurrent"]},
    "prepaid_expenses": {"label": "prepaid expenses (and other current assets) at fiscal year end", "unit": "USD", "concepts": [
        "PrepaidExpenseCurrent", "PrepaidExpenseAndOtherAssetsCurrent"]},
    "ppe_net": {"label": "property, plant and equipment, net, at fiscal year end", "unit": "USD", "concepts": [
        "PropertyPlantAndEquipmentNet", "PropertyPlantAndEquipmentAndFinanceLeaseRightOfUseAssetAfterAccumulatedDepreciationAndAmortization"]},
    "total_equity": {"label": "total stockholders' equity at fiscal year end", "unit": "USD", "concepts": [
        "StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"]},
    "debt_current": {"label": "current portion of long-term debt / short-term debt", "unit": "USD", "concepts": [
        "LongTermDebtCurrent", "DebtCurrent", "LongTermDebtAndCapitalLeaseObligationsCurrent"]},
    "pretax_income": {"label": "income before income taxes", "unit": "USD", "concepts": [
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments"]},
    "income_tax_expense": {"label": "income tax expense (benefit)", "unit": "USD", "concepts": ["IncomeTaxExpenseBenefit"]},
    "depreciation_amortization": {"label": "depreciation and amortization (cash flow statement)", "unit": "USD", "concepts": [
        "DepreciationDepletionAndAmortization", "DepreciationAmortizationAndAccretionNet", "DepreciationAndAmortization"]},
    "interest_expense": {"label": "interest expense", "unit": "USD", "concepts": ["InterestExpense", "InterestExpenseNonoperating"]},
    "dividends_paid": {"label": "cash dividends paid", "unit": "USD", "concepts": ["PaymentsOfDividends", "PaymentsOfDividendsCommonStock"]},
}


def fiscal_year_of(end_date: str) -> int:
    """Fiscal year named by a period ending on `end_date` (YYYY-MM-DD): its calendar year, except that a
    52/53-week year ending in the first week of January belongs to the year before (Johnson & Johnson's
    fiscal 2021 ended on 2 January 2022)."""
    from datetime import date, timedelta
    return (date.fromisoformat(end_date[:10]) - timedelta(days=7)).year


def fiscal_value(con: duckdb.DuckDBPyConnection, ticker: str, metric: str, fiscal_year: int) -> dict | None:
    """Value of `metric` for fiscal year `fiscal_year` (see fiscal_year_of), as first
    reported in a 10-K (so it matches that year's filing text, not a later restatement).

    Duration metrics need a ~12-month period; balance-sheet metrics are instants. Returns
    {"value", "concept", "end_date", "accession", "filed", "unit"} or None."""
    spec = METRICS[metric]
    found = []
    for concept in spec["concepts"]:
        row = con.execute(
            """SELECT value, concept, end_date, accession, filed, unit FROM facts
               WHERE ticker = ? AND concept = ? AND unit = ? AND form LIKE '10-K%'
                 AND year(CAST(end_date AS DATE) - INTERVAL 7 DAY) = ?
                 AND (start_date IS NULL OR date_diff('day', CAST(start_date AS DATE), CAST(end_date AS DATE)) BETWEEN 350 AND 380)
               ORDER BY end_date DESC, filed ASC LIMIT 1""",
            [ticker.upper(), concept, spec["unit"], fiscal_year]).fetchone()
        if row:
            found.append(dict(zip(["value", "concept", "end_date", "accession", "filed", "unit"], row)))
            if not spec.get("largest"):
                break
    # Revenue: some filers also tag a part of it (General Mills' joint ventures as "Revenues", American Express'
    # fee income as contract revenue), so the company total is the largest of the candidates.
    return max(found, key=lambda f: f["value"]) if found else None


def comparative_value(con: duckdb.DuckDBPyConnection, ticker: str, metric: str, current: dict) -> float | None:
    """Prior-year value of `metric` as shown in the same 10-K as `current` (a fiscal_value result), so a
    restated prior year is compared on the same basis as the current year. Annual (duration) metrics only."""
    spec = METRICS[metric]
    for concepts in ([current["concept"]], spec["concepts"]):   # same tag first, then the metric's other tags
        row = con.execute(
            """SELECT max(value) FROM facts
               WHERE ticker = ? AND accession = ? AND unit = ? AND list_contains(?, concept)
                 AND year(CAST(end_date AS DATE)) = year(CAST(? AS DATE)) - 1
                 AND date_diff('day', CAST(start_date AS DATE), CAST(end_date AS DATE)) BETWEEN 350 AND 380""",
            [ticker.upper(), current["accession"], spec["unit"], concepts, current["end_date"]]).fetchone()
        if row[0] is not None:
            return row[0]
    return None


# The first evaluation's agent (v1) could look up only these.
METRICS_V1 = ["revenue", "net_income", "operating_income", "gross_profit", "rnd", "operating_cash_flow", "capex",
              "total_assets", "total_liabilities", "cash", "long_term_debt", "eps_diluted"]
