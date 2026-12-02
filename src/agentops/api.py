"""HTTP API for runs and approvals. Every request needs the X-API-Key header (AGENTOPS_API_KEY),
because approving a write changes the cluster.

  uv run uvicorn agentops.api:app --host 127.0.0.1 --port 8000
"""
import os
import secrets
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from . import store
from .llm import resolve_model
from .worker import begin_run, resume_run


def require_key(x_api_key: str = Header("")):
    key = os.getenv("AGENTOPS_API_KEY", "")
    if not key or not secrets.compare_digest(x_api_key, key):
        raise HTTPException(401, "missing or wrong X-API-Key")


app = FastAPI(title="AgentOps", dependencies=[Depends(require_key)])


def db():
    conn = store.connect()
    try:
        yield conn
    finally:
        conn.close()


class NewRun(BaseModel):
    task: str = Field(min_length=5, max_length=2000)
    provider: Literal["gemini"] = "gemini"
    model: str | None = Field(None, pattern=r"^[a-z0-9.\-]{1,64}$")
    reflect: bool = False


class Decision(BaseModel):
    by: str = Field("api", max_length=100)
    reason: str | None = Field(None, max_length=500)


@app.post("/runs", status_code=202)
def create_run(body: NewRun, conn=Depends(db)):
    run_id = store.create_run(conn, body.task, body.provider, resolve_model(body.provider, body.model), body.reflect)
    begin_run.delay(run_id)
    return {"id": run_id, "status": "running"}


@app.get("/runs")
def list_runs(conn=Depends(db)):
    return conn.execute("select id, scenario, task, model, reflect, status, success, steps, tokens, started_at "
                        "from runs order by id desc limit 50").fetchall()


@app.get("/runs/{run_id}")
def get_run(run_id: int, conn=Depends(db)):
    run = store.get_run(conn, run_id)
    if run is None:
        raise HTTPException(404, "no such run")
    msgs = conn.execute("select seq, type, content, tool, tool_calls from messages where run_id = %s order by seq",
                        (run_id,)).fetchall()
    return {**run, "approvals": store.approvals(conn, run_id), "messages": msgs}


@app.get("/approvals")
def pending_approvals(conn=Depends(db)):
    return store.pending(conn)


def _decide(approval_id, approved, body, conn):
    try:
        store.decide(conn, approval_id, approved, body.by, body.reason)
    except ValueError:
        raise HTTPException(409, "approval is not pending (already decided, or no such id)")
    resume_run.delay(approval_id)
    return {"id": approval_id, "status": "approved" if approved else "denied"}


@app.post("/approvals/{approval_id}/approve", status_code=202)
def approve(approval_id: int, body: Decision = Decision(), conn=Depends(db)):
    return _decide(approval_id, True, body, conn)


@app.post("/approvals/{approval_id}/deny", status_code=202)
def deny(approval_id: int, body: Decision = Decision(), conn=Depends(db)):
    return _decide(approval_id, False, body, conn)
