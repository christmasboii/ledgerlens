"""Turn a 10-K / 10-Q HTML document into item sections with tables kept as markdown."""
from __future__ import annotations

import re
from dataclasses import dataclass

from bs4 import BeautifulSoup

# "Item 7." / "ITEM 7A" / "Item 1A." at the start of a line
ITEM_RE = re.compile(r"^\s*item\s+(\d{1,2}[a-c]?)\s*[\.:\-\u2014\u2013]?\s*(.*)$", re.IGNORECASE)


@dataclass
class Section:
    item: str          # e.g. "7", "1A", or "preamble"
    title: str
    text: str


def table_to_markdown(table) -> str:
    rows = []
    for tr in table.find_all("tr"):
        cells = [" ".join(td.get_text(" ", strip=True).split()) for td in tr.find_all(["td", "th"])]
        cells = [c for c in cells if c not in ("", "$", ")", "%")]  # SEC tables split $ and ) into own cells
        if cells:
            rows.append(cells)
    if not rows:
        return ""
    if len(rows) == 1 and len(rows[0]) <= 2 and ITEM_RE.match(rows[0][0]):
        return " ".join(rows[0])   # Verizon and Amazon put each "Item N" heading in its own one-row table
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    lines = ["| " + " | ".join(rows[0]) + " |", "|" + " --- |" * width]
    lines += ["| " + " | ".join(r) + " |" for r in rows[1:]]
    return "\n".join(lines)


def html_to_lines(html: str) -> list[str]:
    soup = BeautifulSoup(html, "lxml")
    for bad in soup(["script", "style"]):
        bad.decompose()
    for hidden in soup.select("[style*='display:none'], ix\\:header"):
        hidden.decompose()
    for table in soup.find_all("table"):
        md = table_to_markdown(table)
        table.replace_with(soup.new_string("\n" + md + "\n" if md else "\n"))
    text = soup.get_text("\n")
    lines = [" ".join(l.split()) if not l.lstrip().startswith("|") else l.strip() for l in text.splitlines()]
    return [l for l in lines if l]


def split_items(html: str) -> list[Section]:
    """Split into sections by 'Item N' headings. The table of contents also lists items,
    so when an item appears more than once we keep the occurrence with the most text."""
    lines = html_to_lines(html)
    sections: list[Section] = [Section("preamble", "", "")]
    buf: list[str] = []
    for line in lines:
        m = ITEM_RE.match(line)
        if m and len(line) < 200:
            sections[-1].text = "\n".join(buf).strip()
            buf = []
            sections.append(Section(m.group(1).upper(), m.group(2).strip(), ""))
        else:
            buf.append(line)
    sections[-1].text = "\n".join(buf).strip()

    best: dict[str, Section] = {}
    for s in sections:
        if s.item not in best or len(s.text) > len(best[s.item].text):
            best[s.item] = s
    order = [s.item for s in sections]
    seen, out = set(), []
    for item in order:
        if item not in seen:
            seen.add(item)
            out.append(best[item])
    return out
