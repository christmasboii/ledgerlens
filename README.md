# LedgerLens

**A tool-using agent that answers analyst questions from SEC filings with cited, number-checked answers, then distilled into a small open model that runs on an 8 GB laptop GPU.**

Scored on the [Finance Agent Benchmark](https://www.vals.ai/benchmarks/finance_agent) (50 public questions; best frontier model 64% as of June 2026), with [FinanceBench](https://github.com/patronus-ai/financebench) as a sanity check.

> Status: week 1 scaffold. Filings pipeline, XBRL facts store, BM25 baseline and scoring utilities work and are tested offline. Results table fills in as weeks finish.

## Results

| System | Finance Agent (public 50) | FinanceBench (150) | Own set (50) | Cost / question | Latency |
| --- | --- | --- | --- | --- | --- |
| Closed-book LLM | | | | | |
| Naive RAG | | | | | |
| LedgerLens agent (frontier model) | | | | | |
| Small open model, zero-shot | | | | | |
| Small open model, distilled (QLoRA) | | | | | |

## Quickstart (Windows or Linux, CPU only for weeks 1 to 3)

```bash
python -m venv .venv && .venv\Scripts\activate      # Linux: source .venv/bin/activate
pip install -e ".[dev]"
pytest -q                                            # offline, ~1 s

copy .env.example .env                               # then put your name and email in SEC_USER_AGENT
set SEC_USER_AGENT=Your Name you@example.com         # Linux: export SEC_USER_AGENT="..."
ledgerlens fetch AAPL MSFT --limit 2                 # 10-Ks + XBRL facts -> data/
ledgerlens search "why did gross margin change" --ticker AAPL
```

## How it works

```
EDGAR (10-K, 10-Q HTML) --parse--> Item sections, tables as markdown --chunk--> chunks.jsonl --> BM25 (+ embeddings, reranker in week 2)
EDGAR XBRL company facts ----------------------------------------------------> DuckDB facts table (exact reported numbers)
                                                          agent tools: search_filings, get_xbrl_fact, calculate, compare_companies (week 3)
```

## Layout

```
src/ledgerlens/
  edgar.py       SEC client: ticker -> CIK, filing lists, documents, company facts; disk cache, rate limit, retries
  parse.py       10-K/10-Q HTML -> Item sections, SEC tables -> markdown (handles split "$" and "(12" ")" cells)
  chunk.py       section-aware chunks that never split a table
  facts.py       XBRL company facts -> DuckDB; annual_value() picks the ~12-month period, latest filing wins
  search.py      BM25 baseline with company and period filters
  evals/         FinanceBench loader, numeric answer scoring with unit handling
  cli.py         ledgerlens fetch | search
tests/           offline tests with a mini 10-K and a fake EDGAR server
```

## Roadmap

- [x] Week 0: scaffold, offline tests
- [ ] Week 1: filings for all FinanceBench companies; every evidence page findable by script
- [ ] Week 2: hybrid retrieval + reranker; eval harness; closed-book and naive-RAG baselines
- [ ] Week 3: agent with tools, citations and refusals; own 50-question set
- [ ] Week 4: ~2,000 verified agent traces on held-out companies
- [ ] Week 5: QLoRA fine-tune of a 3-4B model, local serving, red-team report
- [ ] Week 6: FastAPI + web UI, Docker, CI eval subset, demo video

## Notes

- SEC fair access: always send a real `SEC_USER_AGENT` and keep requests well under 10 per second (the client waits 0.2 s between calls and caches everything).
- Nothing here is investment advice; the agent is built to refuse requests for it.
