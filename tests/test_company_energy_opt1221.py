"""EnergyDepartment adapter tests (pure in-memory, no data-prod)."""
import json
import os
import tempfile

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="company_energy_"))

from agent.company.adapters.energy import EnergyDepartment
from agent.company.orchestrator import CompanyOrchestrator
from agent.company.org import PLAN_STEPS
from agent.company.scope import ROLE_WHITELIST
from agent.context_compactor import estimate_tokens

ENERGY_STEPS = PLAN_STEPS["energy"]
MESSAGE = "家里电费太高想节能"


def _base_outputs():
    return {
        "intake": {
            "status": "ok",
            "summary": "已收集家庭信息",
            "evidence_refs": ["ev:household"],
            "data": {
                "household": {"people": 3, "city": "beijing"},
                "period": "month",
                "constraints": ["不换家电"],
                "delegation_level": 1,
                "usage": {"kwh": 420},
                "factors_ref": "factors:v1",
            },
        },
        "estimate": {
            "status": "ok",
            "summary": "月用電估算完成",
            "evidence_refs": ["ev:estimate"],
            "data": {"estimate": {"kwh": 420, "cost": 268}},
        },
        "candidates": {
            "status": "ok",
            "summary": "候选行动已生成",
            "evidence_refs": ["ev:candidates"],
            "data": {
                "candidates": [{"id": "c1", "title": "空调设定 26 度"}],
                "constraints": ["不换家电"],
                "plan": {"steps": ["c1"]},
                "alternatives": [{"id": "alt1"}],
                "sources": ["src:v1"],
            },
        },
        "reviewer": {
            "status": "ok",
            "summary": "方案审校通过",
            "evidence_refs": ["ev:reviewer"],
            "data": {"reviewed": True},
        },
        "weekly": {
            "status": "ok",
            "summary": "周计划已生成",
            "evidence_refs": ["ev:weekly"],
            "data": {"today": {"action": "c1"}, "tracker": {"week": 1}},
        },
        "presenter": {
            "status": "ok",
            "summary": "节能方案已呈现",
            "evidence_refs": ["ev:presenter"],
            "data": {},
        },
    }


def _run(outputs, *, approval_actions=("write_profile",), services_none=False):
    seen = []
    calls = []

    def make_service(role):
        def svc(ctx):
            calls.append((role, ctx))
            out = outputs.get(role, {"status": "ok", "summary": f"{role}完成", "evidence_refs": [], "data": {}})
            return out
        return svc

    if services_none:
        adapter = EnergyDepartment(approval_actions=approval_actions)
    else:
        services = {role: make_service(role) for role in ENERGY_STEPS}
        adapter = EnergyDepartment(services=services, approval_actions=approval_actions)
    orch = CompanyOrchestrator(emit=lambda kind, payload: seen.append((kind, payload)))
    result = orch.handle(
        user_id="u1",
        message=MESSAGE,
        conversation_id="c1",
        adapter=adapter,
    )
    return result, seen, calls


def _kinds(seen, kind):
    return [payload for k, payload in seen if k == kind]


def test_energy_happy_path_scoping_events_and_artifact():
    outputs = _base_outputs()
    presenter_response = {"card": "energy_plan", "saving_kwh": 30}
    outputs["presenter"]["response"] = presenter_response
    outputs["presenter"]["artifact"] = {
        "artifact_id": "e1",
        "type": "energy_plan",
        "version": 1,
        "ref": "run:r1:energy",
    }

    result, seen, calls = _run(outputs)

    assert result.direct is False
    assert result.error is None
    assert result.response is presenter_response

    # plan events: initial + final
    plans = _kinds(seen, "plan")
    assert len(plans) == 2
    final_steps = {step["id"]: step["status"] for step in plans[-1]["steps"]}
    assert final_steps == {role: "done" for role in ENERGY_STEPS}
    assert [s["id"] for s in plans[-1]["steps"]] == list(ENERGY_STEPS)

    # 6 services each called exactly once, in order
    assert [role for role, _ in calls] == list(ENERGY_STEPS)

    # scoping: ctx keys within role whitelist + role/evidence_refs; evidence_refs always present
    for role, ctx in calls:
        allowed = set(ROLE_WHITELIST[("energy", role)]) | {"role", "evidence_refs"}
        assert set(ctx.keys()) <= allowed, (role, set(ctx.keys()) - allowed)
        assert "evidence_refs" in ctx
        assert ctx["role"] == role
        assert "user_id" not in ctx and "conversation_id" not in ctx
        assert "history" not in ctx and "messages" not in ctx
        if role != "intake":
            assert "message" not in ctx
        # token budget respected (plus small slack for filled evidence refs)
        tokens = estimate_tokens(json.dumps(ctx, ensure_ascii=False, separators=(",", ":")))
        assert tokens <= 1300, (role, tokens)

    # accumulated evidence flows into later roles (deduped, ordered)
    ctx_by_role = dict(calls)
    assert ctx_by_role["intake"]["evidence_refs"] == []
    assert ctx_by_role["candidates"]["evidence_refs"] == ["ev:household", "ev:estimate"]
    assert ctx_by_role["reviewer"]["evidence_refs"] == ["ev:household", "ev:estimate", "ev:candidates"]
    assert ctx_by_role["presenter"]["evidence_refs"] == [
        "ev:household", "ev:estimate", "ev:candidates", "ev:reviewer", "ev:weekly",
    ]
    # data passed forward as whitelisted fields only
    assert ctx_by_role["estimate"]["household"] == {"people": 3, "city": "beijing"}
    assert ctx_by_role["estimate"]["usage"] == {"kwh": 420}
    assert ctx_by_role["weekly"]["plan"] == {"steps": ["c1"]}
    assert ctx_by_role["presenter"]["sources"] == ["src:v1"]

    # approval emitted once for write_profile before presenter
    approvals = _kinds(seen, "approval")
    assert len(approvals) == 1
    assert approvals[0]["action"] == "write_profile"
    assert approvals[0]["data_scope"] == {"delegation_level": 1, "period": "month"}

    # artifact emitted once, id collected into presenter ticket + result
    artifacts = _kinds(seen, "artifact")
    assert len(artifacts) == 1
    assert artifacts[0]["artifact_id"] == "e1"
    assert artifacts[0]["type"] == "energy_plan"
    assert artifacts[0]["ref"] == "run:r1:energy"
    presenter_ticket = next(t for t in result.tickets if t["role"] == "presenter")
    assert presenter_ticket["status"] == "done"
    assert "e1" in presenter_ticket["artifact_refs"]
    lead_ticket = next(t for t in result.tickets if t["role"] == "lead")
    assert lead_ticket["status"] == "done"


