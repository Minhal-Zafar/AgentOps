"""Kubernetes docs lookup through HybridRAG (BM25 + vectors -> RRF -> Cohere rerank), cached in Redis.

HybridRAG is imported from its own checkout and loads its own .env (Cohere + Pinecone keys).
Each uncached lookup costs 2 Cohere trial calls (embed + rerank); the cache makes repeats free.
"""
import hashlib
import os
import sys
from pathlib import Path

from langchain_core.tools import tool

from . import memory

HYBRIDRAG = Path(os.getenv("HYBRIDRAG_DIR", Path(__file__).resolve().parents[3] / "HybridRAG"))
TTL = 30 * 24 * 3600  # docs don't change between eval runs


def _search(query: str) -> list[dict]:
    if str(HYBRIDRAG / "src") not in sys.path:
        sys.path.append(str(HYBRIDRAG / "src"))
    from hybridrag.rag import by_id, search

    return [{k: by_id()[i][k] for k in ("title", "url", "text")}
            for i in search(query, "kubernetes", "hybrid+rerank", k=3)]


@tool
def docs(query: str) -> str:
    """Search the official Kubernetes docs. Returns the 3 most relevant excerpts with their URLs.
    Use it when you are unsure how a Kubernetes feature behaves or how to fix something."""
    q = " ".join(query.lower().split())[:300]
    if len(q) < 3:
        raise ValueError("query too short")
    hits = memory.cached("agentops:docs:" + hashlib.sha256(q.encode()).hexdigest()[:24], TTL, lambda: _search(q))
    return "\n\n".join(f"[{h['title']}] {h['url']}\n{h['text'][:1200]}" for h in hits) or "no results"
