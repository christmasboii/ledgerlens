# Fresh test: plan fixed before the run (24 December 2026)

Every earlier question set (the 50 FinanceBench test questions and the 62 practice questions) has been run and its
answers read, so none of them can give a clean score any more. This test uses questions that nobody working on
LedgerLens has read. They are chosen and filtered by script, and the run that scores them is the first time any
system or person sees them.

## Question sets

1. **FinQA on EDGAR 10-Ks.** [FinQA](https://github.com/czyssrs/FinQA) (Chen et al., 2021, MIT licence) has
   questions written by finance experts about one page of a company's annual report, with a computed answer.
   Questions on the 31 companies LedgerLens knows are taken from all three FinQA splits in sha1(id) order, at most
   40 candidates per company. Yes/no questions are dropped. Each question is prefixed with the company and fiscal
   year ("Adobe, fiscal year 2015 10-K: ..."), because FinQA questions assume the page is already given.
   The 10-K for that year is fetched from EDGAR. A question is kept only if every number its FinQA program uses
   appears in that 10-K's main document; this drops pages that sit in exhibits or annual-report PDFs. At most 20
   kept per company. Marked automatically within 2% of FinQA's computed answer (percentages in percent).
2. **Unused FinanceBench.** The 36 open FinanceBench questions used in neither earlier set, on known companies
   (Foot Locker is left out). Mostly 10-Qs, 8-Ks and earnings releases, and mostly marked by the local judge,
   so they are reported separately and do not decide anything.

The question file's sha256 is recorded in `data_fresh/fresh_manifest.json` when it is built.

## Systems

Model alone, plain search-and-answer, agent v2 (the current default) and agent v4, all with `qwen3.5:9b` on the
same laptop GPU in one session, with `LEDGERLENS_SCOPE=dev` (all 31 companies). v4 also answers the 20 refusal
questions as a check.

Agent v4 = v2 plus changes chosen only from errors in the sets already studied:
- a blank answer gets one more request for the answer, without tools (v3 left 5 blanks);
- older tool results are shortened in long conversations (one question crashed on context length);
- the calculator still answers but warns about numbers that no tool returned (v3's block fixed as many
  answers as it broke);
- a reminder to check the year of every input (v3's remaining errors used the wrong year's figures);
- FinanceBench passages are labelled with their document, not always "10-K".

A data fix applies to every version: a 52/53-week fiscal year ending in the first week of January is
labelled with the year before (Johnson & Johnson's fiscal 2021 ended on 2 January 2022).

## Decision rule

v4 becomes the default only if all three hold:
- it gets more FinQA questions right than v2 on the same questions;
- it gets at least 19 of the 20 refusals right;
- it is no more than 2 questions behind v2 on unused FinanceBench.

Otherwise v2 stays. The paired v2 against v4 difference is reported with a one-sided exact McNemar p-value, and
a gain is described as significant only if p < 0.05. All four systems' FinQA scores are reported whatever the
outcome, and become the fresh, quotable result.
