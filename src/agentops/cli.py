"""Human-in-the-loop from the terminal (step 5 adds the same thing over FastAPI).

  uv run python -m agentops.cli run "web in s01 keeps restarting" [--reflect]
  uv run python -m agentops.cli pending
  uv run python -m agentops.cli approve 7
  uv run python -m agentops.cli deny 7 "too risky"
  uv run python -m agentops.cli show 3
"""
import argparse
import getpass
import json

from . import store
from .runner import Runner


def report(r: Runner, run_id):
    run = store.get_run(r.conn, run_id)
    print(f"run {run_id}: {run['status']}  steps={run['steps']} tokens={run['tokens']}")
    for a in store.pending(r.conn, run_id):
        print(f"  waiting for approval #{a['id']}: {a['tool']} {json.dumps(a['args'])}")
    if run["status"] == "done":
        print("  " + r.state(run_id)["messages"][-1].text.replace("\n", "\n  "))


def main():
    p = argparse.ArgumentParser(prog="agentops")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("run")
    s.add_argument("task")
    s.add_argument("--provider", default="gemini")
    s.add_argument("--model")
    s.add_argument("--reflect", action="store_true")
    sub.add_parser("pending")
    for name in ("approve", "deny"):
        s = sub.add_parser(name)
        s.add_argument("approval_id", type=int)
        s.add_argument("reason", nargs="?")
    s = sub.add_parser("show")
    s.add_argument("run_id", type=int)
    a = p.parse_args()

    r = Runner()
    if a.cmd == "run":
        report(r, r.start(a.task, a.provider, a.model, a.reflect))
    elif a.cmd == "pending":
        for x in store.pending(r.conn):
            print(f"#{x['id']} run {x['run_id']}: {x['tool']} {json.dumps(x['args'])}")
    elif a.cmd in ("approve", "deny"):
        report(r, r.decide(a.approval_id, a.cmd == "approve", by=getpass.getuser(), reason=a.reason))
    elif a.cmd == "show":
        report(r, a.run_id)
        for x in store.approvals(r.conn, a.run_id):
            print(f"  {x['status']:<8} {x['tool']} by {x['decided_by']}  {json.dumps(x['args'])}")


if __name__ == "__main__":
    main()
