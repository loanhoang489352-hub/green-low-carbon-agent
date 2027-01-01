"""Tests for travel department service wiring (deterministic guards only)."""
import json
import os
import tempfile
from copy import deepcopy

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="company_travel_services_"))

from agent.company.services.travel_services import (
    build_services,
    carbon_service,
    presenter_service,
    reviewer_service,
)
from agent.travel import comparable_carbon, plan_check


# ------------------------------------------------------------------ fixtures

def _routes():
    return [
        {"type": "公交+地铁", "distance_km": 8.0, "duration_min": 25,
         "score": 0.8, "recommendation_eligible": True},
        {"type": "骑行", "distance_km": 7.0, "duration_min": 28,
         "score": 0.9, "recommendation_eligible": True},
        {"type": "自驾", "distance_km": 10.0, "duration_min": 20,
         "score": 0.4, "recommendation_eligible": True},
    ]


def _plan_data(routes, recommended, weather=None):
    return {"routes": routes, "recommended": recommended, "weather": weather or {}}


def _reviewer_ctx(routes, recommended, weather=None, refs=("ev:routes",)):
    return {
        "role": "reviewer",
        "candidates": routes,
        "constraints": [],
        "evidence_refs": list(refs),
        "slots": {"recommended": recommended, "weather": weather or {}},
    }


def _carbon_route(carbon_kg, **overrides):
    route = {
        "type": "公共交通（含铁路）",
        "duration_min": 30,
        "carbon_kg": carbon_kg,
        "carbon_unit": "kgCO2e/人次",
        "carbon_boundary": "operational_wtt_and_ttw",
        "carbon_factor_version": "2026.1",
        "carbon_factor_source": "factor:rail_synthetic",
    }
    route.update(overrides)
    return route


def _assert_parity(ctx, data):
    direct = plan_check.check_plan(data)
    out = reviewer_service(ctx)
    check = out["data"]["plan_check"]
    assert check["status"] == direct.status
    assert check["problems"] == list(direct.problems)
    assert check["recommended_index"] == direct.recommended_index
    assert check["eligible_indexes"] == list(direct.eligible_indexes)
    assert (out["status"] == "ok") == (direct.status == "complete")
    return out, direct


# ------------------------------------------------------------------ reviewer

def test_reviewer_passes_valid_recommendation_with_parity():
    routes = _routes()
    ctx = _reviewer_ctx(routes, routes[1], weather={"weathercode": 0})
    out, direct = _assert_parity(ctx, _plan_data(_routes(), _routes()[1], {"weathercode": 0}))
    assert out["status"] == "ok"
    assert out["evidence_refs"] == ["ev:routes"]
    assert out["data"]["plan_check"]["problems"] == []
    assert direct.status == "complete"
    assert "通过" in out["summary"]


def test_reviewer_blocks_ineligible_recommendation_with_parity():
    routes = _routes()
    weather = {"weathercode": 65}
    ctx = _reviewer_ctx(routes, routes[1], weather=weather)
    out, direct = _assert_parity(ctx, _plan_data(_routes(), _routes()[1], weather))
    assert direct.status == "partial"
    assert out["status"] == "blocked"
    assert out["data"]["plan_check"]["problems"] == ["recommendation_ineligible"]
    assert out["reason_code"] == "RECOMMENDATION_INELIGIBLE"
    assert "recommendation_ineligible" in out["summary"]
    assert out["evidence_refs"] == ["ev:routes"]


def test_reviewer_blocks_recommendation_not_in_routes_with_parity():
    routes = _routes()
    ghost = {"type": "地铁", "distance_km": 5.0, "duration_min": 15, "score": 0.99}
    ctx = _reviewer_ctx(routes, ghost)
    out, direct = _assert_parity(ctx, _plan_data(_routes(), deepcopy(ghost)))
    assert direct.status == "partial"
    assert out["status"] == "blocked"
    assert out["data"]["plan_check"]["problems"] == ["recommendation_not_observed"]
    assert out["reason_code"] == "RECOMMENDATION_NOT_OBSERVED"
    assert "recommendation_not_observed" in out["summary"]


def test_reviewer_blocks_cycling_in_bad_weather_with_parity():
    routes = _routes()
    weather = {"cycling_ok": False}
    ctx = _reviewer_ctx(routes, routes[1], weather=weather)
    out, _ = _assert_parity(ctx, _plan_data(_routes(), _routes()[1], weather))
    assert out["status"] == "blocked"
    assert "recommendation_ineligible" in out["data"]["plan_check"]["problems"]
    assert out["data"]["plan_check"]["eligible_indexes"] == [0, 2]


