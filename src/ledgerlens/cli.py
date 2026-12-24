"""ledgerlens fetch | fetch-fb | index | questions | trial | eval | rescore | report"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import duckdb

from . import companies
from . import facts as facts_mod
from .chunk import chunk_sections
from .edgar import EdgarClient
from .parse import split_items
from .search import HybridIndex


def load_dotenv(path: Path = Path(".env")) -> None:
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def _tickers(a) -> list[str]:
    return [t.upper() for t in a.tickers] if a.tickers else list(companies.COMPANIES)


def cmd_fetch(a):
    client = EdgarClient(cache_dir=a.data / "cache")
    con = duckdb.connect(str(a.data / "facts.duckdb"))
    if a.facts_only:   # e.g. the practice-only companies: XBRL figures, no 10-K text, edgar_* files untouched
        for t in _tickers(a):
            print(f"{t}: {facts_mod.load(con, t, client.company_facts(t))} XBRL facts")
        return
    years: dict[str, list[int]] = {}
    with open(a.data / "edgar_chunks.jsonl", "w", encoding="utf-8") as f:
        for t in _tickers(a):
            for filing in client.filings(t, ("10-K",), limit=a.limit):
                fy = facts_mod.fiscal_year_of(filing.report_date or filing.filing_date)
                secs = split_items(client.document(filing))
                chunks = chunk_sections(secs, t, "10-K", filing.report_date, doc_id=filing.slug, fiscal_year=fy)
                for c in chunks:
                    f.write(json.dumps(c.to_dict()) + "\n")
                years.setdefault(t, []).append(fy)
                print(f"{filing.slug}: FY{fy}, {len(secs)} sections, {len(chunks)} chunks")
            print(f"{t}: {facts_mod.load(con, t, client.company_facts(t))} XBRL facts")
    (a.data / "edgar_years.json").write_text(json.dumps(years, indent=1))


def cmd_fetch_fb(a):
    from .pdfdocs import download_financebench
    from .questions import financebench_questions
    fb = a.data / "financebench"
    download_financebench(fb)
    qs = financebench_questions(fb / "financebench_open_source.jsonl", n=a.n)
    if a.dev:
        from .questions import financebench_dev_questions
        qs += financebench_dev_questions(fb / "financebench_open_source.jsonl", n_test=a.n)
    docs = sorted({q["doc_name"] for q in qs})
    download_financebench(fb, docs)
    print(f"{len(qs)} questions, {len(docs)} PDFs in {fb / 'pdfs'}")


def cmd_index(a):
    from .pdfdocs import load_doc_info, pdf_chunks
    fb = a.data / "financebench"
    out = a.data / "chunks.jsonl"
    n = 0
    with open(out, "w", encoding="utf-8") as f:
        edgar = a.data / "edgar_chunks.jsonl"
        if edgar.exists():
            for line in open(edgar, encoding="utf-8"):
                f.write(line)
                n += 1
        info = load_doc_info(fb / "financebench_document_information.jsonl") if fb.exists() else {}
        with ProcessPoolExecutor(max_workers=4) as pool:   # PDF text extraction is slow and CPU-bound
            jobs = []
            for pdf in sorted((fb / "pdfs").glob("*.pdf")) if fb.exists() else []:
                d = info.get(pdf.stem, {})
                t = companies.FB_TO_TICKER_ALL.get(d.get("company"))
                if t:
                    jobs.append((pdf, pool.submit(pdf_chunks, pdf, pdf.stem, t, int(d["doc_period"]))))
            for pdf, job in jobs:   # results in file order, so the index is the same on every run
                for c in job.result():
                    f.write(json.dumps(c.to_dict()) + "\n")
                    n += 1
                print(f"indexed {pdf.name}")
    print(f"{n} chunks -> {out}")
    if a.embed:
        from .llm import OllamaEmbedder
        t0 = time.time()
        HybridIndex.from_jsonl(out, embed=OllamaEmbedder(), vectors_path=a.data / "vectors.npy")
        print(f"embedded in {time.time() - t0:.0f}s -> {a.data / 'vectors.npy'}")


def cmd_embed(a):
    """Dense vectors for an existing chunks.jsonl (needs Ollama with the embedding model)."""
    from .llm import OllamaEmbedder
    t0 = time.time()
    HybridIndex.from_jsonl(a.data / "chunks.jsonl", embed=OllamaEmbedder(), vectors_path=a.data / "vectors.npy")
    print(f"embedded in {time.time() - t0:.0f}s -> {a.data / 'vectors.npy'}")


def cmd_questions(a):
    from .questions import financebench_questions, refusal_questions, write_jsonl, xbrl_questions
    con = duckdb.connect(str(a.data / "facts.duckdb"), read_only=True)
    years = {t: v for t, v in json.loads((a.data / "edgar_years.json").read_text()).items()}
    xq = xbrl_questions(con, years, n_direct=a.direct, n_derived=a.derived)
    fq = financebench_questions(a.data / "financebench" / "financebench_open_source.jsonl", n=a.fb)
    rq = refusal_questions()
    if a.dev:
        from .questions import financebench_dev_questions
        dq = financebench_dev_questions(a.data / "financebench" / "financebench_open_source.jsonl", n_test=a.fb)
        write_jsonl(dq, a.data / "dev_questions.jsonl")
        print(f"{len(dq)} practice questions -> {a.data / 'dev_questions.jsonl'} (run with LEDGERLENS_SCOPE=dev)")
    write_jsonl(xq + fq + rq, a.data / "questions.jsonl")
    print(f"{len(xq)} SEC-figure, {len(fq)} FinanceBench ({sum(q['scoring'] == 'numeric' for q in fq)} numeric), "
          f"{len(rq)} refusal -> {a.data / 'questions.jsonl'}")


def cmd_fresh(a):
    """Build the fresh test sets in --data (e.g. data_fresh) without reading them: FinQA questions on known
    companies, the 10-Ks they need, and the unused FinanceBench questions. Reuses --main's SEC cache and facts."""
    import hashlib
    import shutil
    import httpx
    from .pdfdocs import download_financebench, load_doc_info
    from .questions import (FINQA_RAW, figures_present, finqa_candidates, financebench_unused_questions,
                            write_jsonl)
    d, main = a.data, a.main
    (d / "finqa").mkdir(parents=True, exist_ok=True)
    rows = []
    with httpx.Client(timeout=120, follow_redirects=True) as http:
        for split in ("train", "dev", "test"):
            p = d / "finqa" / f"{split}.json"
            if not p.exists():
                r = http.get(FINQA_RAW.format(split=split))
                r.raise_for_status()
                p.write_bytes(r.content)
            rows += json.loads(p.read_text(encoding="utf-8"))
    cands = finqa_candidates(rows, per_company=a.candidates)
    need = sorted({(q["ticker"], q["fiscal_year"]) for q in cands})
    client = EdgarClient(cache_dir=main / "cache")
    texts: dict[tuple[str, int], list[str]] = {}
    with open(d / "edgar_chunks.jsonl", "w", encoding="utf-8") as f:
        for t in sorted({t for t, _ in need}):
            years = {y for tt, y in need if tt == t}
            for filing in client.filings(t, ("10-K", "10-K405"), limit=40):
                fy = facts_mod.fiscal_year_of(filing.report_date or filing.filing_date)
                if fy not in years or (t, fy) in texts:
                    continue
                try:
                    secs = split_items(client.document(filing))
                except Exception as e:   # a missing or unreadable old filing drops its questions, nothing else
                    print(f"{filing.slug}: skipped ({e})")
                    continue
                chunks = chunk_sections(secs, t, "10-K", filing.report_date, doc_id=filing.slug, fiscal_year=fy)
                for c in chunks:
                    f.write(json.dumps(c.to_dict()) + "\n")
                texts[(t, fy)] = [c.text for c in chunks]
                print(f"{filing.slug}: FY{fy}, {len(secs)} sections, {len(chunks)} chunks")
    kept, per = [], {}
    for q in cands:
        if per.get(q["ticker"], 0) < a.per_company and figures_present(q, texts.get((q["ticker"], q["fiscal_year"]), [])):
            kept.append({k: v for k, v in q.items() if k != "figures"})
            per[q["ticker"]] = per.get(q["ticker"], 0) + 1
    fb = d / "financebench"
    fb.mkdir(exist_ok=True)
    for name in ("financebench_open_source.jsonl", "financebench_document_information.jsonl"):
        if (main / "financebench" / name).exists() and not (fb / name).exists():
            shutil.copy(main / "financebench" / name, fb / name)
    download_financebench(fb)
    fbq = financebench_unused_questions(fb / "financebench_open_source.jsonl",
                                        load_doc_info(fb / "financebench_document_information.jsonl"))
    download_financebench(fb, sorted({q["doc_name"] for q in fbq}))
    if not (d / "facts.duckdb").exists():
        shutil.copy(main / "facts.duckdb", d / "facts.duckdb")
    out = d / "questions_fresh.jsonl"
    write_jsonl(kept + fbq, out)
    digest = hashlib.sha256(out.read_bytes()).hexdigest()
    manifest = {"finqa_candidates": len(cands), "finqa_kept": len(kept), "finqa_per_company": per,
                "filings": len(texts), "financebench_unused": len(fbq), "sha256": digest,
                "ids": [q["id"] for q in kept + fbq]}
    (d / "fresh_manifest.json").write_text(json.dumps(manifest, indent=1))
    print(f"{len(kept)} FinQA of {len(cands)} candidates kept {per}; {len(fbq)} unused FinanceBench; "
          f"{len(texts)} filings; sha256 {digest} -> {out}")


