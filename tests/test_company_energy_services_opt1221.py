"""Energy company service wiring tests (pure, deterministic, no LLM/DB)."""
import json
import os
import tempfile
from types import SimpleNamespace

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="company_energy_svc_"))

import pytest

from agent.company.services import energy_services as svc
from agent.energy import constraint_application, estimation
from agent.energy.delegation import should_ask_confirmation
from agent.energy.models import HouseholdProfile

IDS = ["ac_temp_up_1c", "unplug_standby", "fridge_temp_setting", "led_replace_incandescent"]
PROFILE = {
    "excluded_actions": ["fridge_temp_setting"],
    "already_doing": ["unplug_standby"],
    "has_incandescent": True,
    "priority": "easy",
}


def _assert_shape(out):
    assert isinstance(out, dict)
    for key in ("status", "summary", "evidence_refs"):
        assert key in out


# ------------------------------------------------------------------ reviewer


def test_reviewer_parity_with_direct_evaluate_candidates():
    direct_kept, direct_app = constraint_application.evaluate_candidates(IDS, PROFILE)
    ctx = {
        "candidates": [
            "ac_temp_up_1c",
            {"id": "unplug_standby"},
            {"candidate_id": "fridge_temp_setting"},
            {"id": "led_replace_incandescent"},
        ],
        "constraints": PROFILE,
        "delegation_level": 1,
        "evidence_refs": ["ev:1", "ev:2"],
    }
    out = svc.reviewer_service(ctx)
    _assert_shape(out)
    assert out["status"] == "ok"
    assert out["summary"] == f"审核通过 {len(direct_kept)}/{len(IDS)} 项"
    assert out["data"]["kept_ids"] == direct_kept == ["ac_temp_up_1c", "led_replace_incandescent"]
    assert out["data"]["application"] == direct_app
    assert out["data"]["needs_confirmation"] is False
    assert out["evidence_refs"] == ["ev:1", "ev:2"]


def test_reviewer_ids_dedupe_order_and_ignores_none_and_other_types():
    out = svc.reviewer_service(
        {
            "candidates": [
                {"id": None},
                {"candidate_id": None},
                {"id": None, "candidate_id": "ac_clean_filter"},
                "ac_clean_filter",
                123,
                {"id": "ac_temp_up_1c"},
                "ac_temp_up_1c",
            ],
            "constraints": {},
        }
    )
    assert out["status"] == "ok"
    assert out["data"]["application"]["candidate_ids"] == ["ac_clean_filter", "ac_temp_up_1c"]
    assert out["data"]["kept_ids"] == ["ac_clean_filter", "ac_temp_up_1c"]
    assert out["summary"] == "审核通过 2/2 项"


def test_reviewer_all_excluded_with_application_record():
    out = svc.reviewer_service(
        {
            "candidates": ["ac_temp_up_1c"],
            "constraints": {"excluded_actions": ["ac_temp_up_1c"]},
            "evidence_refs": ["ev:x"],
        }
    )
    _assert_shape(out)
    assert out["status"] == "blocked"
    assert out["reason_code"] == "ALL_EXCLUDED"
    assert out["summary"] == "所有候选均被家庭约束排除"
    assert out["evidence_refs"] == ["ev:x"]
    app = out["data"]["application"]
    assert app["kept_ids"] == []
    assert app["candidate_ids"] == ["ac_temp_up_1c"]
    assert app["decisions"][0]["outcome"] == "excluded"


def test_reviewer_invalid_candidate_id_is_blocked():
    out = svc.reviewer_service({"candidates": ["definitely_not_an_action"], "constraints": {}})
    _assert_shape(out)
    assert out["status"] == "blocked"
    assert out["reason_code"] == "INVALID_CANDIDATES"


def test_reviewer_value_error_from_evaluate_candidates_is_invalid(monkeypatch):
    def boom(ids, profile, *a, **kw):
        raise ValueError("secret-token")

    monkeypatch.setattr(constraint_application, "evaluate_candidates", boom)
    out = svc.reviewer_service({"candidates": ["ac_temp_up_1c"], "constraints": {}})
    assert out["status"] == "blocked"
    assert out["reason_code"] == "INVALID_CANDIDATES"
    assert "secret-token" not in json.dumps(out, ensure_ascii=False)


