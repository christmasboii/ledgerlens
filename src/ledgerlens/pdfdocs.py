"""FinanceBench ships each source filing as a PDF. Pages become chunks, so a citation is a page number."""
from __future__ import annotations

import json
from pathlib import Path

import httpx

from .chunk import Chunk

RAW = "https://raw.githubusercontent.com/patronus-ai/financebench/main"


def download_financebench(dest: str | Path, doc_names: list[str] | None = None) -> Path:
    """Fetch the open-source questions, document metadata and (optionally) selected PDFs."""
    dest = Path(dest)
    (dest / "pdfs").mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=120, follow_redirects=True) as http:
        for f in ("financebench_open_source.jsonl", "financebench_document_information.jsonl"):
            p = dest / f
            if not p.exists():
                r = http.get(f"{RAW}/data/{f}")
                r.raise_for_status()
                p.write_bytes(r.content)
        for d in doc_names or []:
            p = dest / "pdfs" / f"{d}.pdf"
            if p.exists() and p.stat().st_size > 0:
                continue
            for attempt in range(3):
                try:
                    r = http.get(f"{RAW}/pdfs/{d}.pdf")
                    r.raise_for_status()
                    p.write_bytes(r.content)
                    break
                except httpx.HTTPError:
                    if attempt == 2:
                        raise
    return dest


def load_doc_info(path: str | Path) -> dict[str, dict]:
    with open(path, encoding="utf-8") as f:
        return {r["doc_name"]: r for r in map(json.loads, f)}


def pdf_chunks(pdf_path: str | Path, doc_name: str, ticker: str, fiscal_year: int,
               max_words: int = 300) -> list[Chunk]:
    """One or more chunks per page (pages are short enough that most stay whole). Page numbers are 0-based,
    matching FinanceBench's evidence_page_num."""
    from pypdf import PdfReader

    reader = PdfReader(str(pdf_path))
    out: list[Chunk] = []
    for page_no, page in enumerate(reader.pages):
        words = (page.extract_text() or "").split()
        for start in range(0, len(words), max_words):
            text = " ".join(words[start:start + max_words])
            if len(text) < 40:
                continue
            out.append(Chunk(chunk_id=f"{doc_name}-p{page_no}-{start // max_words}", ticker=ticker, form="10-K",
                             period=str(fiscal_year), item=f"page {page_no}", item_title="", text=text,
                             has_table=False, doc_id=doc_name, page=page_no, fiscal_year=fiscal_year))
    return out
