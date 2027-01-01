import json
import os
import tempfile

import pytest

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="company_core_"))

from agent.company import events, org, policy as policy_mod
from agent.company.adapters import __doc__ as _adapters_doc
from agent.company.events import (
    EVENT_APPROVAL,
    EVENT_ARTIFACT,
    EVENT_ITEM,
    EVENT_PLAN,
    approval_payload,
    artifact_payload,
    emit,
    emitter,
    item_payload,
    plan_payload,
    set_emitter,
)
from agent.company.orchestrator import CompanyOrchestrator, CompanyResult, classify_department
from agent.company.org import (
    DEPARTMENTS,
    PLAN_STEPS,
    ROLES,
    STEP_TITLES,
    TICKET_STATUSES,
    Ticket,
)
from agent.company.scope import ROLE_WHITELIST, scoped_context
from agent.company.tickets import TicketBoard
from agent.context_compactor import estimate_tokens
from agent.company.policy import (
    ENERGY_APPROVALS,
    ROLE_TOKEN_CAPS,
    TRAVEL_APPROVALS,
    budget_guard,
    needs_approval,
    single_writer_ok,
)


def _tokens(obj):
    return estimate_tokens(json.dumps(obj, ensure_ascii=False, separators=(",", ":")))


# ---------------------------------------------------------------- org / classify


def test_org_constants():
    assert DEPARTMENTS == ("travel", "energy", "shared")
    assert ROLES["travel"] == ("intake", "verify_places", "routes", "carbon_cost", "reviewer", "presenter")
    assert ROLES["energy"] == ("intake", "estimate", "candidates", "reviewer", "weekly", "presenter")
    assert ROLES["shared"] == ("knowledge", "memory", "compliance", "qa", "report")
    assert PLAN_STEPS["travel"] == ROLES["travel"]
    assert PLAN_STEPS["energy"] == ROLES["energy"]
    assert STEP_TITLES["intake"] == "资料收集与澄清"
    assert STEP_TITLES["weekly"] == "周计划与追踪"
    assert TICKET_STATUSES == ("open", "running", "blocked", "done", "failed", "cancelled")


def test_ticket_event_keys_and_elapsed():
    t = Ticket(ticket_id="t1", run_id="r1", parent_id=None, department="travel", role="intake")
    ev = t.event()
    assert set(ev.keys()) == {
        "ticket_id", "parent_id", "department", "role", "status", "version",
        "started_at", "finished_at", "elapsed_ms", "summary",
        "evidence_refs", "artifact_refs", "error",
    }
    assert ev["status"] == "open" and ev["version"] == 1 and ev["elapsed_ms"] is None
    t.started_at = 100.0
    t.finished_at = 100.25
    assert t.event()["elapsed_ms"] == 250.0
    t.finished_at = None
    assert t.event()["elapsed_ms"] is None


def test_classify_department():
    assert classify_department("夏天空调电费太高怎么省") == "energy"
    assert classify_department("从家到公司坐地铁怎么走") == "travel"
    assert classify_department("节能出行路线推荐") == "energy"
    assert classify_department("今天天气怎么样") == "travel"
    assert classify_department("你好") == "general"
    assert classify_department("") == "general"
    assert classify_department(None) == "general"


# ---------------------------------------------------------------- events


def test_emit_noop_and_returns_payload():
    set_emitter(None)
    payload = {"a": 1}
    assert emit(EVENT_ITEM, payload) is payload


def test_emit_to_emitter_and_swallow_errors():
    got = []
    set_emitter(lambda k, p: got.append((k, p)))
    assert emit(EVENT_ITEM, {"x": 1}) == {"x": 1}
    assert got == [(EVENT_ITEM, {"x": 1})]

    def boom(k, p):
        raise RuntimeError("emit failed")

    set_emitter(boom)
    assert emit(EVENT_PLAN, {"y": 2}) == {"y": 2}
    set_emitter(None)


