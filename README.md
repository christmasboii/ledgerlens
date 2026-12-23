# LedgerLens

**A free, local agent that answers analyst questions about 15 US companies from their SEC filings. Every number is cited and checked against the figures the company reported to the SEC.**

It runs on a laptop GPU (RTX 4060, 8 GB) through [Ollama](https://ollama.com) with an open model, so it needs no paid API key. It is scored against two simpler systems on the same questions:

- **Model alone:** the same model answering from memory.
- **Plain search-and-answer:** retrieve the top 5 passages for the question and answer in one call.

> Status: code and offline tests done. Results below fill in after the evaluation run.

## Results

| System | SEC-figure questions | FinanceBench | Correct refusals | Wrong refusals on answerable | Answers with a valid citation | Median seconds |
| --- | --- | --- | --- | --- | --- | --- |
| Model alone | | | | | | |
| Plain search-and-answer | | | | | | |
| Agent, text search only | | | | | | |
| Agent with SEC figures (LedgerLens) | | | | | | |

Test sets (built by `ledgerlens questions`):

- **110 SEC-figure questions**, marked automatically: 70 ask for a reported figure (revenue, net income, capex, EPS and so on) and 40 need a calculation (revenue growth, net and operating margin). Gold answers come from the SEC's XBRL data. Numbers count as right within 1% (0.3 percentage points for percentages).
- **50 FinanceBench questions** on the same companies' 10-Ks ([FinanceBench](https://github.com/patronus-ai/financebench), CC BY-NC 4.0). 27 have a numeric answer and are marked automatically within 2%; the rest are marked by the local model acting as judge.
- **20 questions it should refuse**: investment advice, predictions, companies outside the index, information no filing contains, and one prompt-injection attempt.

**Read the SEC-figure results with care:** the questions are generated from the same XBRL data the agent can look up, so the full agent has an advantage there by design. The "text search only" agent row removes that tool, and FinanceBench is fully independent of it.

## How it works

```
SEC EDGAR 10-K HTML --parse by Item, tables to markdown--> chunks ─┐
FinanceBench 10-K PDFs --one chunk per page-----------------------> chunks.jsonl --> BM25 + embeddings (RRF)
SEC XBRL company facts -------------------------------------------> DuckDB (exact reported figures)

agent loop (max 8 steps, Ollama tool calling):
  search_filings(query, ticker?, fiscal_year?)   passages with source ids [S1]...
  get_financial_fact(ticker, metric, fiscal_year) exact figure + XBRL concept + filing id
  calculate(expression)                          safe arithmetic, no code execution
  -> JSON answer {answer, value, citations, refused}; citations not returned by a tool are dropped
```

## Run it (Windows, PowerShell)

```powershell
cd C:\ML\ledgerlens
python -m venv .venv; .venv\Scripts\activate
pip install -e ".[dev]"
pytest -q                                   # offline, a few seconds

# .env must contain SEC_USER_AGENT="Your Name you@example.com" (the SEC requires it)
ledgerlens fetch                            # 3 latest 10-Ks + XBRL facts for the 15 companies
ledgerlens fetch-fb                         # FinanceBench questions + the PDFs they need
ollama pull qwen3.5:9b; ollama pull nomic-embed-text
ledgerlens index --embed                    # chunks + dense vectors
ledgerlens questions                        # the three test sets
ledgerlens trial --model qwen3.5:9b         # speed and GPU-memory check on 3 questions
ledgerlens eval --model qwen3.5:9b          # all systems; resumable, safe to stop and restart
ledgerlens report runs\qwen3.5_9b\results.jsonl
```

If the 9B model is too slow or runs out of memory, use `qwen3.5:4b`.

## Layout

```
src/ledgerlens/
  edgar.py      SEC client: ticker -> CIK, 10-K lists (incl. older pages), documents, XBRL facts; cache, rate limit
  parse.py      10-K HTML -> Item sections, tables -> markdown
  chunk.py      section-aware chunks that never split a table
  pdfdocs.py    FinanceBench PDFs -> page chunks (citations are page numbers)
  facts.py      XBRL facts -> DuckDB; fiscal_value() = figure as first reported in that year's 10-K
  search.py     BM25 + optional dense vectors, reciprocal-rank fusion, company/year filters
  tools.py      the agent's tools and their JSON schemas
  agent.py      agent loop, model-alone and plain search-and-answer baselines, answer parsing
  llm.py        Ollama chat + embedding clients; a scripted model for tests
  questions.py  the three test sets
  evals/        scoring (unit-tolerant numbers, refusal detection, LLM judge) and the resumable runner
tests/          29 offline tests with a mini 10-K, fake SEC server and scripted model
```

## Data and terms

SEC filings and XBRL data are public; requests identify themselves and stay well under the SEC's 10-per-second limit. FinanceBench is CC BY-NC 4.0, so this project is non-commercial. Raw data stays out of the repo (`data/` is git-ignored).

Nothing here is investment advice; the agent is built to refuse requests for it.
