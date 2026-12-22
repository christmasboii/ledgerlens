"""The 15 companies in scope: the ones with the most FinanceBench 10-K questions."""
from __future__ import annotations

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

FB_TO_TICKER = {fb: t for t, (_, fb) in COMPANIES.items()}


def name(ticker: str) -> str:
    return COMPANIES[ticker.upper()][0]
