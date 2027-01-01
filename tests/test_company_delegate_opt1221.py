"""Company delegate: feature-flagged wrapper preserves the original domain handler."""
from types import SimpleNamespace

import pytest

from agent.company import delegate, events
from agent.company.delegate import run_department


def _fake_response():
    return SimpleNamespace(
        message="ok",
        tool_result={"routes": [{"mode": "bus"}]},
        trace=[
            {"step": "travel.plan", "label": "路线核验", "status": "done"},
            {"step": "travel.carbon", "label": "碳排对比", "status": "done"},
        ],
        personalization_info={},
    )


def test_disabled_calls_handler_directly(monkeypatch):
    monkeypatch.setenv("AGENT_COMPANY", "off")
    calls = []

    def handler(*args, **kwargs):
        calls.append((args, kwargs))
        return "direct"

    assert run_department("travel", handler, None, ("u1", "去北京"), {}) == "direct"
    assert calls


def test_enabled_emits_company_events_without_changing_response(monkeypatch):
    monkeypatch.setenv("AGENT_COMPANY", "on")
    seen = []
    response = _fake_response()

    def handler(*args, **kwargs):
        return response

    with events.emitter(lambda kind, payload: seen.append((kind, payload))):
        result = run_department("travel", handler, None, ("u1", "北京出行路线", "c1"), {})

    assert result is response
    kinds = [kind for kind, _ in seen]
    assert "plan" not in kinds          # delegate mode: no fixed pending plan rail
    assert "artifact" not in kinds      # delegate mode: never fabricate artifacts
    items = [p for k, p in seen if k == "item"]
    by_role = {p["role"]: p["status"] for p in items}
    assert by_role.get("lead") == "done"
    assert by_role.get("routes") == "done"
    assert by_role.get("carbon_cost") == "done"


def test_trace_object_from_kwargs_drives_phase_tickets(monkeypatch):
    monkeypatch.setenv("AGENT_COMPANY", "on")
    from types import SimpleNamespace

    seen = []
    response = SimpleNamespace(message="ok", tool_result={}, personalization_info={})

    def handler(*args, **kwargs):
        return response

    trace = SimpleNamespace(steps=[
        {"step": "travel.plan", "label": "查询跨城到达路线与交通候选", "status": "done"},
    ])
    with events.emitter(lambda kind, payload: seen.append((kind, payload))):
        run_department("travel", handler, None, ("u1", "北京出行路线", "c1"), {"trace": trace})
    items = [p for k, p in seen if k == "item"]
    assert any(p["role"] == "routes" and p["status"] == "done" for p in items)


def test_enabled_reraises_handler_error(monkeypatch):
    monkeypatch.setenv("AGENT_COMPANY", "on")

    class Boom(Exception):
        pass

    def handler(*args, **kwargs):
        raise Boom("fail")

    seen = []
    with events.emitter(lambda kind, payload: seen.append((kind, payload))):
        with pytest.raises(Boom):
            run_department("energy", handler, None, ("u1", "家里电费太高", "c1"), {})


def test_green_agent_company_worker_toggle(monkeypatch):
    from agent.core import GreenAgent

    agent = GreenAgent.__new__(GreenAgent)

    def handler(user_id, message, conversation_id):
        return "base"

    monkeypatch.setenv("AGENT_COMPANY", "off")
    assert agent._company_worker("travel", handler) is handler
    monkeypatch.setenv("AGENT_COMPANY", "on")
    wrapped = agent._company_worker("travel", handler)
    assert callable(wrapped) and wrapped is not handler
