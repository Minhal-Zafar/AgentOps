"""Celery worker: advances runs off the request thread. Run state lives in Postgres, so a task
only needs an id.

  uv run celery -A agentops.worker worker --pool=solo --loglevel=info

--pool=solo runs one task at a time (Celery's default pool doesn't work on Windows). The Gemini rate
limit is shared through Redis, so more workers on another machine stay under the free tier too.
"""
import os

from celery import Celery

app = Celery("agentops", broker=os.getenv("REDIS_URL", "redis://localhost:6379/0"))
app.conf.task_acks_late = True  # a task lost in a worker crash is redelivered, not dropped

_runner = None


def runner():
    global _runner
    if _runner is None:
        from .runner import Runner

        _runner = Runner()
    return _runner


@app.task
def begin_run(run_id: int):
    runner().begin(run_id)


@app.task
def resume_run(approval_id: int):
    runner().resume(approval_id)
