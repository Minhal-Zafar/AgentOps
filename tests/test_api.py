"""API auth, run creation and the 409 on a second decision (needs Postgres; skipped otherwise)."""
import psycopg
import pytest
from fastapi.testclient import TestClient

from agentops import api, store

try:
    psycopg.connect(store.DSN, connect_timeout=2).close()
except psycopg.OperationalError:
    pytest.skip("Postgres not running", allow_module_level=True)

KEY = {"X-API-Key": "test-key"}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("AGENTOPS_API_KEY", "test-key")
    queued = []
    monkeypatch.setattr(api.begin_run, "delay", lambda *a: queued.append(("begin", *a)))
    monkeypatch.setattr(api.resume_run, "delay", lambda *a: queued.append(("resume", *a)))
    yield TestClient(api.app), queued
    with store.connect() as conn:
        conn.execute("delete from runs where task like 'pytest%'")


def test_every_endpoint_needs_the_key(client):
    c, _ = client
    assert c.get("/runs").status_code == 401
    assert c.post("/approvals/1/approve", headers={"X-API-Key": "wrong"}).status_code == 401


def test_create_run_queues_it(client):
    c, queued = client
    r = c.post("/runs", json={"task": "pytest: web is down"}, headers=KEY)
    assert r.status_code == 202 and queued == [("begin", r.json()["id"])]
    assert c.get(f"/runs/{r.json()['id']}", headers=KEY).json()["task"] == "pytest: web is down"


def test_second_decision_is_rejected(client):
    c, queued = client
    run_id = c.post("/runs", json={"task": "pytest: decide twice"}, headers=KEY).json()["id"]
    with store.connect() as conn:
        ap = store.request_approval(conn, run_id, "scale", {"replicas": 0})
    assert c.post(f"/approvals/{ap}/deny", json={"by": "alice"}, headers=KEY).status_code == 202
    assert c.post(f"/approvals/{ap}/approve", headers=KEY).status_code == 409
    assert queued[-1] == ("resume", ap) and len([q for q in queued if q[0] == "resume"]) == 1
