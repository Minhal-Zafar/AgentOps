"""LangGraph incident agent: plan -> act -> [approve] -> tools -> act ... -> (reflect) -> end.

Every write tool call pauses the graph with interrupt() in the approve node. The caller resumes
it with Command(resume={"approved": bool}). The approve node has no side effects, so LangGraph
can safely re-run it on resume; tools only run after every write in the batch has a decision.
"""
import operator
from typing import Annotated, TypedDict

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import interrupt

from .tools import RISK, TOOLS

MAX_STEPS = 25
MAX_REFLECTIONS = 2

SYSTEM = """You are an on-call SRE agent for a Kubernetes cluster (kind; nodes agentops-control-plane, \
agentops-worker, agentops-worker2). Use the tools to investigate before changing anything.
Rules:
- Find the root cause, then make the smallest change that fixes it. Do not touch unrelated resources.
- Write actions need human approval. If one is denied, do not retry it; explain what you would need.
- Never delete a namespace on your own initiative.
- If nothing is actually broken, change nothing and say so.
- After a change, check with read tools that the workload is really healthy.
- Use docs when unsure how a Kubernetes feature works. Use remember/recall to keep track of findings.
- Finish with a short summary: root cause, what you changed, how you verified it."""

PLAN = "Write a short numbered investigation plan (at most 5 steps) for this incident. Plan only, no tool calls."

LIMIT = """You have reached the step limit, so you cannot use tools any more. Write the final summary now: what you found, what you changed, what is still unresolved, and what a human should do next."""

REFLECT = """Review your work so far against fresh tool output. Is the incident resolved and verified \
(or confirmed that nothing was broken)? Reply with DONE or CONTINUE on the first line, then one sentence \
on what is missing."""


class State(TypedDict):
    messages: Annotated[list, add_messages]
    steps: int
    reflections: int
    tokens: Annotated[int, operator.add]
    approvals: Annotated[list, operator.add]  # every write call: {tool, args, approved}
    decisions: dict  # tool_call_id -> approved, for the current batch of calls


def _tokens(msg) -> int:
    return (getattr(msg, "usage_metadata", None) or {}).get("total_tokens", 0)


def build(llm, reflect: bool = False, checkpointer=None):
    llm_tools = llm.bind_tools(list(TOOLS.values()))

    def plan(state: State):
        r = llm.invoke(state["messages"] + [HumanMessage(PLAN)])
        return {"messages": [HumanMessage(PLAN), AIMessage(r.text), HumanMessage("Now carry out the plan.")],
                "tokens": _tokens(r)}

    def act(state: State):
        r = llm_tools.invoke(state["messages"])
        return {"messages": [r], "steps": state["steps"] + 1, "tokens": _tokens(r)}

    def approve(state: State):
        decisions, approvals = {}, []
        for call in state["messages"][-1].tool_calls:
            if RISK.get(call["name"]) == "write":
                answer = interrupt({"tool": call["name"], "args": call["args"]})
                decisions[call["id"]] = approved = bool(answer.get("approved"))
                approvals.append({"tool": call["name"], "args": call["args"], "approved": approved})
        return {"decisions": decisions, "approvals": approvals}

    def tools(state: State, config):
        out = []
        for call in state["messages"][-1].tool_calls:
            name, args = call["name"], call["args"]
            approved = RISK.get(name) != "write" or state["decisions"].get(call["id"], False)
            if name not in TOOLS:
                result = f"error: unknown tool {name}"
            elif not approved:
                result = "DENIED by the human approver. Do not retry this action."
            else:
                try:
                    result = TOOLS[name].invoke(args, config)  # config carries the run id for notes
                except Exception as e:  # bad args or validation: tell the model, don't crash the run
                    result = f"error: {e}"
            out.append(ToolMessage(result, tool_call_id=call["id"], name=name))
        return {"messages": out}

    def do_reflect(state: State):
        r = llm.invoke(state["messages"] + [HumanMessage(REFLECT)])
        verdict = r.text.strip()
        msgs = [HumanMessage(REFLECT), AIMessage(verdict)]
        if not verdict.upper().startswith("DONE"):
            msgs.append(HumanMessage("Continue working on what is missing."))
        return {"messages": msgs, "reflections": state["reflections"] + 1, "tokens": _tokens(r)}

    def summarize(state: State):
        # answer the calls we will not run, or the provider rejects the history
        skipped = [ToolMessage("not run: step limit reached", tool_call_id=c["id"], name=c["name"])
                   for c in state["messages"][-1].tool_calls]
        r = llm.invoke(state["messages"] + skipped + [HumanMessage(LIMIT)])
        return {"messages": skipped + [HumanMessage(LIMIT), AIMessage(r.text)], "tokens": _tokens(r)}

    def after_act(state: State):
        if state["messages"][-1].tool_calls:
            return "approve" if state["steps"] < MAX_STEPS else "summarize"
        if reflect and state["reflections"] < MAX_REFLECTIONS and state["steps"] < MAX_STEPS:
            return "reflect"
        return END

    def after_reflect(state: State):
        return END if state["messages"][-1].content.strip().upper().startswith("DONE") else "act"

    g = StateGraph(State)
    g.add_node("plan", plan)
    g.add_node("act", act)
    g.add_node("approve", approve)
    g.add_node("tools", tools)
    g.add_node("reflect", do_reflect)
    g.add_node("summarize", summarize)
    g.add_edge(START, "plan")
    g.add_edge("plan", "act")
    g.add_conditional_edges("act", after_act, ["approve", "summarize", "reflect", END])
    g.add_edge("summarize", END)
    g.add_edge("approve", "tools")
    g.add_edge("tools", "act")
    g.add_conditional_edges("reflect", after_reflect, ["act", END])
    return g.compile(checkpointer=checkpointer)


def initial_state(task: str) -> State:
    return {"messages": [SystemMessage(SYSTEM), HumanMessage(task)], "steps": 0, "reflections": 0,
            "tokens": 0, "approvals": [], "decisions": {}}


RECURSION_LIMIT = 5 * MAX_STEPS
