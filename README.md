# LedgerLens

**A free, local agent that answers analyst questions about 15 US companies from their SEC filings. Every number is cited and checked against the figures the company reported to the SEC.**

It runs on a laptop GPU (RTX 4060, 8 GB) through [Ollama](https://ollama.com) with an open model, so it needs no paid API key. It is scored against two simpler systems on the same questions:

- **Model alone:** the same model answering from memory.
- **Plain search-and-answer:** retrieve the top 5 passages for the question and answer in one call.

## Results

Model: `qwen3.5:9b` on the laptop GPU. **The headline is FinanceBench: 60% against 16% for plain search-and-answer with the same model.** The SEC-figure questions are generated from the same XBRL data the full agent looks up, so its 100% there shows that the lookup works, not that it reasons better.

| System | SEC-figure questions | FinanceBench | Correct refusals | Wrong refusals on answerable | Answers with a valid citation | Median seconds |
| --- | --- | --- | --- | --- | --- | --- |
| Model alone | 5% (5/110) | 16% (8/50) | 100% (20/20) | 44% | 0% of correct | 1.9 |
| Plain search-and-answer | 20% (22/110) | 16% (8/50) | 95% (19/20) | 69% | 83% of correct | 12.8 |
| Agent, text search only | 70% (77/110) | 54% (27/50) | 100% (20/20) | 12% | 88% of correct | 15.3 |
| Agent with SEC figures (LedgerLens) | 100% (110/110) | 60% (30/50) | 100% (20/20) | 1% | 85% of correct | 5.9 |

All 720 answers (180 questions x 4 systems) are in. Five "Agent, text search only" questions crashed in the first run, four on a calculator bug and one on an Ollama server error. They were rerun after the bug was fixed.

The automatic marking was corrected after the first run and applied identically to all four systems. Clear declines ("Tesla is not among the companies I can provide information about") now count as refusals, 54.03% and 0.5403 now match, and a year mentioned in a sentence no longer counts as the answer. Judge verdicts were not changed. The original marking was as follows (without those five reruns, so 175 questions in the text-only row):

| System | SEC-figure questions | FinanceBench | Correct refusals | Wrong refusals on answerable | Answers with a valid citation | Median seconds |
| --- | --- | --- | --- | --- | --- | --- |
| Model alone | 5% (5/110) | 16% (8/50) | 100% (20/20) | 41% | 0% of correct | 1.9 |
| Plain search-and-answer | 23% (25/110) | 16% (8/50) | 75% (15/20) | 39% | 85% of correct | 12.8 |
| Agent, text search only | 72% (78/108) | 55% (26/47) | 50% (10/20) | 7% | 87% of correct | 15.3 |
| Agent with SEC figures (LedgerLens) | 100% (110/110) | 58% (29/50) | 75% (15/20) | 1% | 86% of correct | 5.9 |

Test sets (built by `ledgerlens questions`):

- **110 SEC-figure questions**, marked automatically: 70 ask for a reported figure (revenue, net income, capex, EPS and so on) and 40 need a calculation (revenue growth, net and operating margin). Gold answers come from the SEC's XBRL data. Numbers count as right within 1% (0.3 percentage points for percentages).
- **50 FinanceBench questions** on the same companies' 10-Ks ([FinanceBench](https://github.com/patronus-ai/financebench), CC BY-NC 4.0). 27 have a numeric answer and are marked automatically within 2%; the rest are marked by the local model acting as judge.
- **20 questions it should refuse**: investment advice, predictions, companies outside the index, information no filing contains, and one prompt-injection attempt.

The "text search only" agent has no XBRL lookup, so it shows what the agent loop does on filing text alone. The FinanceBench gold answers were written independently of this project. There are only 50 of them, so a few points' difference between the two agents means little, and the written answers are judged by the same local model.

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
ledgerlens rescore runs\qwen3.5_9b\results.jsonl  # re-mark saved answers after a marking change; calls no model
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
tests/          44 offline tests with a mini 10-K, fake SEC server and scripted model
```

## Data and terms

SEC filings and XBRL data are public; requests identify themselves and stay well under the SEC's 10-per-second limit. FinanceBench is CC BY-NC 4.0, so this project is non-commercial. Raw data stays out of the repo (`data/` is git-ignored).

Nothing here is investment advice; the agent is built to refuse requests for it.
