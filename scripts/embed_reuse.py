"""Embed data_dev, reusing the vectors already computed for the identical chunks in data/."""
import json
import time
from pathlib import Path

import numpy as np

from ledgerlens.llm import OllamaEmbedder

out = Path("data_dev/vectors.npy")
if not out.exists():
    load = lambda p: [json.loads(l) for l in open(p, encoding="utf-8")]
    old, old_v = load("data/chunks.jsonl"), np.load("data/vectors.npy")
    assert len(old) == len(old_v)
    have = {(c["chunk_id"], c["text"]): i for i, c in enumerate(old)}
    chunks = load("data_dev/chunks.jsonl")
    vecs = np.zeros((len(chunks), old_v.shape[1]), dtype=old_v.dtype)
    todo = []
    for i, c in enumerate(chunks):
        j = have.get((c["chunk_id"], c["text"]))
        if j is None:
            todo.append(i)
        else:
            vecs[i] = old_v[j]
    t0, embed = time.time(), OllamaEmbedder()
    for s in range(0, len(todo), 64):
        part = todo[s:s + 64]
        vecs[part] = embed([chunks[i]["text"] for i in part])
    assert np.isfinite(vecs).all() and (np.linalg.norm(vecs, axis=1) > 0).all()
    tmp = out.with_name("vectors_tmp.npy")
    np.save(tmp, vecs)
    tmp.replace(out)
    print(f"{len(chunks) - len(todo)} reused, {len(todo)} embedded in {time.time() - t0:.0f}s", flush=True)