def test_reviewer_blocked_stops_presenter_and_no_artifact():
    outputs = _base_outputs()
    outputs["reviewer"] = {
        "status": "blocked",
        "reason_code": "UNVERIFIED_SOURCE",
        "summary": "来源未核验",
    }
    outputs["presenter"]["artifact"] = {
        "artifact_id": "e1", "type": "energy_plan", "version": 1, "ref": "run:r1:energy",
    }

    result, seen, calls = _run(outputs)

    called_roles = [role for role, _ in calls]
    assert called_roles == ["intake", "estimate", "candidates", "reviewer"]
    assert "presenter" not in called_roles
    assert "weekly" not in called_roles
    assert _kinds(seen, "artifact") == []
    assert result.response is None
    assert result.error is not None
    assert result.error["code"] == "UNVERIFIED_SOURCE"

    final_steps = {step["id"]: step["status"] for step in _kinds(seen, "plan")[-1]["steps"]}
    assert final_steps["reviewer"] == "blocked"
    assert final_steps["presenter"] == "pending"
    lead_ticket = next(t for t in result.tickets if t["role"] == "lead")
    assert lead_ticket["status"] == "blocked"
    assert lead_ticket["error"]["code"] == "UNVERIFIED_SOURCE"


def test_intake_needs_clarification_only_intake_ticket():
    outputs = _base_outputs()
    outputs["intake"] = {
        "status": "needs_clarification",
        "reason_code": "NEED_HOUSEHOLD",
        "summary": "请补充家庭信息",
    }

    result, seen, calls = _run(outputs)

    assert [role for role, _ in calls] == ["intake"]
    energy_tickets = [
        t for t in result.tickets if t["department"] == "energy" and t["role"] != "lead"
    ]
    assert len(energy_tickets) == 1
    assert energy_tickets[0]["role"] == "intake"
    assert energy_tickets[0]["status"] == "blocked"
    assert energy_tickets[0]["error"]["code"] == "NEED_HOUSEHOLD"
    assert result.error is not None
    assert result.error["code"] == "NEED_HOUSEHOLD"
    assert result.response is None
    assert _kinds(seen, "artifact") == []


def test_fallback_services_none_runs_to_done():
    result, seen, calls = _run({}, approval_actions=(), services_none=True)

    assert calls == []
    assert result.direct is False
    assert result.error is None
    assert result.response is None
    final_steps = {step["id"]: step["status"] for step in _kinds(seen, "plan")[-1]["steps"]}
    assert final_steps == {role: "done" for role in ENERGY_STEPS}
    assert _kinds(seen, "artifact") == []
    assert _kinds(seen, "approval") == []
    energy_roles = [
        t["role"] for t in result.tickets if t["department"] == "energy" and t["role"] != "lead"
    ]
    assert energy_roles == list(ENERGY_STEPS)


def test_non_dict_service_output_is_treated_as_failure():
    outputs = _base_outputs()
    outputs["estimate"] = "not-a-dict"

    result, seen, calls = _run(outputs)

    assert [role for role, _ in calls] == ["intake", "estimate"]
    assert result.error is not None
    assert result.error["code"] == "SERVICE_FAILED"
    assert result.response is None
    final_steps = {step["id"]: step["status"] for step in _kinds(seen, "plan")[-1]["steps"]}
    assert final_steps["estimate"] == "blocked"
    assert final_steps["presenter"] == "pending"


def test_approval_only_for_policy_approved_actions():
    outputs = _base_outputs()
    result, seen, _calls = _run(outputs, approval_actions=("not_an_action", "write_profile"))

    approvals = _kinds(seen, "approval")
    assert [a["action"] for a in approvals] == ["write_profile"]
    assert result.error is None


def test_artifacts_list_emits_each_and_collects_ids():
    outputs = _base_outputs()
    outputs["presenter"]["artifacts"] = [
        {"artifact_id": "a1", "type": "energy_plan", "version": 2, "ref": "run:r1:a1"},
        {"type": "energy_report", "ref": "run:r1:a2"},
        {"type": "no_ref"},
    ]
    result, seen, _calls = _run(outputs)

    artifacts = _kinds(seen, "artifact")
    assert [a["artifact_id"] for a in artifacts[:1]] == ["a1"]
    assert len(artifacts) == 2
    assert artifacts[1]["type"] == "energy_report"
    presenter_ticket = next(t for t in result.tickets if t["role"] == "presenter")
    assert presenter_ticket["artifact_refs"][0] == "a1"
    assert "a1" in presenter_ticket["artifact_refs"]
    assert len(presenter_ticket["artifact_refs"]) == 2
