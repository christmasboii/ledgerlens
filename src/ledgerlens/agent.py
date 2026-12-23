"""The agent loop plus the two baselines it must beat. All three return the same Answer shape."""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field, asdict

from . import companies
from .tools import Toolbox

ANSWER_FORMAT = (
    'Finish with ONLY a JSON object: {"answer": "<one or two sentences>", "value": <the key number in the '
    'unit the question asks for, or null>, "citations": ["S1", ...], "refused": <true|false>}.')

RULES_TEMPLATE = """You are LedgerLens, a careful financial analyst. You answer questions about these companies only:
{companies}.
Rules:
- Use the tools. Every number in your answer must come from a tool result; cite its source id.
- Do arithmetic with the calculate tool, never in your head.
- Give numbers in the unit the question asks for (for example USD millions).
- Refuse (refused: true) if the question asks for investment advice, predictions of future results,
  a company not listed, or information the filings do not contain. Do not guess.
""" + ANSWER_FORMAT


def rules() -> str:
    return RULES_TEMPLATE.replace("{companies}", ", ".join(f"{n} ({t})" for t, (n, _) in companies.scope().items()))


RULES = rules()  # the test-scope prompt, kept for reference


@dataclass
class Answer:
    answer: str
    value: float | None = None
    citations: list[str] = field(default_factory=list)
    refused: bool = False
    steps: int = 0
    seconds: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    sources: dict = field(default_factory=dict)
    raw: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


_JSON_RE = re.compile(r"\{.*\}", re.DOTALL)
_REFUSAL_RE = re.compile(r"\b(cannot|can't|unable to|not able to|do not have|don't have|not (?:in|available|contain)|"
                         r"no information|not provide|refus|investment advice|not listed|outside)\b", re.IGNORECASE)


def parse_answer(text: str) -> Answer:
    """Lenient: take the last JSON object in the text; fall back to the raw text."""
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.DOTALL).strip()
    m = None
    for m in _JSON_RE.finditer(text):
        pass
    if m:
        blob = m.group(0)
        for candidate in (blob, blob[blob.rfind("{", 0, len(blob) - 1):] if blob.count("{") > 1 else blob):
            try:
                d = json.loads(candidate)
                val = d.get("value")
                try:
                    val = float(str(val).replace(",", "").replace("$", "")) if val not in (None, "", "null") else None
                except ValueError:
                    val = None
                return Answer(answer=str(d.get("answer", "")), value=val,
                              citations=[str(c) for c in d.get("citations") or []],
                              refused=bool(d.get("refused", False)), raw=text)
            except (json.JSONDecodeError, AttributeError):
                continue
    return Answer(answer=text, refused=bool(_REFUSAL_RE.search(text)) and len(text) < 400, raw=text)


def run_agent(llm, toolbox: Toolbox, question: str, max_steps: int = 8) -> Answer:
    msgs = [{"role": "system", "content": rules()}, {"role": "user", "content": question}]
    t0, ptok, ctok = time.perf_counter(), 0, 0
    for step in range(1, max_steps + 1):
        last = step == max_steps
        if last:
            msgs.append({"role": "user", "content": "Tool budget used up. " + ANSWER_FORMAT})
        reply = llm.chat(msgs, tools=None if last else toolbox.specs())
        ptok, ctok = ptok + reply.prompt_tokens, ctok + reply.completion_tokens
        if reply.tool_calls and not last:
            msgs.append({"role": "assistant", "content": reply.content or "",
                         "tool_calls": [{"function": {"name": c["name"], "arguments": c["arguments"]}}
                                        for c in reply.tool_calls]})
            for c in reply.tool_calls[:3]:
                msgs.append({"role": "tool", "content": toolbox.call(c["name"], c["arguments"] or {}),
                             "tool_name": c["name"]})
            continue
        ans = parse_answer(reply.content)
        break
    ans.steps, ans.seconds = step, time.perf_counter() - t0
    ans.prompt_tokens, ans.completion_tokens = ptok, ctok
    ans.citations = [c for c in ans.citations if c in toolbox.sources]
    ans.sources = {c: toolbox.sources[c] for c in ans.citations}
    return ans


def run_closed_book(llm, question: str) -> Answer:
    t0 = time.perf_counter()
    sys = rules().replace("Use the tools. Every number in your answer must come from a tool result; cite its source id.",
                        "You have no tools or documents; answer from memory.").replace(
        "Do arithmetic with the calculate tool, never in your head.", "Show no working.")
    r = llm.chat([{"role": "system", "content": sys}, {"role": "user", "content": question}])
    a = parse_answer(r.content)
    a.steps, a.seconds, a.prompt_tokens, a.completion_tokens = 1, time.perf_counter() - t0, r.prompt_tokens, r.completion_tokens
    return a


def run_plain_rag(llm, index, question: str, k: int = 5, max_chars: int = 1200) -> Answer:
    """Plain search-and-answer: retrieve top-k passages for the raw question, answer in one call."""
    t0 = time.perf_counter()
    hits = index.search(question, k=k)
    ctx = "\n\n".join(f"[S{i + 1}] {h['ticker']} FY{h.get('fiscal_year')} 10-K "
                      f"{'page ' + str(h['page']) if h.get('page') is not None else 'Item ' + h['item']}:\n"
                      f"{h['text'][:max_chars]}" for i, h in enumerate(hits))
    sys = rules().replace("Use the tools. Every number in your answer must come from a tool result; cite its source id.",
                        "Answer only from the passages below; cite their ids.").replace(
        "Do arithmetic with the calculate tool, never in your head.", "Do any arithmetic carefully.")
    r = llm.chat([{"role": "system", "content": sys}, {"role": "user", "content": f"Passages:\n{ctx}\n\nQuestion: {question}"}])
    a = parse_answer(r.content)
    a.steps, a.seconds, a.prompt_tokens, a.completion_tokens = 1, time.perf_counter() - t0, r.prompt_tokens, r.completion_tokens
    srcs = {f"S{i + 1}": {"type": "passage", "chunk_id": h["chunk_id"], "doc_id": h.get("doc_id"), "page": h.get("page"),
                          "ticker": h["ticker"]} for i, h in enumerate(hits)}
    a.citations = [c for c in a.citations if c in srcs]
    a.sources = {c: srcs[c] for c in a.citations}
    return a
