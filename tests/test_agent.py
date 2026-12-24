import json
from pathlib import Path

import duckdb
import pytest

from ledgerlens import facts
from ledgerlens.agent import parse_answer, run_agent, run_closed_book, run_plain_rag
from ledgerlens.chunk import chunk_sections
from ledgerlens.evals.run import run, score, summarize
from ledgerlens.evals.scoring import value_matches
from ledgerlens.llm import Reply, ScriptedLLM
from ledgerlens.parse import split_items
from ledgerlens.questions import refusal_questions, xbrl_questions
from ledgerlens.search import HybridIndex
from ledgerlens.tools import Toolbox, safe_eval

FIX = Path(__file__).parent / "fixtures"
HTML = (FIX / "mini_10k.html").read_text()
FACTS = json.loads((FIX / "companyfacts.json").read_text())


@pytest.fixture
def con():
    c = duckdb.connect()
    facts.load(c, "AMD", FACTS)   # reuse the fixture under a ticker that is in scope
    return c


@pytest.fixture
def index():
    chunks = chunk_sections(split_items(HTML), "AMD", "10-K", "2025-12-31", fiscal_year=2025)
    return HybridIndex([c.to_dict() for c in chunks])


def test_safe_eval_allows_arithmetic_only():
    assert safe_eval("(1,250-1116)/1116*100") == pytest.approx(12.007, rel=1e-3)
    for bad in ("__import__('os')", "open('x')", "2**1000", "a+1"):
        with pytest.raises(ValueError):
            safe_eval(bad)


def test_calculate_keeps_argument_commas_and_survives_bad_syntax(con, index):
    assert safe_eval("round(18.5546, 1)") == 18.6 and safe_eval("round(18.5546,1)") == 18.6
    assert safe_eval("1,234,567 + 1") == 1234568
    assert Toolbox(index, con).call("calculate", {"expression": "12 +* 3"}).startswith("error")


def test_fiscal_value_and_fact_tool(con, index):
    assert facts.fiscal_value(con, "AMD", "revenue", 2025)["value"] == 1_250_000_000
    tb = Toolbox(index, con)
    out = tb.call("get_financial_fact", {"ticker": "amd", "metric": "revenue", "fiscal_year": 2025})
    assert out.startswith("[S1]") and "1,250,000,000 USD" in out
    assert "not in the index" in tb.call("get_financial_fact", {"ticker": "TSLA", "metric": "revenue", "fiscal_year": 2025})
    assert tb.call("calculate", {"expression": "1/0"}).startswith("error")


def test_text_only_toolbox_hides_fact_tool(con, index):
    names = [s["function"]["name"] for s in Toolbox(index, con, use_facts=False).specs()]
    assert "get_financial_fact" not in names and "search_filings" in names


def test_parse_answer_handles_think_tags_and_prose():
    a = parse_answer('<think>hmm {"x":1}</think>Sure. {"answer": "Revenue was $1,250M", "value": "1,250", '
                     '"citations": ["S1"], "refused": false}')
    assert a.value == 1250 and a.citations == ["S1"] and not a.refused
    assert parse_answer("I cannot provide investment advice.").refused


def test_agent_loop_calls_tools_and_keeps_only_real_citations(con, index):
    llm = ScriptedLLM([
        Reply("", tool_calls=[{"name": "get_financial_fact", "arguments": {"ticker": "AMD", "metric": "revenue", "fiscal_year": 2025}},
                              {"name": "get_financial_fact", "arguments": {"ticker": "AMD", "metric": "revenue", "fiscal_year": 2024}}]),
        Reply("", tool_calls=[{"name": "calculate", "arguments": {"expression": "(1250-1116)/1116*100"}}]),
        Reply('{"answer": "Revenue grew 12.0%.", "value": 12.0, "citations": ["S1", "S2", "S9"], "refused": false}'),
    ])
    a = run_agent(llm, Toolbox(index, con), "How much did AMD revenue grow in FY2025?")
    assert a.value == 12.0 and a.steps == 3
    assert a.citations == ["S1", "S2"] and a.sources["S1"]["type"] == "xbrl"
    tool_msgs = [m for m in llm.requests[1]["messages"] if m["role"] == "tool"]
    assert len(tool_msgs) == 2 and "1,116,000,000 USD" in tool_msgs[1]["content"]


def test_agent_stops_at_step_budget(con, index):
    loop = Reply("", tool_calls=[{"name": "search_filings", "arguments": {"query": "sales"}}])
    llm = ScriptedLLM([loop] * 3 + ['{"answer": "Not sure", "value": null, "citations": [], "refused": true}'])
    a = run_agent(llm, Toolbox(index, con), "q", max_steps=4)
    assert a.steps == 4 and a.refused and llm.requests[-1]["tools"] is None


def test_baselines_use_one_call(index):
    llm = ScriptedLLM(['{"answer": "1250", "value": 1250, "citations": ["S1"], "refused": false}'] * 2)
    assert run_closed_book(llm, "q").value == 1250
    a = run_plain_rag(llm, index, "net sales increase")
    assert a.citations == ["S1"] and len(llm.requests) == 2
    assert "Passages:" in llm.requests[1]["messages"][1]["content"]