def test_reviewer_no_candidates_is_blocked():
    for candidates in ([], None, [None, {}], "ac_temp_up_1c"):
        out = svc.reviewer_service({"candidates": candidates, "evidence_refs": ["ev:e"]})
        _assert_shape(out)
        assert out["status"] == "blocked"
        assert out["reason_code"] == "NO_CANDIDATES"
        assert out["summary"] == "没有可审核的候选行动"
        assert out["evidence_refs"] == ["ev:e"]


def test_reviewer_constraints_list_exclusion_and_non_str_list_ignored():
    out = svc.reviewer_service(
        {
            "candidates": ["ac_temp_up_1c", "unplug_standby"],
            "constraints": ["ac_temp_up_1c"],
        }
    )
    assert out["status"] == "ok"
    assert out["data"]["kept_ids"] == ["unplug_standby"]
    assert out["data"]["application"]["inputs"]["excluded_actions"] == ["ac_temp_up_1c"]

    ignored = svc.reviewer_service(
        {
            "candidates": ["ac_temp_up_1c", "unplug_standby"],
            "constraints": ["ac_temp_up_1c", {"id": "unplug_standby"}],
        }
    )
    assert ignored["status"] == "ok"
    assert ignored["data"]["kept_ids"] == ["ac_temp_up_1c", "unplug_standby"]
    assert ignored["data"]["application"]["inputs"]["excluded_actions"] == []


@pytest.mark.parametrize("level,expected", [(0, False), (1, False), (2, True), (3, True)])
def test_reviewer_delegation_level_needs_confirmation(level, expected):
    assert should_ask_confirmation(level) is expected
    out = svc.reviewer_service(
        {"candidates": ["ac_temp_up_1c"], "constraints": {}, "delegation_level": level}
    )
    assert out["status"] == "ok"
    assert out["data"]["needs_confirmation"] is expected


@pytest.mark.parametrize("level", [None, "2", True, 2.5])
def test_reviewer_non_int_delegation_level_does_not_confirm(level):
    out = svc.reviewer_service(
        {"candidates": ["ac_temp_up_1c"], "constraints": {}, "delegation_level": level}
    )
    assert out["status"] == "ok"
    assert out["data"]["needs_confirmation"] is False


def test_reviewer_exception_is_redacted(monkeypatch):
    def boom(ids, profile, *a, **kw):
        raise RuntimeError("secret-token")

    monkeypatch.setattr(constraint_application, "evaluate_candidates", boom)
    out = svc.reviewer_service(
        {"candidates": ["ac_temp_up_1c"], "constraints": {}, "evidence_refs": ["ev:r"]}
    )
    _assert_shape(out)
    assert out["status"] == "blocked"
    assert out["reason_code"] == "REVIEW_ERROR"
    assert out["summary"] == "约束审核不可用"
    assert out["evidence_refs"] == ["ev:r"]
    assert "secret-token" not in json.dumps(out, ensure_ascii=False)


# ------------------------------------------------------------------ estimate


def test_estimate_missing_household_is_blocked():
    for ctx in ({"household": {}}, {}, {"household": None}, {"household": "bad"}):
        out = svc.estimate_service(ctx)
        _assert_shape(out)
        assert out["status"] == "blocked"
        assert out["reason_code"] == "NEED_HOUSEHOLD"
        assert out["summary"] == "缺少家庭信息"


def test_estimate_synthetic_household_is_deterministic():
    household = {
        "city": "北京",
        "family_size": 3,
        "appliances": ["洗衣机", "电热水器"],
        "monthly_electricity_bill": 200,
    }
    ctx = {"household": household, "usage": {"kwh": 420}, "evidence_refs": ["ev:h"]}
    first = svc.estimate_service(ctx)
    second = svc.estimate_service(ctx)
    direct = estimation.household_electricity_scenario(
        HouseholdProfile.from_dict({**household, "user_id": "household"})
    )
    _assert_shape(first)
    assert first == second
    assert first["status"] == "ok"
    assert first["evidence_refs"] == ["ev:h"]
    assert first["data"]["estimate"] == direct
    assert first["data"]["estimate"]["monthly_bill_cny"] == 200
    assert first["data"]["estimate"]["electricity_kwh_range"]["low"] == pytest.approx(200 / .8469, abs=.001)


