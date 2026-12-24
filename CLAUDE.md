# LedgerLens notes for Claude

- Runs on Noel's laptop (Windows, RTX 4060 8 GB). The GPU is shared with AeroSurrogate and the H&M recommender: check `nvidia-smi` and never stop another project's job.
- Models are local through Ollama (no paid APIs). Default `qwen3.5:9b`; fall back to `qwen3.5:4b`.
- `.env` holds SEC_USER_AGENT; it is git-ignored. Never print or commit it.
- Test: `pytest -q` (offline).

## Lessons

- FinanceBench evidence pages are 0-based and match pypdf page indexes.
- Many FinanceBench "metrics-generated" answers are computed ratios, so they don't appear in the text; measure retrieval by evidence page, not by searching for the gold number.
- DuckDB `executemany` is very slow for XBRL facts (about 80 s per company); `facts.load` uses one bulk `unnest` insert (about 1 s).
- `pyproject.toml` must list numpy and pypdf: tests pass without pypdf, but `index` fails.
- The SEC's `company_tickers.json` drops companies that deregister (AES, December 2026). Their CIKs go in `DELISTED_CIKS` in `edgar.py`.
- Verizon and Amazon put each "Item N" heading in a one-row table. If `fetch` reports 1 section for a filing, the headings were missed.
- Check generated gold answers against known totals. General Mills and American Express tag partial revenue under a standard concept, so `fiscal_value` takes the largest revenue candidate.
- Growth gold answers compare both years from the same 10-K (`comparative_value`), because companies restate the prior year (3M 2023 after the Solventum spin-off).
- After an eval, check the `error` field in results.jsonl: a crashed question counts as wrong. The calculator used to crash on `round(x, 1)`. To rerun a row, remove it and run `eval` again.
- Read the marked answers of every system before trusting the scores. The first marker missed plain declines, and gave credit when a year such as 2023 was within 1% of the gold number. Change marking only for all systems at once, use `rescore`, and keep the original table.
- A detached script can die silently. `scripts/wait_and_eval.ps1` writes a heartbeat to `runs/wait_and_eval.heartbeat`; check that it is recent.
- Some FinanceBench PDFs (e.g. from Adobe) use AES encryption, so pypdf needs its `crypto` extra. `index` stopped partway and left a partial `chunks.jsonl`: check its exit code and final chunk count, and never pipe it through `tail` alone.
- Laptop comparison runs: `scripts/run_compare.ps1`. Create `runs/compare/STOP` to give the GPU back; rerun to resume.
- Scores move between runs: the same v1 agent got 30 and then 33 of 50 on FinanceBench. Compare versions in the same session, and don't read a gap of about 3 as a gain.
- The agent makes up calculator inputs: in at least 5 of v2's 15 FinanceBench misses it used a figure it never looked up. Check the `trace` field, not just the answer. v3 blocks this but scored no better than v2 (36 against 35 on FinanceBench, 45 against 47 on practice), because it cannot catch a real figure used in the wrong place; `scripts/replay_v3.py` replays saved traces through its rule. The rule also rejects harmless constants such as 0.5 (seen in one CAGR question).
- Every question set has now been run and its results read, including the held-out half and the fresh set (`data_fresh/`, 175 FinQA + 36 FinanceBench, run 24-25 December 2026). A new version needs new unseen questions for a clean score.
- Fresh test: v4 failed the pre-registered rule, so v2 stays the default (FinQA 67 against 62, p = 0.09; unused FinanceBench 18 against 22; refusals 20/20). Plan: `docs/fresh_test.md`; summary: `scripts/fresh_results.py`.
- `financebench_id_00517` crashes v2 with an Ollama 400 error on every try, probably because the conversation outgrows the 8,192-token context.
- The local judge passed blank answers as correct (3 for v3, 1 for the text-only agent). `score` and `rescore` now count a blank as wrong. Look for blank answers before reporting any score. v3 returns them after long searches and v2 left 10 of 211 blank in the fresh test. v4 asks once more after a blank answer and left 0, so that fix works, but v4 is not the default.
- `method` is 'blank' only on judged questions; a blank answer to a number question is marked 'numeric'. Count blanks from the `answer` field. The first fresh summary reported 0 FinQA blanks for v2 instead of 9.
- Estimate run time from the same kind of question. The fresh test was capped at 3.5 hours from an estimate that was too low, and had to be restarted with a longer cap.
- Fixed (1c9324e): fiscal years ending in the first week of January were labelled a year late (J&J's year ended 2 January 2022 is its fiscal 2021). `fiscal_year_of` in `facts.py` now names the year by the date 7 days before the period end. Rebuilding the SEC-figure test questions changed no gold answer.
