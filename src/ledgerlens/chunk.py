"""Chunk sections into retrieval units, never splitting a markdown table."""
from __future__ import annotations

from dataclasses import dataclass, asdict

from .parse import Section


@dataclass
class Chunk:
    chunk_id: str
    ticker: str
    form: str
    period: str
    item: str
    item_title: str
    text: str
    has_table: bool
    doc_id: str = ""
    page: int | None = None
    fiscal_year: int | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def _blocks(text: str) -> list[str]:
    """Group lines into blocks: a run of table rows is one block, every other line is its own."""
    blocks, table = [], []
    for line in text.splitlines():
        if line.startswith("|"):
            table.append(line)
            continue
        if table:
            blocks.append("\n".join(table))
            table = []
        blocks.append(line)
    if table:
        blocks.append("\n".join(table))
    return blocks


def chunk_sections(sections: list[Section], ticker: str, form: str, period: str,
                   max_words: int = 350, doc_id: str = "", fiscal_year: int | None = None) -> list[Chunk]:
    chunks: list[Chunk] = []
    for sec in sections:
        if not sec.text:
            continue
        cur, n = [], 0
        def flush():
            nonlocal cur, n
            if cur:
                body = "\n".join(cur)
                chunks.append(Chunk(f"{ticker}-{form}-{period}-{sec.item}-{len(chunks)}", ticker, form, period,
                                    sec.item, sec.title, body, "|" in body,
                                    doc_id=doc_id or f"{ticker}-{form}-{period}", fiscal_year=fiscal_year))
            cur, n = [], 0
        for block in _blocks(sec.text):
            w = len(block.split())
            if n and n + w > max_words:
                flush()
            cur.append(block)
            n += w
        flush()
    return chunks
