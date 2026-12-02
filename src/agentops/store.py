"""Postgres run log: runs, their messages, and every approval request with its decision."""
import os

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

DSN = os.getenv("DATABASE_URL", "postgresql://agentops:agentops@localhost:5432/agentops")

SCHEMA = """
create table if not exists runs (
  id          bigserial primary key,
  scenario    text,
  task        text not null,
  provider    text not null,
  model       text not null,
  reflect     boolean not null,
  status      text not null default 'running',   -- running | waiting | done | error
  success     boolean,
  steps       int,
  tokens      int,
  error       text,
  started_at  timestamptz not null default now(),
  finished_at timestamptz
);
create table if not exists messages (
  run_id     bigint not null references runs(id) on delete cascade,
  seq        int not null,
  type       text not null,
  content    text,
  tool       text,
  tool_calls jsonb,
  created_at timestamptz not null default now(),
  primary key (run_id, seq)
);
create table if not exists approvals (
  id           bigserial primary key,
  run_id       bigint not null references runs(id) on delete cascade,
  tool         text not null,
  args         jsonb not null,
  status       text not null default 'pending',  -- pending | approved | denied
  decided_by   text,
  reason       text,
  requested_at timestamptz not null default now(),
  decided_at   timestamptz
);
create index if not exists approvals_pending on approvals (status) where status = 'pending';
"""


def connect():
    conn = psycopg.connect(DSN, autocommit=True, row_factory=dict_row)
    conn.execute(SCHEMA)
    return conn


def create_run(conn, task, provider, model, reflect, scenario=None) -> int:
    return conn.execute("insert into runs (scenario, task, provider, model, reflect) values (%s,%s,%s,%s,%s) returning id",
                        (scenario, task, provider, model, reflect)).fetchone()["id"]


def get_run(conn, run_id):
    return conn.execute("select * from runs where id = %s", (run_id,)).fetchone()


def update_run(conn, run_id, **fields):
    if fields.get("status") in ("done", "error"):
        fields["finished_at"] = "now()"
    sets = ", ".join(f"{k} = now()" if v == "now()" else f"{k} = %s" for k, v in fields.items())
    conn.execute(f"update runs set {sets} where id = %s", [v for v in fields.values() if v != "now()"] + [run_id])


def log_messages(conn, run_id, messages):
    """Append the messages not stored yet (the graph state only ever grows)."""
    done = conn.execute("select count(*) as n from messages where run_id = %s", (run_id,)).fetchone()["n"]
    for seq, m in enumerate(messages[done:], start=done):
        calls = [{"name": c["name"], "args": c["args"]} for c in getattr(m, "tool_calls", None) or []]
        conn.execute("insert into messages (run_id, seq, type, content, tool, tool_calls) values (%s,%s,%s,%s,%s,%s)",
                     (run_id, seq, m.type, m.text, getattr(m, "name", None) if m.type == "tool" else None,
                      Jsonb(calls) if calls else None))


def request_approval(conn, run_id, tool, args) -> int:
    return conn.execute("insert into approvals (run_id, tool, args) values (%s,%s,%s) returning id",
                        (run_id, tool, Jsonb(args))).fetchone()["id"]


def pending(conn, run_id=None):
    q = "select * from approvals where status = 'pending'" + (" and run_id = %s" if run_id else "") + " order by id"
    return conn.execute(q, (run_id,) if run_id else ()).fetchall()


def decide(conn, approval_id, approved: bool, by: str, reason: str | None = None):
    row = conn.execute("update approvals set status = %s, decided_by = %s, reason = %s, decided_at = now() "
                       "where id = %s and status = 'pending' returning run_id",
                       ("approved" if approved else "denied", by, reason, approval_id)).fetchone()
    if row is None:
        raise ValueError(f"approval {approval_id} is not pending")
    return row["run_id"]


def approvals(conn, run_id):
    return conn.execute("select tool, args, status, decided_by, reason from approvals where run_id = %s order by id",
                        (run_id,)).fetchall()