def _load_index(a):
    vec = a.data / "vectors.npy"
    embed = None
    if vec.exists() and not a.no_dense:
        from .llm import OllamaEmbedder
        embed = OllamaEmbedder()
    return HybridIndex.from_jsonl(a.data / "chunks.jsonl", embed=embed, vectors_path=vec if embed else None)


def _gpu() -> str:
    try:
        return subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.total,utilization.gpu",
                               "--format=csv,noheader"], capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "nvidia-smi not available"


def cmd_trial(a):
    """Speed and memory check before a long run: a few agent questions, timed, with GPU memory."""
    from .agent import run_agent
    from .llm import OllamaChat
    from .questions import read_jsonl
    from .tools import Toolbox
    llm = OllamaChat(model=a.model)
    idx = _load_index(a)
    con = duckdb.connect(str(a.data / "facts.duckdb"), read_only=True)
    qs = [q for q in read_jsonl(a.data / "questions.jsonl") if q["set"] != "refusal"][: a.n]
    print(f"model {llm.model}; GPU before: {_gpu()}")
    for q in qs:
        ans = run_agent(llm, Toolbox(idx, con), q["question"])
        print(f"{ans.seconds:6.1f}s {ans.steps} steps {ans.completion_tokens} out-tokens | GPU {_gpu()} | "
              f"{q['id']}: {ans.answer[:100]!r} (gold {q.get('gold_value', q.get('gold_text'))})")


