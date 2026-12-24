"""Summarise the fresh-set run (docs/fresh_test.md): scores per system and set, the paired v2 against v4
comparison with an exact McNemar test, and the pre-registered decision. Usage:
    python scripts/fresh_results.py runs/fresh [--drop-crashes]"""
from __future__ import annotations

import json
import sys
from math import comb
from pathlib import Path

FILES = {"closed": "baselines.jsonl", "rag": "baselines.jsonl", "agent v2": "agent_v2.jsonl", "agent v4": "agent_v4.jsonl"}
SETS = {"finqa": "FinQA on EDGAR 10-Ks", "financebench_unused": "Unused FinanceBench"}


def load(d: Path, name: str, system: str) -> dict[str, dict]:
    p = d / name
    want = "agent" if system.startswith("agent") else system
    return {r["id"]: r for r in map(json.loads, open(p, encoding="utf-8")) if r["system"] == want} if p.exists() else {}


def mcnemar_one_sided(b: int, c: int) -> float:
    """P(at least c wins for v4 out of b + c discordant pairs) if both versions were equally good."""
    n = b + c
    return sum(comb(n, k) for k in range(c, n + 1)) / 2 ** n if n else 1.0


def drop_crashes(d: Path) -> None:
    for name in set(FILES.values()) | {"refusals_v4.jsonl"}:
        p = d / name
        if p.exists():
            rows = [r for r in map(json.loads, open(p, encoding="utf-8"))]
            keep = [r for r in rows if not r.get("error")]
            p.write_text("".join(json.dumps(r) + "\n" for r in keep), encoding="utf-8")
            print(f"{name}: {len(rows) - len(keep)} crashed rows dropped for one retry")


def is_blank(r: dict) -> bool:
    # The method says 'blank' only on judged questions, so look at the answer itself. Crashes are counted apart.
    return not r.get('error') and not str(r.get('answer') or '').strip()


def main(d: Path) -> str:
    res = {s: load(d, f, s) for s, f in FILES.items()}
    lines = ["| System | " + " | ".join(SETS.values()) + " |", "|---" * (len(SETS) + 1) + "|"]
    for s, rows in res.items():
        cells = []
        for st in SETS:
            rs = [r for r in rows.values() if r["set"] == st and r["correct"] is not None]
            k = sum(r["correct"] for r in rs)
            cells.append(f"{k / len(rs):.0%} ({k}/{len(rs)})" if rs else "")
        lines.append(f"| {s} | " + " | ".join(cells) + " |")
    out = ["# Fresh test results", "", *lines, ""]
    v2, v4 = res["agent v2"], res["agent v4"]
    for st, title in SETS.items():
        ids = sorted(i for i in v2 if i in v4 and v2[i]["set"] == st)
        b = [i for i in ids if v2[i]["correct"] and not v4[i]["correct"]]
        c = [i for i in ids if v4[i]["correct"] and not v2[i]["correct"]]
        out += [f"## {title}: v2 against v4 on the same {len(ids)} questions", "",
                f"- v2 right, v4 wrong: {len(b)} {' '.join(b)}", f"- v4 right, v2 wrong: {len(c)} {' '.join(c)}",
                f"- one-sided exact McNemar p = {mcnemar_one_sided(len(b), len(c)):.3f}",
                f"- crashes: v2 {sum(bool(v2[i].get('error')) for i in ids)}, v4 {sum(bool(v4[i].get('error')) for i in ids)}",
                f"- blank answers: v2 {sum(is_blank(v2[i]) for i in ids)}, "
                f"v4 {sum(is_blank(v4[i]) for i in ids)}", ""]
    ref = load(d, "refusals_v4.jsonl", "agent")
    fq = [i for i in v2 if i in v4 and v2[i]["set"] == "finqa"]
    gain = sum(v4[i]["correct"] for i in fq) - sum(v2[i]["correct"] for i in fq)
    fb = [i for i in v2 if i in v4 and v2[i]["set"] == "financebench_unused"]
    fb_drop = sum(v2[i]["correct"] for i in fb) - sum(v4[i]["correct"] for i in fb)
    ref_ok = sum(r["correct"] for r in ref.values())
    complete = len(fq) > 0 and len(ref) == 20
    adopt = complete and gain > 0 and ref_ok >= 19 and fb_drop <= 2
    out += ["## Pre-registered decision", "",
            f"- FinQA: v4 minus v2 = {gain:+d}; unused FinanceBench: v2 minus v4 = {fb_drop:+d}; "
            f"v4 refusals {ref_ok}/{len(ref)}",
            f"- {'ADOPT v4 as the default' if adopt else 'KEEP v2 as the default'}"
            + ("" if complete else " (run incomplete)"), ""]
    text = "\n".join(out)
    (d / "summary.md").write_text(text, encoding="utf-8")
    return text


if __name__ == "__main__":
    d = Path(sys.argv[1])
    if "--drop-crashes" in sys.argv:
        drop_crashes(d)
    else:
        print(main(d))
