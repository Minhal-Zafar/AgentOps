"""Redis notes, shared rate limit and docs cache (needs `docker compose up -d`; skipped otherwise)."""
import time
import uuid

import pytest
import redis

from agentops import docs_tool, memory, tools

try:
    memory.R.ping()
except redis.exceptions.ConnectionError:
    pytest.skip("Redis not running", allow_module_level=True)


def cfg(run_id):
    return {"configurable": {"thread_id": run_id}}


def test_notes_are_per_run_and_expire():
    a, b = f"test-{uuid.uuid4()}", f"test-{uuid.uuid4()}"
    tools.remember.invoke({"note": "root cause: bad args"}, cfg(a))
    assert tools.recall.invoke({}, cfg(a)) == "- root cause: bad args"
    assert tools.recall.invoke({}, cfg(b)) == "no notes yet"
    assert 0 < memory.R.ttl(memory._notes(a)) <= memory.NOTES_TTL
    memory.R.delete(memory._notes(a))


def test_notes_outside_a_run_are_refused():
    with pytest.raises(ValueError):
        tools.recall.invoke({})


def test_rate_limit_spaces_calls_even_across_limiters():
    key = f"test-{uuid.uuid4()}"
    first, second = memory.RedisRateLimiter(key, rpm=300), memory.RedisRateLimiter(key, rpm=300)  # 0.2s gap
    t0 = time.monotonic()
    first.acquire(), second.acquire(), first.acquire()
    assert time.monotonic() - t0 >= 0.38  # 3 calls need 2 gaps, wherever they come from
    memory.R.delete(f"agentops:rate:{key}")


def test_docs_lookups_are_cached(monkeypatch):
    calls = []
    hit = [{"title": "Pods", "url": "https://kubernetes.io/docs/pods", "text": "A Pod is ..."}]
    monkeypatch.setattr(docs_tool, "_search", lambda q: calls.append(q) or hit)
    q = f"pytest {uuid.uuid4()}"
    assert "kubernetes.io/docs/pods" in docs_tool.docs.invoke({"query": q})
    docs_tool.docs.invoke({"query": q.upper() + "  "})  # same query after normalising
    assert len(calls) == 1
    for k in memory.R.scan_iter("agentops:docs:*"):
        if memory.R.get(k) and "A Pod is ..." in memory.R.get(k):
            memory.R.delete(k)