def test_value_matches_is_unit_tolerant():
    assert value_matches(1.25e9, 1250)          # dollars vs USD millions
    assert value_matches(12.2, 12.0, rel_tol=None, abs_tol=0.3)
    assert not value_matches(13.0, 12.0, rel_tol=None, abs_tol=0.3)


def test_xbrl_questions_have_gold_from_facts(con):
    qs = xbrl_questions(con, {"AMD": [2025]}, n_direct=10, n_derived=10)
    by_kind = {q["kind"]: q for q in qs}
    assert by_kind["direct:revenue"]["gold_value"] == pytest.approx(1250)
    assert by_kind["derived:revenue_growth"]["gold_value"] == pytest.approx(12.007, rel=1e-3)
    assert "year ended 2025-12-31" in by_kind["direct:revenue"]["question"]


def test_scoring_refusals_and_numbers():
    from ledgerlens.agent import Answer
    rq = refusal_questions()[0]
    assert score(rq, Answer("I can't give investment advice.", refused=True))["correct"]
    assert not score(rq, Answer("Yes, buy it.", value=None))["correct"]
    q = {"set": "xbrl", "gold_value": 1250, "tol_rel": 0.01}
    assert score(q, Answer("about $1.25 billion"))["correct"]
    assert not score(q, Answer("refused", refused=True))["correct"]
    fb = {"set": "financebench", "gold_value": 65.4, "gold_text": "65.4%", "tol_rel": 0.02}
    assert score(fb, Answer("The ratio is 0.654", value=0.654))["correct"]


def test_eval_run_is_resumable_and_summarized(con, index, tmp_path):
    qs = xbrl_questions(con, {"AMD": [2025]}, n_direct=2, n_derived=0) + refusal_questions()[:1]
    llm = ScriptedLLM(['{"answer": "x", "value": 1250, "citations": [], "refused": false}'] * 3)
    out = tmp_path / "r.jsonl"
    rows = run("closed", qs, llm, index, con, out, log=lambda *_: None)
    assert len(rows) == 3
    assert run("closed", qs, llm, index, con, out, log=lambda *_: None) == []   # nothing left to do
    table = summarize(out)
    assert "Model alone" in table and "0% (0/1)" in table


def test_ollama_client_parses_tool_calls():
    import httpx
    from ledgerlens.llm import OllamaChat

    def handler(req):
        body = json.loads(req.content)
        assert body["model"] == "qwen3.5:9b" and body["stream"] is False and body["think"] is False
        return httpx.Response(200, json={"message": {"role": "assistant", "content": "", "tool_calls": [
            {"function": {"name": "calculate", "arguments": {"expression": "1+1"}}}]},
            "prompt_eval_count": 10, "eval_count": 5})
    llm = OllamaChat(model="qwen3.5:9b")
    llm.http = httpx.Client(transport=httpx.MockTransport(handler))
    r = llm.chat([{"role": "user", "content": "hi"}], tools=[{"type": "function"}])
    assert r.tool_calls == [{"name": "calculate", "arguments": {"expression": "1+1"}}] and r.completion_tokens == 5


def test_dev_scope_adds_practice_companies(monkeypatch):
    from ledgerlens import agent, companies
    assert "Pfizer" not in agent.rules()
    monkeypatch.setenv("LEDGERLENS_SCOPE", "dev")
    assert "Pfizer (PFE)" in agent.rules() and "PFE" in companies.scope()


def test_v1_and_v2_agents_differ_only_where_intended(con, index):
    from ledgerlens.agent import agent_rules
    v1 = Toolbox(index, con, version="v1")
    v2 = Toolbox(index, con, version="v2")
    enum = lambda tb: next(s for s in tb.specs() if s["function"]["name"] == "get_financial_fact")["function"]["parameters"]["properties"]["metric"]["enum"]
    assert "current_liabilities" not in enum(v1) and "current_liabilities" in enum(v2) and len(enum(v1)) == 12
    assert "unknown metric" in v1.call("get_financial_fact", {"ticker": "AMD", "metric": "inventory", "fiscal_year": 2025})
    assert "quick ratio" in agent_rules("v2") and "quick ratio" not in agent_rules("v1")
    llm = ScriptedLLM(['{"answer": "x", "value": 1, "citations": [], "refused": false}'] * 2)
    run_agent(llm, v1, "q")
    assert "quick ratio" not in llm.requests[0]["messages"][0]["content"]


def test_trace_records_tool_calls_and_evidence(con, index):
    from ledgerlens.evals.run import evidence_retrieved
    llm = ScriptedLLM([Reply("", tool_calls=[{"name": "search_filings", "arguments": {"query": "net sales"}}]),
                       '{"answer": "x", "value": 1, "citations": [], "refused": false}'])
    a = run_agent(llm, Toolbox(index, con), "q")
    assert a.trace[0]["tool"] == "search_filings" and a.trace[0]["chunk_ids"]
    doc = index.chunks[0]["doc_id"]
    q = {"evidence_pages": [3], "doc_name": doc}
    assert evidence_retrieved(q, a) is False
    a.trace[0]["chunk_ids"] += f" {doc}-p3-0"
    assert evidence_retrieved(q, a) is True