def test_emitter_context_manager():
    outer = []
    inner = []
    set_emitter(lambda k, p: outer.append((k, p)))
    try:
        with emitter(lambda k, p: inner.append((k, p))):
            emit(EVENT_ITEM, {"n": 1})
        emit(EVENT_ITEM, {"n": 2})
    finally:
        set_emitter(None)
    assert inner == [(EVENT_ITEM, {"n": 1})]
    assert outer == [(EVENT_ITEM, {"n": 2})]


def test_payload_builders():
    t = Ticket(ticket_id="t1", run_id="r1", parent_id=None, department="energy", role="intake")
    assert item_payload(t) == t.event()

    plan = plan_payload("travel", ["intake", "verify_places", "custom"], statuses={"intake": "done"}, version=2)
    assert plan == {
        "version": 2,
        "department": "travel",
        "steps": [
            {"id": "intake", "title": STEP_TITLES["intake"], "status": "done"},
            {"id": "verify_places", "title": STEP_TITLES["verify_places"], "status": "pending"},
            {"id": "custom", "title": "custom", "status": "pending"},
        ],
    }
    assert plan_payload("energy", ["intake"])["version"] == 1
    assert plan_payload("energy", ["intake"], statuses={"intake": "running"})["steps"][0]["status"] == "running"
    assert plan_payload("energy", ["intake"], statuses={"intake": "weird"})["steps"][0]["status"] == "pending"

    ap = approval_payload("use_location", "travel", ["location"])
    assert ap["approval_id"].startswith("ap_") and len(ap["approval_id"]) == 11
    assert ap["status"] == "requested" and ap["expires_at"] is None
    ap2 = approval_payload("use_location", "travel", ["location"], approval_id="ap_fixed", expires_at=123)
    assert ap2["approval_id"] == "ap_fixed" and ap2["expires_at"] == 123
    ap3 = approval_payload("use_location", "travel", ["location"])
    assert ap3["approval_id"] != ap["approval_id"]

    art = artifact_payload("a1", "plan", 2, "file://x")
    assert art == {
        "artifact_id": "a1", "type": "plan", "version": 2, "ref": "file://x",
        "sha256": None, "status": "ready",
    }
    assert artifact_payload("a1", "plan", 2, "ref", sha256="abc")["sha256"] == "abc"


# ---------------------------------------------------------------- tickets


def test_board_open_validation_and_ids():
    board = TicketBoard("run_x")
    t1 = board.open(department="travel", role="intake", goal="g" * 500)
    assert t1.ticket_id == "t1" and t1.run_id == "run_x" and t1.status == "open" and t1.version == 1
    assert len(t1.goal) == 200
    lead = board.open(department="energy", role="lead")
    assert lead.ticket_id == "t2"
    t3 = board.open(department="travel", role="routes", parent_id=t1.ticket_id)
    assert t3.parent_id == "t1"

    with pytest.raises(ValueError):
        board.open(department="unknown", role="intake")
    with pytest.raises(ValueError):
        board.open(department="travel", role="weekly")
    with pytest.raises(ValueError):
        board.open(department="travel", role="intake", parent_id="t999")
    with pytest.raises(ValueError):
        board.open(department="energy", role="routes")


def test_board_lifecycle_and_events():
    got = []
    board = TicketBoard("r1", emit=lambda k, p: got.append((k, p)))
    t = board.open(department="travel", role="intake")
    assert len(got) == 1 and got[0][0] == "item" and got[0][1]["version"] == 1

    board.start(t.ticket_id)
    assert t.status == "running" and t.started_at is not None and t.version == 2
    with pytest.raises(ValueError):
        board.start(t.ticket_id)
    with pytest.raises(ValueError):
        board.start("missing")

    board.finish(t.ticket_id, summary="s" * 400, evidence_refs=("e1",), artifact_refs=("a1",))
    assert t.status == "done" and len(t.summary) == 200 and t.version == 3
    assert t.evidence_refs == ["e1"] and t.artifact_refs == ["a1"]
    assert t.finished_at is not None and t.event()["elapsed_ms"] is not None
    assert len(got) == 3

    with pytest.raises(ValueError):
        board.finish(t.ticket_id)
    with pytest.raises(ValueError):
        board.finish(t.ticket_id, status="failed")
    with pytest.raises(ValueError):
        board.block(t.ticket_id, "X")
    assert len(got) == 3


