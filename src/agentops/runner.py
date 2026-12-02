"""Start and resume agent runs. Graph state is checkpointed in Postgres (thread_id = run id), so a
run can stop at an approval, wait for a human, and resume later in another process."""
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.types import Command

from . import store
from .graph import RECURSION_LIMIT, build, initial_state
from .llm import get_llm, resolve_model


class Runner:
    def __init__(self):
        self.conn = store.connect()
        self.saver = PostgresSaver(self.conn)  # needs autocommit + dict_row, which store.connect sets
        self.saver.setup()

    def _graph(self, run):
        return build(get_llm(run["provider"], run["model"]), reflect=run["reflect"], checkpointer=self.saver)

    def _config(self, run_id):
        return {"configurable": {"thread_id": str(run_id)}, "recursion_limit": RECURSION_LIMIT}

    def create(self, task, provider="gemini", model=None, reflect=False, scenario=None) -> int:
        return store.create_run(self.conn, task, provider, resolve_model(provider, model), reflect, scenario)

    def begin(self, run_id):
        run = store.get_run(self.conn, run_id)
        if self._graph(run).get_state(self._config(run_id)).values:
            return  # already started (e.g. a task redelivered after a worker crash)
        self._advance(run_id, initial_state(run["task"]))

    def start(self, task, provider="gemini", model=None, reflect=False, scenario=None) -> int:
        run_id = self.create(task, provider, model, reflect, scenario)
        self.begin(run_id)
        return run_id

    def decide(self, approval_id, approved: bool, by: str, reason=None) -> int:
        """Record a human decision and continue the run until its next pause or the end."""
        store.decide(self.conn, approval_id, approved, by, reason)
        return self.resume(approval_id)

    def resume(self, approval_id) -> int:
        """Continue a run after its approval was decided (by decide, or by the API)."""
        ap = self.conn.execute("select run_id, status from approvals where id = %s", (approval_id,)).fetchone()
        run_id, approved = ap["run_id"], ap["status"] == "approved"
        try:
            self._advance(run_id, Command(resume={"approved": approved}))
        except Exception:
            # checkpoint is intact; reopen the approval so deciding again retries the resume
            self.conn.execute("update approvals set status = 'pending', decided_by = null, decided_at = null "
                              "where id = %s", (approval_id,))
            store.update_run(self.conn, run_id, status="waiting")
            raise
        return run_id

    def _advance(self, run_id, inp):
        run = store.get_run(self.conn, run_id)
        graph, config = self._graph(run), self._config(run_id)
        store.update_run(self.conn, run_id, status="running")
        try:
            graph.invoke(inp, config)
        except Exception as e:  # provider outage, rate limit: keep the checkpoint, mark the run
            store.update_run(self.conn, run_id, status="error", error=f"{type(e).__name__}: {e}"[:2000])
            raise
        snap = graph.get_state(config)
        v = snap.values
        store.log_messages(self.conn, run_id, v["messages"])
        waiting = [i for t in snap.tasks for i in t.interrupts]
        if waiting:
            store.request_approval(self.conn, run_id, waiting[0].value["tool"], waiting[0].value["args"])
            store.update_run(self.conn, run_id, status="waiting", steps=v["steps"], tokens=v["tokens"])
        else:
            store.update_run(self.conn, run_id, status="done", steps=v["steps"], tokens=v["tokens"])

    def state(self, run_id):
        run = store.get_run(self.conn, run_id)
        return self._graph(run).get_state(self._config(run_id)).values
