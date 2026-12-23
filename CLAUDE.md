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