def test_board_finish_open_direct_and_failed():
    board = TicketBoard("r1")
    t = board.open(department="travel", role="routes")
    board.finish(t.ticket_id, status="failed", error={"code": "E", "message": "boom"})
    assert t.status == "failed" and t.error == {"code": "E", "message": "boom"}
    assert t.version == 2
    with pytest.raises(ValueError):
        board.finish(t.ticket_id)

    t2 = board.open(department="travel", role="routes")
    with pytest.raises(ValueError):
        board.finish(t2.ticket_id, status="weird")
    assert t2.status == "open"


def test_board_block_and_cancel_all():
    got = []
    board = TicketBoard("r1", emit=lambda k, p: got.append((k, p)))
    t1 = board.open(department="travel", role="intake")
    board.start(t1.ticket_id)
    board.block(t1.ticket_id, "NEED_LOCATION")
    assert t1.status == "blocked" and t1.error == {"code": "NEED_LOCATION", "message": "NEED_LOCATION"}
    assert t1.finished_at is not None and t1.version == 3
    with pytest.raises(ValueError):
        board.block(t1.ticket_id, "AGAIN")
    with pytest.raises(ValueError):
        board.finish(t1.ticket_id)
    with pytest.raises(ValueError):
        board.block("missing", "X")

    t2 = board.open(department="travel", role="routes")
    board.block(t2.ticket_id, "NO_ROUTE", "没有可用路线")
    assert t2.error == {"code": "NO_ROUTE", "message": "没有可用路线"}

    t3 = board.open(department="energy", role="intake")
    board.start(t3.ticket_id)
    t4 = board.open(department="energy", role="estimate")
    t5 = board.open(department="energy", role="candidates")
    board.finish(t5.ticket_id)
    assert board.cancel_all() == 2
    assert t3.status == "cancelled" and t4.status == "cancelled" and t5.status == "done"
    assert t3.version == 3 and t4.version == 2
    assert t3.finished_at is not None and t4.finished_at is not None
    assert board.cancel_all() == 0

    tree = board.tree()
    assert [x["ticket_id"] for x in tree] == ["t1", "t2", "t3", "t4", "t5"]
    summary = board.summary()
    assert summary["run_id"] == "r1" and summary["total"] == 5
    assert summary["by_status"]["blocked"] == 2
    assert summary["by_status"]["cancelled"] == 2
    assert summary["by_status"]["done"] == 1
    assert summary["tickets"] == tree
    assert board.get("t3") is t3 and board.get("nope") is None


def test_board_emit_failure_does_not_break_state_machine():
    def boom(k, p):
        raise RuntimeError("bad listener")

    board = TicketBoard("r1", emit=boom)
    t = board.open(department="travel", role="intake")
    board.start(t.ticket_id)
    board.finish(t.ticket_id, summary="ok")
    assert t.status == "done" and t.version == 3
    assert board.tree()[0]["status"] == "done"


# ---------------------------------------------------------------- scope


def test_scoped_context_whitelist_and_reserved_fields():
    inputs = {
        "message": "hi", "slots": {"a": 1}, "user_location": "beijing",
        "location_consent": True, "secret": "drop-me", "role": "hacked",
        "evidence_refs": ["nope"],
    }
    ctx = scoped_context(
        "intake", inputs, evidence_refs=("e1", "e2"), department="travel"
    )
    assert set(ctx.keys()) == {"role", "evidence_refs", "message", "slots", "user_location", "location_consent"}
    assert ctx["role"] == "intake"
    assert ctx["evidence_refs"] == ["e1", "e2"]
    assert ctx["message"] == "hi"

    energy_ctx = scoped_context("weekly", {"plan": 1, "today": 2, "tracker": 3, "extra": 4}, department="energy")
    assert set(energy_ctx.keys()) == {"role", "evidence_refs", "plan", "today", "tracker"}

    # unknown role keeps all keys
    unknown = scoped_context("mystery", {"a": 1, "b": 2, "role": "x"}, department="travel")
    assert unknown["role"] == "mystery"
    assert unknown["a"] == 1 and unknown["b"] == 2 and unknown["evidence_refs"] == []


