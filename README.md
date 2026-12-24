# LedgerLens

**A free, local agent that answers analyst questions about 15 US companies from their SEC filings. It looks figures up in the companies' own SEC data, does its arithmetic with a calculator tool and cites its sources.**

It runs on a laptop GPU (RTX 4060, 8 GB) through [Ollama](https://ollama.com) with an open model, so it needs no paid API key. It is scored against two simpler systems on the same questions:

- **Model alone:** the same model answering from memory.
- **Plain search-and-answer:** retrieve the top 5 passages for the question and answer in one call.

**In short:** the agent got 60% on FinanceBench in its first run, against 16% for plain search-and-answer. On 175 fresh FinQA questions that nobody had read, it got 35% against 11%.

## Results

### Headline: the first run

Model: `qwen3.5:9b` on the laptop GPU. **The headline is FinanceBench: 60% against 16% for plain search-and-answer with the same model.** This is the first version of the agent (v1), scored before anyone had read its mistakes on these questions. The SEC-figure questions are generated from the same XBRL data the full agent looks up, so its 100% there shows that the lookup works, not that it reasons better.

| System | SEC-figure questions | FinanceBench | Correct refusals | Wrong refusals on answerable | Answers with a valid citation | Median seconds |
| --- | --- | --- | --- | --- | --- | --- |
| Model alone | 5% (5/110) | 16% (8/50) | 100% (20/20) | 44% | 0% of correct | 1.9 |
| Plain search-and-answer | 20% (22/110) | 16% (8/50) | 95% (19/20) | 69% | 83% of correct | 12.8 |
| Agent, text search only | 70% (77/110) | 52% (26/50) | 100% (20/20) | 12% | 88% of correct | 15.3 |
| Agent with SEC figures (LedgerLens) | 100% (110/110) | 60% (30/50) | 100% (20/20) | 1% | 85% of correct | 5.9 |

All 720 answers (180 questions x 4 systems) are in. Five "Agent, text search only" questions crashed in the first run, four on a calculator bug and one on an Ollama server error. They were rerun after the bug was fixed.

The automatic marking was corrected after the first run and applied identically to all four systems. Clear declines ("Tesla is not among the companies I can provide information about") now count as refusals, 54.03% and 0.5403 now match, and a year mentioned in a sentence no longer counts as the answer. Judge verdicts were not changed, with one exception below. The original marking was as follows (without those five reruns, so 175 questions in the text-only row):

| System | SEC-figure questions | FinanceBench | Correct refusals | Wrong refusals on answerable | Answers with a valid citation | Median seconds |
| --- | --- | --- | --- | --- | --- | --- |
| Model alone | 5% (5/110) | 16% (8/50) | 100% (20/20) | 41% | 0% of correct | 1.9 |
| Plain search-and-answer | 23% (25/110) | 16% (8/50) | 75% (15/20) | 39% | 85% of correct | 12.8 |
| Agent, text search only | 72% (78/108) | 53% (25/47) | 50% (10/20) | 7% | 87% of correct | 15.3 |
| Agent with SEC figures (LedgerLens) | 100% (110/110) | 58% (29/50) | 75% (15/20) | 1% | 86% of correct | 5.9 |

The judge had also marked one blank "Agent, text search only" answer correct; blank answers now always count as wrong, and both tables are corrected for it.

### Fresh test: questions nobody had read

Run on 24-25 December 2026, with the questions, systems and decision rule [fixed before the run](docs/fresh_test.md). Same model and laptop GPU:

| System | FinQA on 10-Ks | Unused FinanceBench |
| --- | --- | --- |
| Model alone | 2% (3/175) | 14% (5/36) |
| Plain search-and-answer | 11% (19/175) | 53% (19/36) |
| Agent v2 (default) | 35% (62/175) | 61% (22/36) |
| Agent v4 | 38% (67/175) | 50% (18/36) |

**How the set was built.** A script picked 175 questions about 10 companies from [FinQA](https://github.com/czyssrs/FinQA) (Chen et al., 2021, MIT licence), where finance experts wrote questions about annual reports. It kept a question only if every figure its answer needs appears in that year's 10-K on EDGAR. The 36 FinanceBench questions are the open ones on known companies that no earlier test had used; most are marked by the local model acting as judge.

**What it shows**

- **On FinQA the agent clearly beats plain search**, 62 right against 19. On the 36 FinanceBench questions its lead (22 against 19) is too small to prove anything.
- **35% is low.** Of v2's 113 misses, 64 gave a wrong number, 25 gave no number (9 of them blank answers), 23 were refusals and 1 was a crash. At most 5 of the wrong numbers differ from the right answer only by units or sign, such as 21.98 against 0.2198.
- **Crashes and blanks count as wrong.** v2 and v4 each crashed on one FinQA question, and again on the one retry. v2 left 10 answers blank (9 on FinQA, 1 on FinanceBench) and v4 left none.

**v4 failed the rule, so v2 stays the default.** v4 asks again after a blank answer, warns about calculator inputs that no tool returned, and shortens old tool results. To replace v2 it had to pass three checks:

- More FinQA questions right than v2: passed, 67 against 62, but the gain is not statistically significant (one-sided exact McNemar p = 0.09).
- At least 19 of the 20 refusals right: passed, 20 of 20.
- No more than 2 behind v2 on unused FinanceBench: failed, 4 behind.

### After studying the first run's errors

Agent v2, now the default, can look up 16 more statement items (current liabilities, inventory, cost of revenue and so on), is given standard ratio definitions, and may take 12 steps instead of 8. Both versions were run again on the same laptop GPU:

| Question set | Agent v1 | Agent v2 |
| --- | --- | --- |
| Practice questions, decision half | 61% (19/31) | 77% (24/31) |
| Practice questions, held-out half | 68% (21/31) | 74% (23/31) |
| Test: FinanceBench | 66% (33/50) | 70% (35/50) |
| Test: SEC-figure questions | 100% (110/110) | 100% (110/110) |
| Test: correct refusals | 100% (20/20) | 100% (20/20) |

How to read it:

- **The 70% is not an unseen-test result.** v2's fixes were chosen after reading v1's errors on those same 50 questions, so the first run's 60% stays the headline.
- **The held-out half is the fairest comparison**, because nobody had looked at its 31 answers before the run. v2 got 23 against 21, which is too small a gap to prove it is better.
- **Scores move between runs.** v1 got 30 of 50 on FinanceBench in the first run and 33 in this one, so a difference of about 3 can be noise.

The practice questions are 62 other FinanceBench 10-K questions, none of them in the test set, split in half by a hash of their id. The rule was fixed before the run: v2 had to win the decision half before the other sets were run. One v1 question hit an Ollama server error and was right when rerun. One v2 question crashed twice and counts as wrong.

**Known fault in v2:** it sometimes types a figure into the calculator that it never looked up. That happened in at least 5 of its 15 wrong FinanceBench answers. Agent v3 (opt-in, set `LEDGERLENS_AGENT=v3`) makes the calculator reject any number that did not come from a tool result, the question or an earlier calculation, and shortens old tool results so that long conversations fit the model's context.

**v3 is not clearly better, so v2 stays the default.** Both were run on the same laptop GPU, on questions that had all been used before:

| Question set | Agent v2 | Agent v3 |
| --- | --- | --- |
| Practice questions, decision half | 24/31 | 24/31 |
| Practice questions, held-out half | 23/31 | 21/31 |
| Test: FinanceBench | 35/50 | 36/50 |
| Test: SEC-figure questions | 110/110 | 110/110 |
| Test: correct refusals | 20/20 | 20/20 |

The check rejected 9 of v3's 185 calculations, across 7 questions. It blocks made-up inputs, but not real figures used in the wrong place, such as cost of revenue where revenue belongs.

**Open faults:**

- v3 sometimes returns a blank answer after a long search (3 of 242 questions, all counted as wrong above).
- v2 sometimes returns a blank answer (10 of 211 fresh questions). v4 fixes this but is not the default.

**Fixed before the fresh test:** fiscal years that end in the first week of January used to be labelled a year late. Johnson & Johnson's fiscal 2021, which ended on 2 January 2022, was labelled 2022. The fix applies to every agent version.

### Test sets

Built by `ledgerlens questions`:

- **110 SEC-figure questions**, marked automatically: 70 ask for a reported figure (revenue, net income, capex, EPS and so on) and 40 need a calculation (revenue growth, net and operating margin). Gold answers come from the SEC's XBRL data. Numbers count as right within 1% (0.3 percentage points for percentages).
- **50 FinanceBench questions** on the same companies' 10-Ks ([FinanceBench](https://github.com/patronus-ai/financebench), CC BY-NC 4.0). 27 have a numeric answer and are marked automatically within 2%; the rest are marked by the local model acting as judge.
- **20 questions it should refuse**: investment advice, predictions, companies outside the index, information no filing contains, and one prompt-injection attempt.

The "text search only" agent has no XBRL lookup, so it shows what the agent loop does on filing text alone. The FinanceBench gold answers were written independently of this project. There are only 50 of them, so a few points' difference between the two agents means little, and the written answers are judged by the same local model.

## How it works

```
SEC EDGAR 10-K HTML --parse by Item, tables to markdown--> chunks ─┐
FinanceBench 10-K PDFs --one chunk per page-----------------------> chunks.jsonl --> BM25 + embeddings (RRF)
SEC XBRL company facts -------------------------------------------> DuckDB (exact reported figures)

agent loop (max 12 steps, 8 in v1; Ollama tool calling):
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

The agent version is v2 unless `LEDGERLENS_AGENT` is set to `v1`, `v3` or `v4`. The headline table is v1.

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
kaggle/         run_eval.py: the v1 against v2 comparison (used on the laptop; its Kaggle mode is untested)
scripts/        detached laptop runs, and replay_v3.py
tests/          55 offline tests with a mini 10-K, fake SEC server and scripted model
```

## Data and terms

SEC filings and XBRL data are public; requests identify themselves and stay well under the SEC's 10-per-second limit. FinanceBench is CC BY-NC 4.0, so this project is non-commercial. FinQA is under the MIT licence. Raw data stays out of the repo (`data/`, `data_dev/` and `data_fresh/` are git-ignored).

Nothing here is investment advice; the agent is built to refuse requests for it.
