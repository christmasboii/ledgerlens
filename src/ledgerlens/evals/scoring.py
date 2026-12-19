"""Answer scoring. Numbers: relative tolerance after unit normalisation. Text: LLM judge (week 2)."""
from __future__ import annotations

import re

_SCALE = {"thousand": 1e3, "k": 1e3, "million": 1e6, "m": 1e6, "mm": 1e6, "billion": 1e9, "b": 1e9, "bn": 1e9}
_NUM = re.compile(r"(\()?\s*\$?\s*(-?\d[\d,]*(?:\.\d+)?|-?\.\d+)\s*\)?\s*(%|percent|thousand|million|billion|bn|mm|k|m|b)?(?![a-z])",
                  re.IGNORECASE)


def parse_number(text: str) -> float | None:
    """First number in `text`, with $ , ( ) and scale words handled. Percentages stay in percent units."""
    m = _NUM.search(text.replace("\u2212", "-"))
    if not m:
        return None
    paren, raw, unit = m.group(1), m.group(2), (m.group(3) or "").lower()
    neg = paren is not None and ")" in m.group(0)
    val = float(raw.replace(",", ""))
    if neg:
        val = -abs(val)
    return val * _SCALE.get(unit, 1.0)


def numbers_match(pred: str, gold: str, rel_tol: float = 0.01) -> bool:
    p, g = parse_number(pred), parse_number(gold)
    if p is None or g is None:
        return False
    if g == 0:
        return abs(p) < 1e-9
    return abs(p - g) / abs(g) <= rel_tol