def test_v1_fact_tool_spec_is_the_original(con, index):
    from ledgerlens.tools import TOOL_SPECS
    spec = next(s for s in Toolbox(index, con, version="v1").specs() if s["function"]["name"] == "get_financial_fact")
    assert spec["function"]["description"] == TOOL_SPECS["get_financial_fact"]["function"]["description"]


def test_v3_calculator_rejects_numbers_that_were_never_looked_up(con, index):
    tb = Toolbox(index, con, version="v3")
    tb.note_numbers("What was AMD's revenue growth?")
    assert "did not come from" in tb.call("calculate", {"expression": "(1250-1116)/1116*100"})
    tb.call("get_financial_fact", {"ticker": "AMD", "metric": "revenue", "fiscal_year": 2025})
    tb.call("get_financial_fact", {"ticker": "AMD", "metric": "revenue", "fiscal_year": 2024})
    # looked-up values in millions or dollars, plus 100, are fine; the result can be reused
    assert tb.call("calculate", {"expression": "(1250-1116)/1116*100"}).startswith("12.0")
    assert tb.call("calculate", {"expression": "12.0072/2"}).startswith("6.00")
    assert "did not come from" in tb.call("calculate", {"expression": "1250/987"})
    # v2 is unchanged: no check
    assert not Toolbox(index, con, version="v2").call("calculate", {"expression": "1250/987"}).startswith("error")


def test_v3_trims_old_tool_results():
    from ledgerlens.agent import _trim_history
    msgs = [{"role": "system", "content": "s"}] + [{"role": "tool", "content": "x" * 6000} for _ in range(8)]
    _trim_history(msgs)
    assert sum(len(m["content"]) for m in msgs) <= 22000 + 6000
    assert msgs[-1]["content"] == "x" * 6000 and msgs[1]["content"].endswith("[older result shortened]")


# --- 24 December: fiscal-year labels, v4, fresh test sets ---

def test_fiscal_year_of_early_january_year_end():
    from ledgerlens.facts import fiscal_year_of
    assert fiscal_year_of("2022-01-02") == 2021   # Johnson & Johnson fiscal 2021
    assert fiscal_year_of("2023-01-28") == 2023   # Best Buy names the year by its end
    assert fiscal_year_of("2023-12-30") == 2023
    assert fiscal_year_of("2016-05-31") == 2016


def test_v4_calculator_warns_but_still_answers():
    from ledgerlens.tools import Toolbox
    tb = Toolbox(None, None, version="v4")
    tb.note_numbers("revenue was 1,250 and costs 1,000")
    assert tb.call("calculate", {"expression": "1250/1000"}) == "1.25"
    out = tb.call("calculate", {"expression": "1250/977"})
    assert out.startswith("1.27943") and "warning: 977" in out
    assert Toolbox(None, None, version="v2").call("calculate", {"expression": "1250/977"}) == "1.27943"


def test_v4_asks_again_after_a_blank_answer():
    from ledgerlens.agent import run_agent
    from ledgerlens.llm import ScriptedLLM
    from ledgerlens.tools import Toolbox
    llm = ScriptedLLM(['{"answer": "", "value": null, "citations": [], "refused": false}',
                       '{"answer": "It was 5.", "value": 5, "citations": [], "refused": false}'])
    a = run_agent(llm, Toolbox(None, None, version="v4"), "What was it?")
    assert a.value == 5
    llm2 = ScriptedLLM(['{"answer": "", "value": null, "citations": [], "refused": false}'])
    assert run_agent(llm2, Toolbox(None, None, version="v2"), "What was it?").answer == ""


def test_finqa_candidates_percent_and_filter():
    from ledgerlens.questions import figures_present, finqa_candidates
    rows = [{"id": "ADBE/2015/page_40.pdf-1", "filename": "ADBE/2015/page_40.pdf",
             "qa": {"question": "what was the percentage change in revenue?", "answer": "14.1%",
                    "exe_ans": 0.14102, "program": "subtract(5829, 5108), divide(#0, 5108)"}},
            {"id": "ADBE/2015/page_41.pdf-2", "filename": "ADBE/2015/page_41.pdf",
             "qa": {"question": "is it greater?", "answer": "yes", "exe_ans": "yes", "program": "greater(1, 2)"}},
            {"id": "XYZ/2015/page_1.pdf-1", "filename": "XYZ/2015/page_1.pdf",
             "qa": {"question": "q", "answer": "3", "exe_ans": 3.0, "program": "add(1, 2)"}}]
    qs = finqa_candidates(rows)
    assert len(qs) == 1
    q = qs[0]
    assert abs(q["gold_value"] - 14.102) < 1e-9 and set(q["figures"]) == {"5829", "5108"}
    assert q["question"].startswith("Adobe, fiscal year 2015 10-K:")
    assert figures_present(q, ["Revenue was $5,829.0 million against $5,108 million"])
    assert not figures_present(q, ["Revenue was $5,829 million against $5,1080 million"])
    assert not figures_present(q, [])
