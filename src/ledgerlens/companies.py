"""The 15 companies in scope: the ones with the most FinanceBench 10-K questions."""
from __future__ import annotations

import os

# ticker -> (name used in questions, FinanceBench company name)
COMPANIES: dict[str, tuple[str, str]] = {
    "AMD": ("AMD", "AMD"),
    "BA": ("Boeing", "Boeing"),
    "AXP": ("American Express", "American Express"),
    "PEP": ("PepsiCo", "PepsiCo"),
    "MMM": ("3M", "3M"),
    "ADBE": ("Adobe", "Adobe"),
    "AMCR": ("Amcor", "Amcor"),
    "BBY": ("Best Buy", "Best Buy"),
    "VZ": ("Verizon", "Verizon"),
    "GLW": ("Corning", "Corning"),
    "CVS": ("CVS Health", "CVS Health"),
    "GIS": ("General Mills", "General Mills"),
    "NKE": ("Nike", "Nike"),
    "AES": ("AES", "AES Corporation"),
    "AMZN": ("Amazon", "Amazon"),
}

# Development-only companies: their FinanceBench questions form the practice set used to choose changes,
# so the 50 test questions are never looked at while tuning. Text search only (no XBRL facts fetched).
DEV_COMPANIES: dict[str, tuple[str, str]] = {
    "AWK": ("American Water Works", "American Water Works"),
    "SQ": ("Block", "Block"),
    "KO": ("Coca-Cola", "Coca-Cola"),
    "JNJ": ("Johnson & Johnson", "Johnson & Johnson"),
    "LMT": ("Lockheed Martin", "Lockheed Martin"),
    "MGM": ("MGM Resorts", "MGM Resorts"),
    "PFE": ("Pfizer", "Pfizer"),
    "WMT": ("Walmart", "Walmart"),
    "ATVI": ("Activision Blizzard", "Activision Blizzard"),
    "MSFT": ("Microsoft", "Microsoft"),
    "NFLX": ("Netflix", "Netflix"),
    "ULTA": ("Ulta Beauty", "Ulta Beauty"),
    "COST": ("Costco", "Costco"),
    "JPM": ("JPMorgan", "JPMorgan"),
    "KHC": ("Kraft Heinz", "Kraft Heinz"),
    "PYPL": ("Paypal", "Paypal"),
}


def scope() -> dict[str, tuple[str, str]]:
    """Companies the agent may answer about. LEDGERLENS_SCOPE=dev adds the development-only companies."""
    if os.environ.get("LEDGERLENS_SCOPE", "").lower() == "dev":
        return {**COMPANIES, **DEV_COMPANIES}
    return COMPANIES


FB_TO_TICKER = {fb: t for t, (_, fb) in COMPANIES.items()}
FB_TO_TICKER_ALL = {fb: t for t, (_, fb) in {**COMPANIES, **DEV_COMPANIES}.items()}


def name(ticker: str) -> str:
    return {**COMPANIES, **DEV_COMPANIES}[ticker.upper()][0]