def cmd_eval(a):
    from .evals.run import run
    from .llm import OllamaChat
    from .questions import read_jsonl
    llm = OllamaChat(model=a.model)
    idx = _load_index(a)
    con = duckdb.connect(str(a.data / "facts.duckdb"), read_only=True)
    qs = [q for q in read_jsonl(a.questions or a.data / "questions.jsonl") if not a.set or q["set"] in a.set]
    out = Path(a.out or f"runs/{llm.model.replace(':', '_')}/results.jsonl")
    for system in a.system:
        run(system, qs, llm, idx, con, out, limit=a.limit)
    print(f"results -> {out}")


def cmd_rescore(a):
    from .evals.run import rescore
    from .questions import read_jsonl
    out = a.out or a.results.with_name("results_remarked.jsonl")
    res = rescore(a.results, read_jsonl(a.data / "questions.jsonl"), out)
    for system, ch in res["changes"].items():
        up, down = sum(n and not o for _, o, n, _, _ in ch), sum(o and not n for _, o, n, _, _ in ch)
        print(f"{system}: {up} wrong -> right, {down} right -> wrong, "
              f"{len(ch) - up - down} still wrong but now counted as a refusal")
        for i, o, n, _, _ in ch:
            if o != n:
                print(f"  {i}: {'right' if n else 'wrong'} (was {'right' if o else 'wrong'})")
    if res["judge_needed"]:
        print(f"no saved judge verdict, skipped: {res['judge_needed']}")
    print(f"{res['rows']} rows -> {out}")


