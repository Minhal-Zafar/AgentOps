from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from agentops import graph, tools


class FakeLLM(GenericFakeChatModel):
    def bind_tools(self, *_args, **_kw):
        return self


def run_until_pause(monkeypatch):
    calls = []
    monkeypatch.setattr(tools, "kubectl", lambda *a, **k: calls.append(a) or "ok")
    llm = FakeLLM(messages=iter([
        AIMessage("1. look"),  # plan
        AIMessage("", tool_calls=[{"name": "scale", "id": "c1",
                                   "args": {"kind": "deployment", "name": "web", "namespace": "s01", "replicas": 0}}]),
        AIMessage("done"),
    ]))
    g = graph.build(llm, checkpointer=MemorySaver())
    cfg = {"configurable": {"thread_id": "t"}}
    g.invoke(graph.initial_state("scale web down"), cfg)
    return g, cfg, calls


def test_write_pauses_and_denied_write_never_runs(monkeypatch):
    g, cfg, calls = run_until_pause(monkeypatch)
    snap = g.get_state(cfg)
    assert snap.tasks[0].interrupts[0].value["tool"] == "scale" and calls == []

    g.invoke(Command(resume={"approved": False}), cfg)
    v = g.get_state(cfg).values
    assert calls == []
    assert v["approvals"] == [{"tool": "scale", "args": snap.tasks[0].interrupts[0].value["args"], "approved": False}]
    assert any(m.type == "tool" and m.text.startswith("DENIED") for m in v["messages"])


def test_approved_write_runs_once(monkeypatch):
    g, cfg, calls = run_until_pause(monkeypatch)
    g.invoke(Command(resume={"approved": True}), cfg)
    assert len(calls) == 1 and calls[0][0] == "scale"


def test_step_limit_ends_with_a_summary(monkeypatch):
    monkeypatch.setattr(graph, "MAX_STEPS", 2)
    monkeypatch.setattr(tools, "kubectl", lambda *a, **k: "pods...")
    look = {"name": "get", "args": {"kind": "pod", "namespace": "s01"}}
    llm = FakeLLM(messages=iter([AIMessage("1. look"), AIMessage("", tool_calls=[{**look, "id": "a"}]),
                                 AIMessage("", tool_calls=[{**look, "id": "b"}]), AIMessage("Unresolved: ...")]))
    v = graph.build(llm).invoke(graph.initial_state("web is down"))
    assert v["messages"][-1].text == "Unresolved: ..."
    assert any(m.type == "tool" and m.tool_call_id == "b" and "step limit" in m.text for m in v["messages"])
