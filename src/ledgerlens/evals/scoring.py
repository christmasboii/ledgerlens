"""Answer scoring. Numbers: tolerance check after unit normalisation. Text answers: a local LLM judge."""
from __future__ import annotations

import re

_SCALE = {"thousand": 1e3, "k": 1e3, "million": 1e6, "m": 1e6, "mm": 1e6, "billion": 1e9, "b": 1e9, "bn": 1e9}
_NUM = re.compile(r"(\()?\s*\$?\s*(-?\d[\d,]*(?:\.\d+)?|-?\.\d+)\s*\)?\s*(%|percent|thousand|million|billion|bn|mm|k|m|b)?(?![a-z])",
                  re.IGNORECASE)


def parse_number(text: str) -> float | None:
    """First number in `text`, with $ , ( ) and scale words handled. Percentages stay in percent units."""
    if text is None:
        return None
    m = _NUM.search(str(text).replace("\u2212", "-"))
    if not m:
        return None
    paren, raw, unit = m.group(1), m.group(2), (m.group(3) or "").lower()
    neg = paren is not None and ")" in m.group(0)
    val = float(raw.replace(",", ""))
    if neg:
        val = -abs(val)
    return val * _SCALE.get(unit, 1.0)


def answer_number(text: str) -> float | None:
    """First number in an answer that is not just a year ("... for fiscal year 2023" is not an answer of 2023)."""
    for m in _NUM.finditer(str(text or "").replace("\u2212", "-")):
        if not (re.fullmatch(r"(19|20)\d\d", m.group(2)) and not m.group(3) and "$" not in m.group(0)):
            return parse_number(m.group(0))
    return None


def stated_as_percent(value: float, text: str) -> bool:
    """True if `text` gives `value` with a percent sign, e.g. 54.03 in "the ratio is 54.03%"."""
    return any((m.group(3) or "").lower() in ("%", "percent") and abs(abs(parse_number(m.group(0))) - abs(value)) < 1e-9
               for m in _NUM.finditer(str(text or "").replace("\u2212", "-")))


def numbers_match(pred: str, gold: str, rel_tol: float = 0.01) -> bool:
    p, g = parse_number(pred), parse_number(gold)
    if p is None or g is None:
        return False
    return value_matches(p, g, rel_tol=rel_tol, scale_free=False)


def value_matches(pred: float | None, gold: float, rel_tol: float | None = 0.01, abs_tol: float | None = None,
                  scale_free: bool = True) -> bool:
    """True if pred equals gold within tolerance. With scale_free, '1,577 million' and '1.577 billion' both
    match a gold of 1577 (USD millions): pred is tried divided by 1, 1e3, 1e6 and 1e9."""
    if pred is None or gold is None:
        return False
    scales = (1.0, 1e3, 1e6, 1e9) if scale_free else (1.0,)
    for s in scales:
        p = pred / s
        if abs_tol is not None and abs(p - gold) <= abs_tol:
            return True
        if rel_tol is not None:
            if gold == 0 and abs(p) < 1e-9:
                return True
            if gold != 0 and abs(p - gold) / abs(gold) <= rel_tol:
                return True
    return False


JUDGE_PROMPT = """You grade answers to financial questions. Compare the candidate with the reference.
Mark CORRECT if the candidate states the same facts and numbers as the reference (rounding and wording may differ,
extra correct detail is fine). Mark WRONG if a number or fact differs, it is missing, or the candidate refuses.
Question: {q}
Reference answer: {gold}
Candidate answer: {pred}
Reply with one word: CORRECT or WRONG."""


def judge(llm, question: str, gold: str, pred: str) -> bool:
    r = llm.chat([{"role": "user", "content": JUDGE_PROMPT.format(q=question, gold=gold, pred=pred)}])
    text = re.sub(r"<think>.*?</think>", "", r.content, flags=re.DOTALL).upper()
    return "CORRECT" in text and "WRONG" not in text
