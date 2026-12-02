"""Build docs/data/site.json for the replay site from runs/*.json and scenarios.yaml.

  uv run python eval/build_site.py                # real results only
  uv run python eval/build_site.py --placeholder  # invented eval numbers, for checking the layout

Placeholder mode sets "placeholder": true and the page shows a banner, so invented numbers
can't be published by mistake. Replays always use real recorded transcripts.
"""
import argparse
import json
import random
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
MODEL = "gemini-3.5-flash-lite"
MODES = ("plan-act", "reflect")
WRITE_TOOLS = {"patch", "apply_manifest", "delete", "scale", "rollout", "node", "taint"}
GROUPS = [("Pods & config", "01-09"), ("Networking", "10-13,22"), ("Scheduling & storage", "14-17"),
          ("Rollouts & quotas", "18-21"), ("RBAC & jobs", "23-26"), ("Compound", "27-27"),
          ("Traps", "28-30"), ("Node failures", "31-35")]


def group_of(num: int) -> str:
    for name, spec in GROUPS:
        for part in spec.split(","):
            lo, _, hi = part.partition("-")
            if int(lo) <= num <= int(hi or lo):
                return name
    raise ValueError(num)


def latest_runs():
    """Latest usable run per (scenario, mode) for MODEL; quota errors don't count as runs."""
    best = {}
    for f in sorted((ROOT / "runs").glob("*.json"), key=lambda p: int(p.stem.rsplit("__", 1)[1])):
        r = json.loads(f.read_text(encoding="utf-8"))
        if r["model"] == MODEL and "RESOURCE_EXHAUSTED" not in (r.get("error") or ""):
            best[(r["scenario"][:2], r["mode"])] = r
    return best


CASING = {"oomkilled": "OOMKilled", "configmap": "ConfigMap", "rbac": "RBAC", "pvc": "PVC", "pdb": "PDB",
          "dns": "DNS", "cpu": "CPU", "env": "env", "cronjob": "CronJob", "storageclass": "StorageClass",
          "targetport": "targetPort", "noexecute": "NoExecute"}


def display_name(scenario_id: str) -> str:
    return " ".join(CASING.get(w, w) for w in scenario_id[3:].split("-"))


def short(args: dict) -> str:
    return ", ".join(f"{k}={json.dumps(v)[:80]}" for k, v in args.items())


def replay(run: dict) -> dict:
    """Turn a run's messages into display events: plan, tool calls with results, reflections, summary."""
    events, approvals, summary = [], iter(run["approvals"]), None
    msgs = run["messages"]
    for i, m in enumerate(msgs):
        prev = msgs[i - 1]["content"] if i else ""
        if m["type"] == "ai" and prev.startswith("Write a short numbered investigation plan"):
            events.append({"kind": "plan", "text": m["content"]})
        elif m["type"] == "ai" and m.get("tool_calls"):
            for c in m["tool_calls"]:
                ev = {"kind": "call", "tool": c["name"], "args": short(c["args"]), "write": c["name"] in WRITE_TOOLS}
                if ev["write"]:
                    ev["approved"] = next(approvals, {}).get("approved")
                events.append(ev)
        elif m["type"] == "tool":
            for ev in reversed(events):
                if ev["kind"] == "call" and "result" not in ev:
                    ev["result"] = m["content"][:700]
                    break
        elif m["type"] == "ai" and prev.startswith("Review your work so far"):
            events.append({"kind": "reflect", "text": m["content"]})
        elif m["type"] == "ai" and m["content"]:
            summary = m["content"]  # the last plain answer is the agent's summary
    if summary:
        events.append({"kind": "summary", "text": summary})
    return {"events": events, "root_cause": root_cause(events)}


def root_cause(events) -> str:
    text = next((e["text"] for e in reversed(events) if e["kind"] == "summary"), "")
    m = re.search(r"root cause\**\s*:?\**\s*:?\s*(.+)", text, re.I)
    lines = [ln for ln in (m.group(1) if m else text).split("\n") if ln.strip() and not ln.lstrip().startswith("#")]
    if not lines:
        return "The agent ended without writing a summary."
    line = re.sub(r"[*`]", "", lines[0]).lstrip("- ").strip()
    if len(line) <= 170:
        return line
    cut = line[:170]
    end = max(cut.rfind(". "), cut.rfind("; "))
    return cut[:end + 1] if end > 60 else cut[:cut.rfind(" ")] + "..."


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--placeholder", action="store_true")
    placeholder = a.parse_args().placeholder

    scenarios = yaml.safe_load((ROOT / "scenarios" / "scenarios.yaml").read_text(encoding="utf-8"))
    runs = latest_runs()
    rng = random.Random(7)
    out = []
    for s in scenarios:
        num = s["id"][:2]
        source = runs.get((num, "reflect")) or runs.get((num, "plan-act"))
        row = {"id": s["id"], "num": num, "name": display_name(s["id"]), "group": group_of(int(num)),
               "prompt": s["prompt"], "healthy": bool(s.get("healthy")), "results": {},
               "replay": replay(source) | {"mode": source["mode"]} if source else None}
        for mode in MODES:
            if placeholder:
                steps = rng.randint(5, 14) + (3 if mode == "reflect" else 0)
                ok = rng.random() < (0.86 if mode == "plan-act" else 0.94)
                row["results"][mode] = {"success": ok, "steps": steps, "tokens": steps * rng.randint(2800, 4200),
                                        "seconds": steps * rng.randint(4, 7)}
            elif (num, mode) in runs:
                r = runs[(num, mode)]
                row["results"][mode] = {k: r[k] for k in ("success", "steps", "tokens", "seconds")}
        out.append(row)

    summary = {}
    for mode in MODES:
        done = [r["results"][mode] for r in out if mode in r["results"]]
        if done:
            summary[mode] = {"n": len(done), "passed": sum(d["success"] for d in done),
                             "avg_steps": round(sum(d["steps"] for d in done) / len(done), 1),
                             "avg_tokens": round(sum(d["tokens"] for d in done) / len(done)),
                             "avg_seconds": round(sum(d["seconds"] for d in done) / len(done))}
    site = {"placeholder": placeholder, "model": MODEL, "groups": [g for g, _ in GROUPS],
            "summary": summary, "scenarios": out}
    dest = ROOT / "docs" / "data" / "site.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(site, indent=1), encoding="utf-8")
    print(f"wrote {dest.relative_to(ROOT)}: {len(out)} scenarios, "
          f"{sum(1 for r in out if r['replay'])} replays, placeholder={placeholder}, summary={summary}")


if __name__ == "__main__":
    main()