def test_estimate_insufficient_household_facts_is_blocked():
    out = svc.estimate_service({"household": {"city": "北京"}})
    _assert_shape(out)
    assert out["status"] == "blocked"
    assert out["reason_code"] == "NEED_HOUSEHOLD"


def test_estimate_exception_is_redacted(monkeypatch):
    def boom(profile):
        raise RuntimeError("secret-token")

    monkeypatch.setattr(estimation, "household_electricity_scenario", boom)
    out = svc.estimate_service(
        {"household": {"city": "北京", "monthly_electricity_bill": 200}, "evidence_refs": ["ev:e"]}
    )
    _assert_shape(out)
    assert out["status"] == "blocked"
    assert out["reason_code"] == "ESTIMATE_ERROR"
    assert out["summary"] == "估算不可用"
    assert out["evidence_refs"] == ["ev:e"]
    assert "secret-token" not in json.dumps(out, ensure_ascii=False)


# ----------------------------------------------------------------- presenter


def test_presenter_passthrough_without_fabricating_response_or_artifact():
    plan = {"steps": ["c1"]}
    alternatives = [{"id": "alt1"}]
    sources = ["src:v1"]
    out = svc.presenter_service(
        {
            "plan": plan,
            "alternatives": alternatives,
            "sources": sources,
            "evidence_refs": ["ev:p"],
        }
    )
    _assert_shape(out)
    assert out["status"] == "ok"
    assert out["summary"] == "已整理节能方案"
    assert out["evidence_refs"] == ["ev:p"]
    assert out["data"] == {"plan": plan, "alternatives": alternatives, "sources": sources}
    dumped = json.dumps(out, ensure_ascii=False)
    assert "shown" not in dumped and "presentation" not in out["data"]
    for forbidden in ("response", "artifact", "artifacts"):
        assert forbidden not in out
        assert forbidden not in out["data"]
    for claim in ("已写入", "已执行", "已保存"):
        assert claim not in out["summary"]


def test_presenter_defaults_missing_alternatives_and_sources():
    out = svc.presenter_service({"plan": None})
    assert out["status"] == "ok"
    assert out["data"] == {"plan": None, "alternatives": [], "sources": []}


def test_presenter_broken_plan_object_does_not_raise_or_leak(monkeypatch):
    def boom(plan, profile, *a, **kw):
        raise RuntimeError("secret-token")

    monkeypatch.setattr(svc.presentation, "energy_presentation", boom)

    class FakePlan:
        actions = []
        profile_snapshot = SimpleNamespace(priority="easy", family_size=3)

        def to_dict(self):
            return {"variant_plans": {}}

    out = svc.presenter_service(
        {"plan": FakePlan(), "alternatives": [], "sources": [], "evidence_refs": ["ev:p"]}
    )
    assert out["status"] == "ok"
    assert "presentation" not in out["data"]
    assert "secret-token" not in json.dumps(out, ensure_ascii=False, default=str)


# ------------------------------------------------------------ build_services


def test_build_services_wires_reviewer_estimate_presenter_and_merges_overrides():
    services = svc.build_services()
    assert set(services) == {"reviewer", "estimate", "presenter"}
    assert services["reviewer"] is svc.reviewer_service
    assert services["estimate"] is svc.estimate_service
    assert services["presenter"] is svc.presenter_service
    # domain-stack roles are not faked
    for role in ("intake", "candidates", "weekly"):
        assert role not in services

    custom = lambda ctx: {"status": "ok", "summary": "custom", "evidence_refs": []}
    merged = svc.build_services({"reviewer": custom, "weekly": custom})
    assert merged is not services
    assert merged["reviewer"] is custom
    assert merged["weekly"] is custom
    assert merged["estimate"] is svc.estimate_service
    assert services["reviewer"] is svc.reviewer_service
    assert "weekly" not in services