def test_reviewer_blocks_empty_routes_with_parity():
    ctx = _reviewer_ctx([], None)
    out, direct = _assert_parity(ctx, _plan_data([], None))
    assert direct.status == "partial"
    assert out["status"] == "blocked"
    assert out["reason_code"] == "NO_ELIGIBLE_ROUTE"
    assert "no_eligible_route" in out["summary"]


def test_reviewer_uses_recommendation_alias_and_missing_routes_parity():
    # slots may carry "recommendation" instead of "recommended"
    routes = _routes()
    ctx = _reviewer_ctx(routes, None, weather={"weathercode": 0})
    ctx["slots"] = {"recommendation": routes[1], "weather": {"weathercode": 0}}
    out, direct = _assert_parity(ctx, _plan_data(_routes(), _routes()[1], {"weathercode": 0}))
    assert out["status"] == "ok"
    assert direct.status == "complete"


# -------------------------------------------------------------------- carbon

def test_carbon_picks_same_basis_winner():
    low = _carbon_route(1.0, duration_min=40)
    high = _carbon_route(2.0, duration_min=20)
    routes = [high, low]
    out = carbon_service({
        "routes": routes,
        "factors_ref": "cf:2026",
        "slots": {},
        "evidence_refs": ["ev:carbon"],
    })
    assert out["status"] == "ok"
    assert out["data"]["recommendation"] is low
    assert out["data"]["options"] == routes
    assert out["data"]["carbon_choice"] == comparable_carbon.route_label(low)
    assert "1.00" in out["data"]["carbon_choice"]
    assert "2" in out["summary"]
    assert out["data"]["carbon_choice"] in out["summary"]
    assert out["evidence_refs"] == ["ev:carbon"]


def test_carbon_insufficient_same_basis_is_ok_without_winner():
    # single route -> no within-basis peer to compare
    only = _carbon_route(1.5)
    out = carbon_service({"routes": [only], "evidence_refs": ["ev:c"]})
    assert out["status"] == "ok"
    assert out["data"]["recommendation"] is None
    assert out["data"]["carbon_choice"] is None
    assert out["data"]["options"] == [only]
    assert "同口径候选不足" in out["summary"]
    assert "保留分段值" in out["summary"]

    # different basis (factor revision drift) -> not comparable
    a = _carbon_route(1.0)
    b = _carbon_route(2.0, carbon_factor_version="other")
    out2 = carbon_service({"routes": [a, b]})
    assert out2["status"] == "ok"
    assert out2["data"]["recommendation"] is None
    assert "同口径候选不足" in out2["summary"]

    # overlapping ranges -> not comparable
    lo = _carbon_route(1.0, carbon_kg_range={"low": 1.0, "high": 2.5})
    hi = _carbon_route(2.0, carbon_kg_range={"low": 1.5, "high": 3.0})
    out3 = carbon_service({"routes": [lo, hi]})
    assert out3["status"] == "ok"
    assert out3["data"]["recommendation"] is None


def test_carbon_missing_routes_is_blocked():
    for value in (None, [], "routes", {"a": 1}, ()):
        out = carbon_service({"routes": value, "evidence_refs": ["ev:x"]})
        assert out["status"] == "blocked"
        assert out["reason_code"] == "MISSING_ROUTES"
        assert out["summary"] == "缺少可比较的路线"
        assert out["evidence_refs"] == ["ev:x"]
        assert isinstance(out, dict)
    assert carbon_service({})["status"] == "blocked"


def test_carbon_malformed_route_never_raises():
    for routes in (
        ["not-a-route"],
        [None],
        [{"carbon_unit": object()}],
        [_carbon_route(1.0, carbon_boundary=["bad"])],
    ):
        out = carbon_service({"routes": routes})
        assert isinstance(out, dict)
        assert out["status"] in ("ok", "blocked")
        assert isinstance(out["summary"], str)
        assert isinstance(out["evidence_refs"], list)


# ----------------------------------------------------------------- presenter