def test_scoped_context_budget_truncates_strings_then_drops_keys():
    big = "x" * 1000
    inputs = {k: big for k in ("origin", "destination", "depart_at", "modes", "slots", "location")}
    ctx = scoped_context("routes", inputs, evidence_refs=["e1"], max_tokens=300, department="travel")
    assert ctx["role"] == "routes" and ctx["evidence_refs"] == ["e1"]
    assert _tokens(ctx) <= 300
    # deterministic: whitelist order yields keys, trailing keys dropped first
    present = [k for k in ("origin", "destination", "depart_at", "modes", "slots", "location") if k in ctx]
    assert present == ["origin", "destination", "depart_at", "modes", "slots", "location"][: len(present)]
    if "origin" in ctx:
        assert len(ctx["origin"]) <= 120


def test_scoped_context_drops_all_optional_keys_and_keeps_evidence():
    ctx = scoped_context(
        "routes",
        {"origin": "a" * 500, "destination": "b" * 500, "slots": "c" * 500},
        evidence_refs=["e1", "e2", "e3"],
        max_tokens=40,
        department="travel",
    )
    assert ctx["role"] == "routes"
    assert "evidence_refs" in ctx
    assert _tokens(ctx) <= 40
    for k in ("origin", "destination", "slots"):
        assert k not in ctx
    assert ctx["evidence_refs"] == ["e1", "e2", "e3"]


def test_scoped_context_trims_evidence_refs_as_last_resort():
    refs = [f"https://example.com/evidence/{i:03d}" for i in range(30)]
    ctx = scoped_context("intake", {"message": "m" * 800}, evidence_refs=refs, max_tokens=80, department="travel")
    assert ctx["role"] == "intake"
    assert "message" not in ctx
    assert ctx["evidence_refs"] == refs[: len(ctx["evidence_refs"])]
    assert len(ctx["evidence_refs"]) < len(refs)
    assert _tokens(ctx) <= 80


def test_scoped_context_within_budget_unchanged():
    inputs = {"message": "短消息", "slots": {"city": "北京"}}
    ctx = scoped_context("intake", inputs, evidence_refs=["e1"], department="travel")
    assert ctx == {"role": "intake", "evidence_refs": ["e1"], "message": "短消息", "slots": {"city": "北京"}}


def test_role_whitelist_coverage():
    for dept, roles in PLAN_STEPS.items():
        for role in roles:
            assert (dept, role) in ROLE_WHITELIST
    assert ("travel", "reviewer") in ROLE_WHITELIST
    assert ("energy", "presenter") in ROLE_WHITELIST


# ---------------------------------------------------------------- policy


def test_policy():
    assert TRAVEL_APPROVALS == frozenset({"use_location", "navigate_map", "write_preference"})
    assert ENERGY_APPROVALS == frozenset({"write_profile", "apply_delegation_level", "start_tracking"})
    assert needs_approval("travel", "use_location") is True
    assert needs_approval("travel", "write_preference") is True
    assert needs_approval("travel", "calc_carbon") is False
    assert needs_approval("energy", "write_profile") is True
    assert needs_approval("energy", "start_tracking") is True
    assert needs_approval("energy", "use_location") is False
    assert needs_approval("shared", "write_profile") is False

    assert ROLE_TOKEN_CAPS["travel"]["reviewer"] == 1200
    assert ROLE_TOKEN_CAPS["energy"]["weekly"] == 800
    assert budget_guard(100, 900) == {"over": False, "remaining": 800}
    assert budget_guard(900, 900) == {"over": False, "remaining": 0}
    assert budget_guard(1200, 900) == {"over": True, "remaining": 0}
    assert single_writer_ok(None, "a") is True
    assert single_writer_ok("a", "a") is True
    assert single_writer_ok("a", "b") is False


# ---------------------------------------------------------------- orchestrator


class RecordingAdapter:
    def __init__(self, result=None, exc=None):
        self.result = result
        self.exc = exc
        self.calls = []

    def run(self, **kwargs):
        self.calls.append(kwargs)
        if self.exc is not None:
            raise self.exc
        return self.result


