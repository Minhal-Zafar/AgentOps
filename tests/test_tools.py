import pytest

from agentops.tools import RISK, TOOLS, get, taint


def test_every_tool_has_a_risk_tag():
    assert set(RISK) == set(TOOLS) and set(RISK.values()) == {"read", "write"}


def test_names_are_validated_before_kubectl_runs():
    with pytest.raises(ValueError):
        get.invoke({"kind": "pod", "namespace": "s01; rm -rf /"})
    with pytest.raises(ValueError):
        taint.invoke({"node_name": "agentops-worker", "taint": "x=y:NoSchedule --all"})


def test_secret_values_are_never_read():
    with pytest.raises(ValueError):
        get.invoke({"kind": "secret", "namespace": "kube-system", "output": "yaml"})
