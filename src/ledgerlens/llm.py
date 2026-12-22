"""Chat clients. OllamaChat talks to a local Ollama server (free, runs on the laptop GPU).
ScriptedLLM replays canned replies so the agent can be tested offline."""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field

import httpx
import numpy as np


@dataclass
class Reply:
    content: str
    tool_calls: list[dict] = field(default_factory=list)   # [{"name": str, "arguments": dict}]
    prompt_tokens: int = 0
    completion_tokens: int = 0
    seconds: float = 0.0


class OllamaChat:
    def __init__(self, model: str | None = None, base_url: str | None = None, num_ctx: int = 8192,
                 temperature: float = 0.0, think: bool = False, timeout: float = 600):
        self.model = model or os.environ.get("LEDGERLENS_MODEL", "qwen3.5:9b")
        self.base_url = (base_url or os.environ.get("OLLAMA_HOST", "http://localhost:11434")).rstrip("/")
        if not self.base_url.startswith("http"):
            self.base_url = "http://" + self.base_url
        self.options = {"num_ctx": num_ctx, "temperature": temperature}
        self.think = think
        self.http = httpx.Client(timeout=timeout)

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> Reply:
        body = {"model": self.model, "messages": messages, "stream": False, "options": self.options,
                "think": self.think}
        if tools:
            body["tools"] = tools
        t0 = time.perf_counter()
        r = self.http.post(f"{self.base_url}/api/chat", json=body)
        r.raise_for_status()
        data = r.json()
        msg = data.get("message", {})
        calls = []
        for c in msg.get("tool_calls") or []:
            fn = c.get("function", {})
            args = fn.get("arguments", {})
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {}
            calls.append({"name": fn.get("name", ""), "arguments": args})
        return Reply(msg.get("content", "") or "", calls, data.get("prompt_eval_count", 0),
                     data.get("eval_count", 0), time.perf_counter() - t0)


class OllamaEmbedder:
    """Dense embeddings from a small Ollama embedding model (e.g. nomic-embed-text, ~300 MB)."""

    def __init__(self, model: str | None = None, base_url: str | None = None):
        self.model = model or os.environ.get("LEDGERLENS_EMBED_MODEL", "nomic-embed-text")
        self.base_url = (base_url or os.environ.get("OLLAMA_HOST", "http://localhost:11434")).rstrip("/")
        if not self.base_url.startswith("http"):
            self.base_url = "http://" + self.base_url
        self.http = httpx.Client(timeout=600)

    def __call__(self, texts: list[str]) -> np.ndarray:
        r = self.http.post(f"{self.base_url}/api/embed", json={"model": self.model, "input": texts})
        r.raise_for_status()
        return np.asarray(r.json()["embeddings"], dtype=np.float32)


class ScriptedLLM:
    """Returns queued replies in order; records every request for assertions."""

    def __init__(self, replies: list[Reply | str]):
        self.replies = [r if isinstance(r, Reply) else Reply(r) for r in replies]
        self.requests: list[dict] = []
        self.model = "scripted"

    def chat(self, messages, tools=None) -> Reply:
        self.requests.append({"messages": [dict(m) for m in messages], "tools": tools})
        if not self.replies:
            return Reply('{"answer": "no more scripted replies", "refused": false}')
        return self.replies.pop(0)
