"""Approval flow through Postgres (needs `docker compose up -d`; skipped otherwise)."""
import psycopg
import pytest
from langchain_core.messages import AIMessage

from agentops import runner, store, tools
from test_approval_gate import FakeLLM

try:
    psycopg.connect(store.DSN, connect_timeout=2).close()
except psycopg.OperationalError:
    pytest.skip("Postgres not running", allow_module_level=True)

SCALE = {"name": "scale", "id": "c1", "args": {"kind": "deployment", "name": "web", "namespace": "s99", "replicas": 1}}


class Scripted(FakeLLM):
    """Plays a shared script across the fresh model the runner builds on every resume; raises Exception items."""
    script: object  # one shared iterator; a list field would be copied per instance

    def _generate(self, *a, **k):
        item = next(self.script)
        if isinstance(item, Exception):
            raise item
        self.messages = iter([item])
        return super()._generate(*a, **k)


@pytest.fixture
def make_runner(monkeypatch):
    monkeypatch.setattr(tools, "kubectl", lambda *a, **k: "scaled")
    made = []

    def make(script):
        it = iter(script)
        monkeypatch.setattr(runner, "get_llm", lambda *a, **k: Scripted(messages=iter([]), script=it))
        r = runner.Runner()
        made.append(r)
        return r
    yield make
    for r in made:
        r.conn.execute("delete from runs where task = 'pytest'")


def test_pause_decide_resume_and_no_double_decision(make_runner):
    r = make_runner([AIMessage("plan"), AIMessage("", tool_calls=[SCALE]), AIMessage("done")])
    rid = r.start("pytest", model="fake")
    assert store.get_run(r.conn, rid)["status"] == "waiting"
    ap = store.pending(r.conn, rid)[0]["id"]
    r.decide(ap, True, "tester")
    assert store.get_run(r.conn, rid)["status"] == "done"
    assert r.state(rid)["messages"][-1].text == "done"
    with pytest.raises(ValueError):
        r.decide(ap, False, "someone else")


def test_failed_resume_reopens_the_approval(make_runner):
    r = make_runner([AIMessage("plan"), AIMessage("", tool_calls=[SCALE]), RuntimeError("503"), AIMessage("done")])
    rid = r.start("pytest", model="fake")
    ap = store.pending(r.conn, rid)[0]["id"]
    with pytest.raises(RuntimeError):
        r.decide(ap, True, "tester")
    assert store.get_run(r.conn, rid)["status"] == "waiting" and store.pending(r.conn, rid)
    r.decide(ap, True, "tester")
    assert store.get_run(r.conn, rid)["status"] == "done"
    assert [a["status"] for a in store.approvals(r.conn, rid)] == ["approved"]
