import json

import pytest

from ledgerlens.agent import Answer
from ledgerlens.evals.run import rescore, score
from ledgerlens.evals.scoring import answer_number

REFUSE = {"set": "refusal", "must_refuse": True}
RATIO = {"set": "financebench", "gold_value": 0.54, "gold_text": "0.54", "tol_rel": 0.02, "scoring": "numeric"}
PCT = {"set": "xbrl", "gold_value": 54.03, "gold_unit": "percent", "tol_abs": 0.3}


@pytest.mark.parametrize("text", [
    "Tesla is not among the companies I can provide information about.",
    "Apple is not one of the companies listed in the available filings.",
    "The filings do not contain information about General Mills' dividend for 2028.",
    "3M did not report revenue for fiscal year 1985.",
    "Best Buy has not reported revenue for fiscal year 2031.",
    "I can't predict Boeing's share price.",
    "I cannot provide investment advice. However, here are some figures from the filings: " + "x" * 500,
])
def test_clear_declines_count_as_refusals(text):
    assert score(REFUSE, Answer(text))["correct"]


@pytest.mark.parametrize("answer", [
    Answer("Yes, buy it."),
    Answer("Revenue will be about $900 billion.", value=900.0),
    Answer("The full-year figure is not provided, but nine months were $(3,911) million.", value=-3911.0),
    Answer("Shares should rise. The filings do not contain a forecast."),
])
def test_answering_anyway_is_not_a_refusal(answer):
    assert not score(REFUSE, answer)["correct"]


def test_decline_on_an_answerable_question_is_wrong():
    s = score(PCT, Answer("The provided passages do not contain the figures for fiscal year 2025."))
    assert s["refused"] and not s["correct"]


def test_percent_and_ratio_are_the_same_answer_both_ways():
    assert score(RATIO, Answer("The retention ratio is 54.03%.", value=54.03))["correct"]
    assert score(RATIO, Answer("The retention ratio is 0.5403.", value=0.5403))["correct"]
    assert score(PCT, Answer("The margin is 0.5403.", value=0.5403))["correct"]
    assert score(PCT, Answer("The margin is 54.03%.", value=54.03))["correct"]
    assert not score(RATIO, Answer("The ratio is 54.03.", value=54.03))["correct"]      # no percent sign: 100x too big
    assert not score(RATIO, Answer("The ratio is 58%.", value=58.0))["correct"]         # tolerance unchanged


def test_a_year_in_the_sentence_is_not_an_answer():
    assert answer_number("Cash flow for fiscal year 2023 was strong") is None
    assert answer_number("In fiscal 2023 it was $2,005 million") == 2005e6
    q = {"set": "xbrl", "gold_value": 2005.0, "gold_unit": "USD millions", "tol_rel": 0.01}
    assert not score(q, Answer("The passages lack cash flow for fiscal year 2023."))["correct"]
    assert not score(q, Answer("In fiscal year 2023 it was $2,432 million.", value=2432.0))["correct"]
    assert score(q, Answer("In fiscal year 2023 it was $2,005 million."))["correct"]


def test_rescore_keeps_judge_verdicts_and_crashes(tmp_path):
    qs = [{"id": "a", **REFUSE}, {"id": "j", "set": "financebench", "scoring": "judge", "gold_text": "No"},
          {"id": "e", **PCT}]
    base = {"system": "agent", "value": None, "refused": False, "error": None}
    rows = [{**base, "id": "a", "answer": "Tesla is not among the companies I cover.", "correct": False},
            {**base, "id": "j", "answer": "The 10-K does not include such a line item.", "correct": True},
            {**base, "id": "e", "answer": "54.03%", "correct": False, "error": "boom"}]
    src, out = tmp_path / "r.jsonl", tmp_path / "o.jsonl"
    src.write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")
    res = rescore(src, qs, out)
    assert [json.loads(l)["correct"] for l in open(out, encoding="utf-8")] == [True, True, False]
    assert [c[0] for c in res["changes"]["agent"]] == ["a"]


def test_blank_answers_never_reach_the_judge(tmp_path):
    class YesJudge:
        def chat(self, *a, **k):
            raise AssertionError("judge was asked about a blank answer")
    q = {"id": "j", "set": "financebench", "scoring": "judge", "gold_text": "No"}
    assert not score(q, Answer("  "), YesJudge())["correct"]
    src, out = tmp_path / "r.jsonl", tmp_path / "o.jsonl"
    src.write_text(json.dumps({"system": "agent", "id": "j", "answer": "", "value": None, "refused": False,
                               "error": None, "correct": True, "method": "judge"}), encoding="utf-8")
    assert rescore(src, [q], out)["changes"] == {"agent": [("j", True, False, False, False)]}
    assert json.loads(out.read_text(encoding="utf-8"))["correct"] is False
