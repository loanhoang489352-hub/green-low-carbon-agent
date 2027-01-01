"""Tests for the travel department adapter (deterministic 6-role pipeline)."""
import os
import tempfile
from types import SimpleNamespace

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="company_travel_"))

from agent.company.adapters.travel import TravelDepartment
from agent.company.org import PLAN_STEPS
from agent.company.orchestrator import CompanyOrchestrator
from agent.company.policy import ROLE_TOKEN_CAPS
from agent.company.scope import ROLE_WHITELIST, scoped_context
from agent.company.tickets import TicketBoard
from agent.company import policy as policy_mod

STEPS = PLAN_STEPS["travel"]


def _build_services(calls, *, response, overrides=None):
    overrides = overrides or {}

    def defaults(role):
        if role == "intake":
            return {
                "status": "ok",
                "summary": "资料收集完成",
                "evidence_refs": ["ev:intake"],
                "data": {"slots": {"origin": "北京", "destination": "上海", "modes": ["transit", "bike"]}},
            }
        if role == "verify_places":
            return {
                "status": "ok",
                "summary": "地点已核验",
                "evidence_refs": ["ev:places"],
                "data": {"places_verified": True},
            }
        if role == "routes":
            return {
                "status": "ok",
                "summary": "路线已生成",
                "evidence_refs": ["ev:routes"],
                "data": {"routes": [{"mode": "transit", "km": 1200}], "options": [{"id": "o1", "mode": "transit"}]},
            }
        if role == "carbon_cost":
            return {
                "status": "ok",
                "summary": "碳排已计算",
                "evidence_refs": ["ev:carbon"],
                "data": {"factors_ref": "cf:2026", "candidates": [{"id": "o1", "kg": 12.5}]},
            }
        if role == "reviewer":
            return {
                "status": "ok",
                "summary": "审校通过",
                "evidence_refs": ["ev:review"],
                "data": {"recommendation": "o1", "confirmed": True},
            }
        if role == "presenter":
            return {
                "status": "ok",
                "summary": "出行方案已生成",
                "evidence_refs": ["ev:present"],
                "data": {"confirmed": True},
                "response": response,
                "artifact": {"artifact_id": "a1", "type": "travel_routes", "version": 1, "ref": "run:r1:travel"},
            }
        raise AssertionError(f"unexpected role {role}")

    services = {}
    for role in STEPS:
        def make(role=role):
            def service(ctx):
                calls.append((role, ctx))
                result = overrides.get(role)
                if result is not None:
                    return result
                return defaults(role)
            return service
        services[role] = make()
    return services


def _run(services, seen, approval_actions=("navigate_map",)):
    orch = CompanyOrchestrator(emit=lambda kind, payload: seen.append((kind, payload)))
    adapter = TravelDepartment(services=services, approval_actions=approval_actions)
    return orch.handle(
        user_id="u1",
        message="北京到上海出行路线",
        conversation_id="c1",
        adapter=adapter,
    )


def _kind(seen, kind):
    return [p for k, p in seen if k == kind]


def _ticket(tickets, role):
    return next(t for t in tickets if t["role"] == role and t["department"] == "travel")


def test_travel_happy_path_scoping_order_and_events():
    seen, calls = [], []
    resp_obj = SimpleNamespace(kind="travel_response")
    services = _build_services(calls, response=resp_obj)
    result = _run(services, seen)

    assert result.direct is False
    assert result.error is None

    plans = _kind(seen, "plan")
    assert len(plans) == 2
    final_plan = plans[-1]
    assert [s["id"] for s in final_plan["steps"]] == list(STEPS)
    assert all(s["status"] == "done" for s in final_plan["steps"])

    assert [role for role, _ in calls] == list(STEPS)
    assert len(calls) == 6

    for role, ctx in calls:
        keys = set(ctx.keys())
        allowed = set(ROLE_WHITELIST[("travel", role)]) | {"role", "evidence_refs"}
        assert keys <= allowed, f"{role} leaked keys: {keys - allowed}"
        assert "evidence_refs" in ctx
        assert ctx["role"] == role
        if role != "intake":
            assert "message" not in ctx

    ctx_by_role = dict(calls)
    assert ctx_by_role["intake"]["message"] == "北京到上海出行路线"
    assert ctx_by_role["verify_places"]["places"] == []
    assert ctx_by_role["routes"]["origin"] == "北京"
    assert ctx_by_role["routes"]["destination"] == "上海"
    assert ctx_by_role["carbon_cost"]["routes"] == [{"mode": "transit", "km": 1200}]
    assert ctx_by_role["reviewer"]["candidates"][0]["id"] == "o1"
    assert ctx_by_role["presenter"]["options"][0]["id"] == "o1"
    assert ctx_by_role["presenter"]["confirmed"] is True
    assert ctx_by_role["reviewer"]["evidence_refs"] == ["ev:intake", "ev:places", "ev:routes", "ev:carbon"]

    approvals = _kind(seen, "approval")
    assert len(approvals) == 1
    assert approvals[0]["action"] == "navigate_map"
    assert approvals[0]["data_scope"] == {
        "origin": "北京",
        "destination": "上海",
        "modes": ["transit", "bike"],
    }

    artifacts = _kind(seen, "artifact")
    assert len(artifacts) == 1
    assert artifacts[0]["artifact_id"] == "a1"
    assert artifacts[0]["type"] == "travel_routes"
    assert artifacts[0]["ref"] == "run:r1:travel"

    presenter_ticket = _ticket(result.tickets, "presenter")
    assert presenter_ticket["status"] == "done"
    assert "a1" in presenter_ticket["artifact_refs"]

    assert _ticket(result.tickets, "lead")["status"] == "done"
    assert result.response is resp_obj