def test_presenter_passes_only_ref_backed_artifacts():
    keep = {"ref": "run:r1:travel", "type": "travel_routes"}
    keep_id = {"ref": "run:r1:map", "artifact_id": "a2"}
    artifacts = [
        keep,
        keep_id,
        {"type": "travel_routes"},               # no ref
        {"ref": ""},                              # empty ref
        {"ref": "   "},                           # blank ref
        {"ref": None},                            # null ref
        "not-a-dict",
        None,
    ]
    original = deepcopy(artifacts)
    ctx = {
        "options": [{"id": "o1"}, {"id": "o2"}],
        "recommendation": {"id": "o1"},
        "artifacts": artifacts,
        "confirmed": 1,
        "slots": {},
        "evidence_refs": ["ev:present"],
    }
    out = presenter_service(ctx)
    assert out["status"] == "ok"
    assert out["summary"] == "已整理 2 个候选方案"
    assert out["evidence_refs"] == ["ev:present"]
    data = out["data"]
    assert data["options"] == [{"id": "o1"}, {"id": "o2"}]
    assert data["recommendation"] == {"id": "o1"}
    assert data["confirmed"] is True
    assert data["artifacts"] == [keep, keep_id]
    assert "response" not in out
    assert "artifact" not in out
    assert "artifacts" not in out          # not promoted to top level
    assert artifacts == original            # input untouched


def test_presenter_never_fabricates_artifacts_or_response():
    out = presenter_service({"options": [], "artifacts": None, "confirmed": False})
    assert out["status"] == "ok"
    assert out["summary"] == "已整理 0 个候选方案"
    assert "response" not in out
    assert out["data"] == {
        "options": [],
        "recommendation": None,
        "confirmed": False,
        "artifacts": [],
    }


# ------------------------------------------------------------ error redaction

def test_reviewer_check_plan_exception_is_redacted(monkeypatch):
    def boom(_data):
        raise RuntimeError("secret-token")

    monkeypatch.setattr(plan_check, "check_plan", boom)
    out = reviewer_service(_reviewer_ctx(_routes(), _routes()[1]))
    assert out["status"] == "blocked"
    assert out["reason_code"] == "PLAN_CHECK_ERROR"
    assert out["summary"] == "方案校验不可用"
    assert out["evidence_refs"] == ["ev:routes"]
    blob = json.dumps(out, ensure_ascii=False, default=str)
    assert "secret-token" not in blob
    assert "RuntimeError" not in blob


def test_carbon_choose_carbon_exception_is_redacted(monkeypatch):
    def boom(_routes):
        raise RuntimeError("secret-token")

    monkeypatch.setattr(comparable_carbon, "choose_carbon", boom)
    out = carbon_service({"routes": [_carbon_route(1.0), _carbon_route(2.0)],
                          "evidence_refs": ["ev:c"]})
    assert out["status"] == "blocked"
    assert out["reason_code"] == "CARBON_COMPARE_ERROR"
    assert out["summary"] == "碳排比较不可用"
    assert out["evidence_refs"] == ["ev:c"]
    blob = json.dumps(out, ensure_ascii=False, default=str)
    assert "secret-token" not in blob
    assert "RuntimeError" not in blob


def test_all_services_always_return_contract_dict():
    for service, ctx in (
        (reviewer_service, {}),
        (reviewer_service, {"candidates": "bad", "slots": "bad"}),
        (carbon_service, {}),
        (presenter_service, {}),
        (presenter_service, {"options": "bad", "artifacts": "bad"}),
    ):
        out = service(ctx)
        assert isinstance(out, dict)
        assert "status" in out and "summary" in out and "evidence_refs" in out
        assert isinstance(out["summary"], str)
        assert isinstance(out["evidence_refs"], list)


# -------------------------------------------------------------- build_services

def test_build_services_defaults_and_overrides():
    base = build_services()
    assert set(base) == {"reviewer", "carbon_cost", "presenter"}
    assert base["reviewer"] is reviewer_service
    assert base["carbon_cost"] is carbon_service
    assert base["presenter"] is presenter_service

    assert build_services(None) == base
    assert build_services("not-a-dict") == base
    assert build_services({}) == base

    custom = lambda ctx: {"status": "ok", "summary": "custom", "evidence_refs": []}
    merged = build_services({"reviewer": custom})
    assert merged["reviewer"] is custom
    assert merged["carbon_cost"] is carbon_service
    assert merged["presenter"] is presenter_service
    assert merged is not base
    # base table must not be mutated
    assert build_services()["reviewer"] is reviewer_service
    # unknown keys are kept (e.g. future role wiring)
    extra = build_services({"intake": custom})
    assert extra["intake"] is custom
    assert extra["reviewer"] is reviewer_service
