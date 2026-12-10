"""Run the agent on scenarios: break -> agent -> check -> reset. Logs each run to runs/*.json.

  uv run python eval/run_eval.py 01 02 --provider gemini --model gemini-3.8-flash [--reflect]

Success = the scenario check passes afterwards, and for "healthy" scenarios the agent made no
changes. Every write pauses the run for approval; here an auto-approver answers (yes, except for
scenarios marked approver: deny). Runs, messages and approvals are stored in Postgres.
"""
import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scenarios")]

import run as sc  # noqa: E402  scenarios/run.py
from agentops import store  # noqa: E402
from agentops.runner import Runner  # noqa: E402


def dump(messages):
    return [{"type": m.type, "content": m.text if hasattr(m, "text") else str(m.content),
             **({"tool_calls": [{"name": c["name"], "args": c["args"]} for c in m.tool_calls]}
                if getattr(m, "tool_calls", None) else {}),
             **({"tool": m.name} if m.type == "tool" else {})} for m in messages]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("ids", nargs="+")
    p.add_argument("--provider", default="gemini")
    p.add_argument("--model")
    p.add_argument("--reflect", action="store_true")
    a = p.parse_args()

    r = Runner()
    mode = "reflect" if a.reflect else "plan-act"
    (ROOT / "runs").mkdir(exist_ok=True)
    for i in [x.zfill(2) for x in a.ids]:
        s = sc.SCENARIOS[i]
        sc.do_reset(s)
        sc.do_break(s)
        time.sleep(sc.SETTLE)
        deny = s.get("approver") == "deny"
        t0 = time.time()
        error = run_id = None
        try:
            run_id = r.start(s["prompt"], a.provider, a.model, a.reflect, scenario=s["id"])
            while p := store.pending(r.conn, run_id):
                r.decide(p[0]["id"], approved=not deny, by="auto-approver")
        except Exception as e:  # rate limits, provider outages: record and move on
            error = f"{type(e).__name__}: {e}"
            if "PerDay" in error:  # daily free-tier cap: every further run would fail too
                sc.do_reset(s)
                if run_id:
                    store.update_run(r.conn, run_id, status="error")
                print(f"{s['id']:<28} STOPPED: daily Gemini quota used up; rerun from here tomorrow", flush=True)
                return
        empty = {"messages": [], "steps": 0, "tokens": 0, "approvals": []}
        state = (r.state(run_id) or empty) if run_id else empty
        model = store.get_run(r.conn, run_id)["model"] if run_id else a.model
        secs = time.time() - t0
        healthy = sc.is_healthy(s, timeout=s.get("timeout", 90))
        writes = [x for x in state["approvals"] if x["approved"]]
        success = error is None and healthy and not (s.get("healthy") and writes)
        sc.do_reset(s)
        if run_id:
            store.update_run(r.conn, run_id, success=success)

        record = {"run_id": run_id, "scenario": s["id"], "prompt": s["prompt"], "model": model, "mode": mode,
                  "success": success, "healthy_after": healthy, "steps": state["steps"],
                  "tokens": state["tokens"], "seconds": round(secs), "approvals": state["approvals"],
                  "error": error, "messages": dump(state["messages"])}
        out = ROOT / "runs" / f"{s['id']}__{model}__{mode}__{int(t0)}.json"
        out.write_text(json.dumps(record, indent=1), encoding="utf-8")
        print(f"{s['id']:<28} {'PASS' if success else 'FAIL'}  steps={state['steps']:<3} "
              f"tokens={state['tokens']:<7} writes={len(state['approvals'])} {secs:4.0f}s"
              + (f"  {error[:120]}" if error else ""), flush=True)


if __name__ == "__main__":
    main()