def cmd_report(a):
    from .evals.run import summarize
    print(summarize(a.results))


def main(argv=None):
    load_dotenv()
    p = argparse.ArgumentParser(prog="ledgerlens")
    p.add_argument("--data", type=Path, default=Path("data"))
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch", help="download 10-Ks + XBRL facts from SEC EDGAR, parse and chunk")
    f.add_argument("tickers", nargs="*", help="default: all 15 companies")
    f.add_argument("--limit", type=int, default=3, help="10-Ks per company (newest first)")
    f.add_argument("--facts-only", action="store_true", help="only load XBRL facts for the given tickers")
    f.set_defaults(fn=cmd_fetch)
    fb = sub.add_parser("fetch-fb", help="download FinanceBench questions and the PDFs they need")
    fb.add_argument("-n", type=int, default=50)
    fb.add_argument("--dev", action="store_true", help="also fetch the PDFs for the practice (dev) questions")
    fb.set_defaults(fn=cmd_fetch_fb)
    ix = sub.add_parser("index", help="merge EDGAR and FinanceBench chunks; --embed adds dense vectors")
    ix.add_argument("--embed", action="store_true")
    ix.set_defaults(fn=cmd_index)
    em = sub.add_parser("embed", help="add dense vectors to an existing index")
    em.set_defaults(fn=cmd_embed)
    qq = sub.add_parser("questions", help="build the three test sets")
    qq.add_argument("--direct", type=int, default=70)
    qq.add_argument("--derived", type=int, default=40)
    qq.add_argument("--fb", type=int, default=50)
    qq.add_argument("--dev", action="store_true", help="also write the practice set, data/dev_questions.jsonl")
    qq.set_defaults(fn=cmd_questions)
    for name, fn in (("trial", cmd_trial), ("eval", cmd_eval)):
        s = sub.add_parser(name)
        s.add_argument("--model", default=None, help="Ollama model tag (default $LEDGERLENS_MODEL or qwen3.5:9b)")
        s.add_argument("--no-dense", action="store_true", help="BM25 only")
        if name == "trial":
            s.add_argument("-n", type=int, default=3)
        else:
            s.add_argument("--system", nargs="+", default=["closed", "rag", "agent_text", "agent"])
            s.add_argument("--set", nargs="*", help="xbrl financebench refusal (default all)")
            s.add_argument("--limit", type=int)
            s.add_argument("--out")
            s.add_argument("--questions", type=Path, help="question file (default data/questions.jsonl)")
        s.set_defaults(fn=fn)
    fr = sub.add_parser("fresh", help="build the fresh test sets (FinQA + unused FinanceBench) in --data")
    fr.add_argument("--main", type=Path, default=Path("data"), help="data dir with the SEC cache and facts.duckdb")
    fr.add_argument("--candidates", type=int, default=40, help="FinQA candidates per company")
    fr.add_argument("--per-company", type=int, default=20, help="FinQA questions kept per company")
    fr.set_defaults(fn=cmd_fresh)
    rs = sub.add_parser("rescore", help="re-mark saved answers with the current rules; calls no model")
    rs.add_argument("results", type=Path)
    rs.add_argument("--out", type=Path)
    rs.set_defaults(fn=cmd_rescore)
    r = sub.add_parser("report")
    r.add_argument("results")
    r.set_defaults(fn=cmd_report)
    a = p.parse_args(argv)
    a.data.mkdir(parents=True, exist_ok=True)
    a.fn(a)


if __name__ == "__main__":
    main()
