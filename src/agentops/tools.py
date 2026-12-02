"""Typed kubectl tools. Each tool is tagged read or write; write tools go through the approval gate.

kubectl runs with an argument list (no shell) against the kind-agentops context only, and every
name the model passes is checked against the Kubernetes naming rules first.
"""
import re
import subprocess
from typing import Literal

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from . import memory
from .docs_tool import docs

CONTEXT = "kind-agentops"
MAX_OUTPUT = 6000  # shortcut: tail-truncates big outputs; summarise instead if the model misses things

Kind = Literal["pod", "deployment", "replicaset", "service", "endpointslice", "configmap", "secret",
               "job", "cronjob", "pvc", "pv", "storageclass", "node", "namespace", "resourcequota",
               "limitrange", "networkpolicy", "serviceaccount", "role", "rolebinding",
               "poddisruptionbudget", "statefulset", "daemonset"]
NAME = re.compile(r"^[a-z0-9]([-a-z0-9.]{0,251}[a-z0-9])?$")


def _name(value: str, what: str) -> str:
    if value and not NAME.match(value):
        raise ValueError(f"invalid {what}: {value!r}")
    return value


def kubectl(*args: str, stdin: str | None = None, timeout: int = 90) -> str:
    try:
        r = subprocess.run(["kubectl", "--context", CONTEXT, *args], input=stdin,
                           capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return f"error: kubectl timed out after {timeout}s"
    out = (r.stdout + r.stderr).strip() or "(no output)"
    return out if len(out) <= MAX_OUTPUT else "...(truncated)\n" + out[-MAX_OUTPUT:]


def _ns(namespace: str) -> list[str]:
    return ["-n", _name(namespace, "namespace")] if namespace else []


# ---------- read ----------

@tool
def get(kind: Kind, namespace: str = "", name: str = "", output: Literal["wide", "yaml"] = "wide") -> str:
    """List resources of a kind (or one resource by name). Use output=yaml to see the full spec and status."""
    if kind == "secret" and output == "yaml":  # values would go to the LLM provider; describe shows keys only
        raise ValueError("secret values are not readable; use describe to see which keys exist")
    return kubectl("get", kind, *([_name(name, "name")] if name else []), *_ns(namespace), "-o", output)


@tool
def describe(kind: Kind, name: str, namespace: str = "") -> str:
    """Describe one resource, including its recent events."""
    return kubectl("describe", kind, _name(name, "name"), *_ns(namespace))


@tool
def logs(pod: str, namespace: str, container: str = "", previous: bool = False, tail: int = 50) -> str:
    """Container logs of a pod. previous=true shows the last crashed run."""
    args = ["logs", _name(pod, "pod"), *_ns(namespace), f"--tail={max(1, min(tail, 500))}"]
    if container:
        args.append(f"--container={_name(container, 'container')}")
    if previous:
        args.append("--previous")
    return kubectl(*args)


@tool
def events(namespace: str = "") -> str:
    """Recent events, oldest first. Empty namespace = all namespaces."""
    return kubectl("get", "events", *(_ns(namespace) or ["-A"]), "--sort-by=.lastTimestamp")


# ---------- write ----------

@tool
def patch(kind: Kind, name: str, namespace: str, patch: str,
          patch_type: Literal["strategic", "merge", "json"] = "strategic") -> str:
    """Patch a resource. patch is JSON (a JSON-patch list when patch_type=json)."""
    return kubectl("patch", kind, _name(name, "name"), *_ns(namespace), f"--type={patch_type}", "-p", patch)


@tool
def apply_manifest(manifest: str, namespace: str) -> str:
    """Create or update resources from a YAML manifest in the given namespace."""
    return kubectl("apply", *_ns(namespace), "-f", "-", stdin=manifest)


@tool
def delete(kind: Kind, name: str, namespace: str = "", force: bool = False) -> str:
    """Delete one resource. force=true skips graceful termination (for pods stuck on a dead node)."""
    extra = ["--force", "--grace-period=0"] if force else []
    return kubectl("delete", kind, _name(name, "name"), *_ns(namespace), *extra, "--wait=false")


@tool
def scale(kind: Literal["deployment", "statefulset"], name: str, namespace: str, replicas: int) -> str:
    """Set the replica count."""
    return kubectl("scale", f"{kind}/{_name(name, 'name')}", *_ns(namespace), f"--replicas={replicas}")


@tool
def rollout(action: Literal["undo", "restart"], name: str, namespace: str,
            kind: Literal["deployment", "statefulset", "daemonset"] = "deployment") -> str:
    """Roll back to the previous revision (undo) or restart all pods (restart)."""
    return kubectl("rollout", action, f"{kind}/{_name(name, 'name')}", *_ns(namespace))


@tool
def node(action: Literal["cordon", "uncordon", "drain"], node_name: str) -> str:
    """Cordon, uncordon or drain a node."""
    extra = ["--ignore-daemonsets", "--delete-emptydir-data", "--timeout=120s"] if action == "drain" else []
    return kubectl(action, _name(node_name, "node"), *extra, timeout=150)


@tool
def taint(node_name: str, taint: str) -> str:
    """Add a taint (key=value:Effect) or remove one (key- or key:Effect-)."""
    if not re.match(r"^[A-Za-z0-9./_-]+(=[A-Za-z0-9._-]*)?(:(NoSchedule|PreferNoSchedule|NoExecute))?-?$", taint):
        raise ValueError(f"invalid taint: {taint!r}")
    return kubectl("taint", "node", _name(node_name, "node"), taint, "--overwrite")


# ---------- agent notes (Redis, per run; they don't touch the cluster, so no approval) ----------

def _run_id(config: RunnableConfig) -> str:
    run_id = (config or {}).get("configurable", {}).get("thread_id")
    if not run_id:
        raise ValueError("notes are only available inside a run")
    return run_id


@tool
def remember(note: str, config: RunnableConfig) -> str:
    """Save a short note for later steps of this incident: a finding, what you changed, what to verify."""
    memory.remember(_run_id(config), note[:500])
    return "noted"


@tool
def recall(config: RunnableConfig) -> str:
    """Read the notes you saved earlier in this incident."""
    return "\n".join(f"- {n}" for n in memory.recall(_run_id(config))) or "no notes yet"


READ = [get, describe, logs, events, docs, remember, recall]  # read = no change to the cluster
WRITE = [patch, apply_manifest, delete, scale, rollout, node, taint]
TOOLS = {t.name: t for t in READ + WRITE}
RISK = {t.name: "read" for t in READ} | {t.name: "write" for t in WRITE}
