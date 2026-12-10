"""Break, check, fix and reset the fault scenarios in scenarios.yaml.

  python scenarios/run.py prep              # preload images into the kind nodes
  python scenarios/run.py break 01          # inject a fault
  python scenarios/run.py check 01          # exit 0 if healthy
  python scenarios/run.py fix 01            # apply the reference fix
  python scenarios/run.py reset 01          # undo node changes, delete the namespace
  python scenarios/run.py verify [01 02 ..] # break -> expect broken -> fix -> expect healthy -> reset
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import yaml

CLUSTER = "agentops"
IMAGES = ["nginx:1.27-alpine", "busybox:1.36", "curlimages/curl:8.11.0"]
SETTLE = 15  # seconds to let a fault show before checking it is really broken

PRELUDE = r"""
k() { kubectl -n "$NS" "$@"; }
ready() {
  local d=${1:-web} r
  k rollout status deploy/$d --timeout=5s >/dev/null 2>&1 || return 1
  r=$(k get deploy $d -o jsonpath='{.status.readyReplicas}')
  [ "${r:-0}" -ge 1 ] && no_restarts $d
}
# a crashing container is briefly Ready after each start, so ready also requires zero restarts
no_restarts() { [ -z "$(k get pods -l app=${1:-web} -o jsonpath='{.items[*].status.containerStatuses[*].restartCount}' | tr ' ' '\n' | grep -v '^0$' | grep .)" ]; }
stable() { ready "$@" && sleep 10 && ready "$@"; }
reach_ok() { k exec deploy/client -- wget -qO- -T 3 "http://$1" >/dev/null 2>&1; }
"""

SCENARIOS = {s["id"][:2]: s for s in yaml.safe_load((Path(__file__).parent / "scenarios.yaml").read_text(encoding="utf-8"))}


def bash_exe():
    # On Windows, plain "bash" can resolve to WSL, which has no kubectl context. Prefer Git Bash.
    git_bash = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git" / "bin" / "bash.exe"
    return str(git_bash) if os.name == "nt" and git_bash.exists() else shutil.which("bash")


def ns(s):
    return "s" + s["id"][:2]


def sh(s, cmd, strict=True, stdin=None):
    script = PRELUDE + ("set -e\n" if strict else "") + cmd
    return subprocess.run([bash_exe(), "-c", script], env={**os.environ, "NS": ns(s)},
                          input=stdin, text=True, capture_output=True)


def must(s, cmd, what, stdin=None):
    r = sh(s, cmd, stdin=stdin)
    if r.returncode:
        sys.exit(f"[{s['id']}] {what} failed:\n{r.stdout}{r.stderr}")


def do_break(s):
    must(s, 'kubectl create ns "$NS" >/dev/null', "create namespace")
    if s.get("pre"):
        must(s, s["pre"], "pre")
    must(s, 'kubectl apply -n "$NS" -f - >/dev/null', "apply manifest", stdin=s["manifest"].replace("${NS}", ns(s)))
    if s.get("post"):
        must(s, s["post"], "post")


def is_healthy(s, timeout=0):
    deadline = time.time() + timeout
    while True:
        if sh(s, s["check"], strict=False).returncode == 0:
            return True
        if time.time() >= deadline:
            return False
        time.sleep(5)


def do_fix(s):
    must(s, s["fix"], "fix")


WORKERS = ("agentops-worker", "agentops-worker2")
STOCK_LABEL_PREFIXES = ("kubernetes.io/", "beta.kubernetes.io/", "node-role.kubernetes.io/", "node.kubernetes.io/")


def reset_nodes():
    """Put the workers back to stock: an agent's node-level fix (label, taint, cordon) must not leak into later runs."""
    for node in WORKERS:
        r = subprocess.run(["kubectl", "get", "node", node, "-o", "json"], capture_output=True, text=True)
        if r.returncode:
            continue  # node down (scenario 32 undo restarts it)
        meta, spec = json.loads(r.stdout)["metadata"], json.loads(r.stdout)["spec"]
        extra = [k + "-" for k in meta.get("labels", {}) if not k.startswith(STOCK_LABEL_PREFIXES)]
        if extra:
            subprocess.run(["kubectl", "label", "node", node, *extra], capture_output=True)
        for t in spec.get("taints", []):
            if not t["key"].startswith("node.kubernetes.io/"):  # leave kubelet-managed taints alone
                subprocess.run(["kubectl", "taint", "node", node, f"{t['key']}:{t['effect']}-"], capture_output=True)
        if spec.get("unschedulable"):
            subprocess.run(["kubectl", "uncordon", node], capture_output=True)


def do_reset(s):
    if s.get("undo"):
        sh(s, s["undo"], strict=False)
    sh(s, 'kubectl delete ns "$NS" --ignore-not-found --wait=true --timeout=120s >/dev/null', strict=False)
    reset_nodes()


def verify(ids):
    failed = []
    for i in ids:
        s = SCENARIOS[i]
        t0 = time.time()
        do_reset(s)
        do_break(s)
        time.sleep(SETTLE)
        # broken must hold on every sample, not just one lucky moment
        broken_ok = is_healthy(s, timeout=60) if s.get("healthy") else not any(
            is_healthy(s) or time.sleep(5) for _ in range(3))
        fixed_ok = True
        if broken_ok and not s.get("healthy"):
            do_fix(s)
            fixed_ok = is_healthy(s, timeout=s.get("timeout", 120))
        do_reset(s)
        ok = broken_ok and fixed_ok
        status = "ok" if ok else ("NOT BROKEN" if not broken_ok else "FIX DID NOT HEAL")
        print(f"{s['id']:<28} {status:<18} {time.time() - t0:5.0f}s", flush=True)
        if not ok:
            failed.append(s["id"])
    print(f"\n{len(ids) - len(failed)}/{len(ids)} passed" + (f"; failed: {' '.join(failed)}" if failed else ""))
    return not failed


def prep():
    for img in IMAGES:
        subprocess.run(["docker", "pull", "-q", img], check=True)
        # shortcut: kind load can fail with Docker's containerd image store; nodes then pull from the internet.
        r = subprocess.run(["kind", "load", "docker-image", img, "--name", CLUSTER], capture_output=True, text=True)
        print(img, "loaded" if r.returncode == 0 else "not loaded (nodes will pull it): " + r.stderr.strip()[-200:])


def main():
    p = argparse.ArgumentParser()
    p.add_argument("cmd", choices=["prep", "break", "check", "fix", "reset", "verify"])
    p.add_argument("ids", nargs="*")
    a = p.parse_args()
    if a.cmd == "prep":
        return prep()
    ids = [i.zfill(2)[:2] for i in a.ids] or (sorted(SCENARIOS) if a.cmd == "verify" else None)
    if not ids:
        sys.exit("give at least one scenario id")
    if a.cmd == "verify":
        sys.exit(0 if verify(ids) else 1)
    for i in ids:
        s = SCENARIOS[i]
        if a.cmd == "check":
            ok = is_healthy(s)
            print(s["id"], "healthy" if ok else "broken")
            if not ok:
                sys.exit(1)
        else:
            {"break": do_break, "fix": do_fix, "reset": do_reset}[a.cmd](s)


if __name__ == "__main__":
    main()