def test_travel_reviewer_blocked_stops_before_presenter():
    seen, calls = [], []
    resp_obj = SimpleNamespace(kind="travel_response")
    blocked = {"status": "blocked", "reason_code": "PLACE_UNVERIFIED", "summary": "地点未核验"}
    services = _build_services(calls, response=resp_obj, overrides={"reviewer": blocked})
    result = _run(services, seen)

    assert [role for role, _ in calls] == ["intake", "verify_places", "routes", "carbon_cost", "reviewer"]
    assert all(role != "presenter" for role, _ in calls)
    assert _kind(seen, "artifact") == []
    assert _kind(seen, "approval") == []
    assert result.response is None
    assert result.error is not None
    assert result.error["code"] == "PLACE_UNVERIFIED"
    assert result.error["message"] == "地点未核验"

    final_plan = _kind(seen, "plan")[-1]
    statuses = {s["id"]: s["status"] for s in final_plan["steps"]}
    assert statuses["reviewer"] == "blocked"
    assert statuses["presenter"] == "pending"
    assert statuses["intake"] == "done"

    assert _ticket(result.tickets, "reviewer")["status"] == "blocked"
    assert _ticket(result.tickets, "lead")["status"] == "blocked"
    assert all(t["role"] != "presenter" for t in result.tickets)


def test_travel_intake_needs_clarification_stops_immediately():
    seen, calls = [], []
    resp_obj = SimpleNamespace(kind="travel_response")
    clarify = {"status": "needs_clarification", "reason_code": "NEED_ORIGIN", "summary": "请补充出发地"}
    services = _build_services(calls, response=resp_obj, overrides={"intake": clarify})
    result = _run(services, seen)

    assert [role for role, _ in calls] == ["intake"]
    travel_tickets = [t for t in result.tickets if t["department"] == "travel" and t["role"] != "lead"]
    assert [t["role"] for t in travel_tickets] == ["intake"]
    assert travel_tickets[0]["status"] == "blocked"
    assert result.error is not None
    assert result.error["code"] == "NEED_ORIGIN"
    assert result.response is None
    assert _ticket(result.tickets, "lead")["status"] == "blocked"


def test_travel_fallback_without_services():
    seen = []
    result = _run(None, seen)
    assert result.direct is False
    assert result.error is None
    assert result.response is None
    assert all(s["status"] == "done" for s in _kind(seen, "plan")[-1]["steps"])
    assert _ticket(result.tickets, "lead")["status"] == "done"

    # direct adapter run also reports status == "done"
    board = TicketBoard("run_fallback")
    lead = board.open(department="travel", role="lead", goal="g")
    board.start(lead.ticket_id)
    out = TravelDepartment().run(
        board=board,
        lead=lead,
        message="北京到上海出行路线",
        user_id="u1",
        conversation_id="c1",
        scope=lambda role, inputs, **kw: scoped_context(role, inputs, department="travel", **kw),
        policy=policy_mod,
        token_caps=ROLE_TOKEN_CAPS["travel"],
    )
    assert out["status"] == "done"
    assert out["artifact_refs"] == []
    assert out["response"] is None


def test_travel_non_dict_service_output_is_failure():
    seen, calls = [], []
    resp_obj = SimpleNamespace(kind="travel_response")
    services = _build_services(calls, response=resp_obj, overrides={"routes": "not-a-dict"})
    result = _run(services, seen)
    assert [role for role, _ in calls] == ["intake", "verify_places", "routes"]
    assert result.error is not None
    assert result.error["code"] == "INVALID_SERVICE_OUTPUT"
    assert result.response is None
    assert _ticket(result.tickets, "routes")["status"] == "blocked"
    assert _ticket(result.tickets, "lead")["status"] == "blocked"