def test_orchestrator_general_no_events_no_tickets():
    got = []
    orch = CompanyOrchestrator(emit=lambda k, p: got.append((k, p)))
    adapter = RecordingAdapter(result={"response": "x"})
    res = orch.handle(user_id="u1", message="你好呀", conversation_id="c1", adapter=adapter)
    assert isinstance(res, CompanyResult)
    assert res.direct is True and res.department == "general"
    assert res.tickets == [] and res.plan is None and res.response is None and res.error is None
    assert got == [] and adapter.calls == []


def test_orchestrator_travel_fake_adapter_plan_and_events():
    got = []
    orch = CompanyOrchestrator(emit=lambda k, p: got.append((k, p)))
    observations = {}

    class FakeTravelAdapter:
        def run(self, *, board, lead, message, user_id, conversation_id, scope, policy, token_caps):
            observations["lead_status"] = lead.status
            observations["lead_role"] = lead.role
            observations["lead_budget"] = lead.budget
            observations["token_caps"] = token_caps
            observations["policy"] = policy
            observations["run_id"] = lead.run_id
            assert lead.run_id == board.run_id
            for role in ("intake", "verify_places", "routes", "carbon_cost", "reviewer", "presenter"):
                t = board.open(
                    department="travel", role=role, parent_id=lead.ticket_id,
                    goal=role, inputs={"message": message},
                )
                assert t.run_id == lead.run_id
                board.start(t.ticket_id)
                if role == "reviewer":
                    board.block(t.ticket_id, "UNVERIFIED", "地点未核验")
                else:
                    board.finish(t.ticket_id, summary=f"{role} ok", evidence_refs=[f"ev-{role}"])
            ctx = scope("routes", {"origin": "家", "destination": "公司", "secret": "x"}, evidence_refs=["e1"])
            observations["scoped"] = ctx
            return {
                "status": "done",
                "summary": "出行方案已生成",
                "evidence_refs": ["ev-1"],
                "artifact_refs": ["art-1"],
                "response": {"answer": "坐地铁"},
            }

    res = orch.handle(
        user_id="u1", message="从家到公司怎么走", conversation_id="c1",
        adapter=FakeTravelAdapter(), run_id="run_fixed", trace={"trace_id": "t"},
    )
    assert res.direct is False and res.department == "travel"
    assert res.response == {"answer": "坐地铁"}
    assert res.error is None
    assert observations["lead_status"] == "running"
    assert observations["lead_role"] == "lead"
    assert observations["lead_budget"] == {"tokens": 1200}
    assert observations["token_caps"] == ROLE_TOKEN_CAPS["travel"]
    assert observations["policy"] is policy_mod
    assert observations["run_id"] == "run_fixed"
    assert "secret" not in observations["scoped"]
    assert observations["scoped"]["role"] == "routes" and observations["scoped"]["origin"] == "家"

    kinds = [k for k, _ in got]
    assert kinds[0] == EVENT_PLAN and got[0][1]["version"] == 1 and got[0][1]["department"] == "travel"
    assert got[0][1]["steps"] == [
        {"id": s, "title": STEP_TITLES[s], "status": "pending"} for s in PLAN_STEPS["travel"]
    ]
    assert kinds[-1] == EVENT_PLAN and got[-1][1]["version"] == 2
    assert all(k == EVENT_ITEM for k in kinds[1:-1])

    final_plan = res.plan
    assert final_plan == got[-1][1]
    statuses = {s["id"]: s["status"] for s in final_plan["steps"]}
    assert statuses == {
        "intake": "done", "verify_places": "done", "routes": "done",
        "carbon_cost": "done", "reviewer": "blocked", "presenter": "done",
    }

    tickets = res.tickets
    assert len(tickets) == 7
    assert all(t["ticket_id"] for t in tickets)
    lead_ev = tickets[0]
    assert lead_ev["role"] == "lead" and lead_ev["status"] == "done"
    assert lead_ev["summary"] == "出行方案已生成"
    assert lead_ev["evidence_refs"] == ["ev-1"] and lead_ev["artifact_refs"] == ["art-1"]
    assert lead_ev["version"] == 3 and lead_ev["elapsed_ms"] is not None
    # item events equal final ticket snapshots
    item_payloads = [p for k, p in got if k == EVENT_ITEM]
    assert len(item_payloads) == 3 + 6 * 3  # lead open+start+finish + 6 roles * 3
    assert item_payloads[-1]["ticket_id"] == lead_ev["ticket_id"]
    # version increments on each transition
    reviewer_ev = [t for t in tickets if t["role"] == "reviewer"][0]
    assert reviewer_ev["status"] == "blocked" and reviewer_ev["version"] == 3
    assert reviewer_ev["error"]["code"] == "UNVERIFIED"


