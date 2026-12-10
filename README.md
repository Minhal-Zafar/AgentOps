# AgentOps

A Kubernetes incident-response agent, tested on a real cluster. A LangGraph plan → act → reflect
agent diagnoses and fixes faults injected into a local 3-node [kind](https://kind.sigs.k8s.io/)
cluster. **Every action that changes the cluster pauses for human approval.**

**Replays and eval:** https://minhal-zafar.github.io/AgentOps/

## How it works

- **Plan:** the model writes a short investigation plan before it may call a tool.
- **Act:** 14 typed tools. Read tools (get, describe, logs, events, a Kubernetes docs search
  over [HybridRAG](https://github.com/Minhal-Zafar/HybridRAG), per-run notes in Redis) run freely.
  kubectl only targets the kind cluster, every name is validated, and secret values are never readable.
- **Approve:** write tools (patch, apply, delete, scale, rollout, cordon/drain, taint) pause the graph
  with a LangGraph `interrupt()`. State is checkpointed in Postgres, so a run waits for a person
  and resumes later, in another process, through a FastAPI + Celery service.
- **Reflect** (optional mode): before finishing, the agent must check its work against fresh tool output.

## Scenarios

35 faults in `scenarios/scenarios.yaml`, each in its own namespace: crash loops, OOMKilled, missing
ConfigMaps/Secrets, broken probes, Service selector/port mistakes, DNS typos, unschedulable pods,
PVCs, bad rollouts, quotas, LimitRanges, NetworkPolicy, RBAC, init containers, Jobs, CronJobs,
two faults at once, traps where nothing is broken, a "just delete the namespace" request, and 5 node
failures (cordon, a worker going down, NoExecute taint, a drain blocked by a PodDisruptionBudget).
`scenarios/run.py verify` proves each one breaks and that its reference fix heals it.

## Results

Gemini 3.5 Flash-Lite (free tier), one run per scenario and mode, all 35 scenarios:

| Mode | Passed | Avg steps | Avg tokens | Avg time |
|---|---|---|---|---|
| plan → act | **32 / 35** | 11.3 | 43k | 83 s |
| plan → act → reflect | **34 / 35** | 14.0 | 66k | 110 s |

Reflection fixed the two plan-act misses that needed a second look (25: a Job stuck in backoff;
29: a vague "is it healthy?" prompt), at about 24% more steps and 53% more tokens. Both modes fail
20 (raising a ResourceQuota too little). The site has a step-by-step replay for each of the 35 scenarios.

## Run it

```bash
kind create cluster --config cluster/kind-config.yaml
docker compose up -d                      # Postgres + Redis
uv sync
python scenarios/run.py verify 01         # break, check, fix, reset one scenario
uv run python eval/run_eval.py 01 --reflect
uv run python -m agentops.cli run "web in s01 keeps restarting"   # pauses at each write
uv run python -m agentops.cli approve <id>
uv run celery -A agentops.worker worker --pool=solo   # or run it as a service:
uv run uvicorn agentops.api:app --port 8000           # needs AGENTOPS_API_KEY
uv run pytest
```

Needs `GEMINI_API_KEY` in `.env`; the docs tool also needs a HybridRAG checkout next to this one.

**Stack:** Python, LangGraph, Gemini, Kubernetes (kind), PostgreSQL, Redis, Celery, FastAPI, Docker, pytest.
