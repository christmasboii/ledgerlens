# LedgerLens notes for Claude

- Runs on Noel's laptop (Windows, RTX 4060 8 GB). The GPU is shared with AeroSurrogate and the H&M recommender: check `nvidia-smi` and never stop another project's job.
- Models are local through Ollama (no paid APIs). Default `qwen3.5:9b`; fall back to `qwen3.5:4b`.
- `.env` holds SEC_USER_AGENT; it is git-ignored. Never print or commit it.
- Test: `pytest -q` (offline).

## Lessons

- FinanceBench evidence pages are 0-based and match pypdf page indexes.
- Many FinanceBench "metrics-generated" answers are computed ratios, so they don't appear in the text; measure retrieval by evidence page, not by searching for the gold number.