def test_orchestrator_blocked_result():
    got = []
    orch = CompanyOrchestrator(emit=lambda k, p: got.append((k, p)))

    class BlockedAdapter:
        def run(self, **kwargs):
            return {
                "status": "blocked",
                "error_code": "NEED_APPROVAL",
                "summary": "需要用户授权位置",
                "response": {"ask": "location"},
            }

    res = orch.handle(user_id="u1", message="帮我规划节能方案", conversation_id="c1", adapter=BlockedAdapter())
    assert res.direct is False and res.department == "energy"
    assert res.response == {"ask": "location"}
    assert res.error == {"code": "NEED_APPROVAL", "message": "需要用户授权位置"}
    lead = res.tickets[0]
    assert lead["status"] == "blocked" and lead["error"]["code"] == "NEED_APPROVAL"
    assert lead["version"] == 3 and lead["finished_at"] is not None
    assert res.plan["version"] == 2
    # no step tickets opened -> all pending
    assert all(s["status"] == "pending" for s in res.plan["steps"])
    assert [k for k, _ in got].count(EVENT_PLAN) == 2


def test_orchestrator_exception_does_not_propagate():
    got = []
    orch = CompanyOrchestrator(emit=lambda k, p: got.append((k, p)))
    adapter = RecordingAdapter(exc=ValueError("bad adapter"))
    res = orch.handle(user_id="u1", message="今天天气如何，要出行", conversation_id="c1", adapter=adapter)
    assert res.direct is False and res.department == "travel"
    assert res.error == {"code": "INTERNAL", "message": "ValueError"}
    assert res.response is None
    lead = res.tickets[0]
    assert lead["status"] == "failed" and lead["error"] == {"code": "INTERNAL", "message": "ValueError"}
    assert lead["version"] == 3 and lead["finished_at"] is not None
    assert res.plan["version"] == 2 and all(s["status"] == "pending" for s in res.plan["steps"])
    assert got[0][0] == EVENT_PLAN and got[-1][0] == EVENT_PLAN


def test_orchestrator_generates_run_id_and_uses_global_emitter_when_none():
    got = []
    with emitter(lambda k, p: got.append((k, p))):
        orch = CompanyOrchestrator()
        res = orch.handle(
            user_id="u1", message="空调节电", conversation_id="c1",
            adapter=RecordingAdapter(result={"response": "ok"}),
        )
    assert res.department == "energy"
    assert got and got[0][0] == EVENT_PLAN and got[0][1]["department"] == "energy"
    assert got[0][1]["steps"][0]["id"] == "intake" and got[0][1]["steps"][-1]["id"] == "presenter"
    assert [k for k, _ in got].count(EVENT_PLAN) == 2
    assert got[-1][1]["version"] == 2


def test_orchestrator_self_emit_isolated_from_global_emitter():
    global_got = []
    local_got = []
    orch = CompanyOrchestrator(emit=lambda k, p: local_got.append((k, p)))
    with emitter(lambda k, p: global_got.append((k, p))):
        res = orch.handle(
            user_id="u1", message="从家到公司怎么走", conversation_id="c1",
            adapter=RecordingAdapter(result={"response": "r"}),
        )
    assert res.department == "travel"
    assert local_got and not global_got
    assert local_got[0][0] == EVENT_PLAN


def test_adapters_package_is_empty_marker():
    assert isinstance(_adapters_doc, str)
