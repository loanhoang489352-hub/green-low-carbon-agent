"""PM & Thesis Theory Production Wiring Tests (2027-01-02).

Verifies that all 4 previously unwired thesis engines are genuinely wired into production routes & handlers:
1. AdaptiveInterventionEngine (TTM 5-stage + 48h cooldown + barrier step-down)
2. BehaviorAdherenceReviewEngine (tri-state adherence review)
3. ContextualFramingBandit (framing arm selection + reward update on commitment/check-in)
4. energy_baseline_estimator (IPMVP Option C two-period bill verification pipeline)
Plus:
5. 3-scenario chip re-ranking writes ExposureChoiceLedger via POST /api/utility-weights
6. Scope toggle writes ScopedBeliefStore via POST /api/belief/scope-toggle
7. One-click If-Then commitment via POST /api/behavior/commit-intention
8. Unified '我的低碳成长' summary via GET /api/behavior/growth-summary
9. Static whitelist serves /behavior.js and /pm-theory-ux.js
"""
from __future__ import annotations

import pathlib
import sys
from types import SimpleNamespace
from unittest.mock import patch

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


class _FakeRegistry:
    def __init__(self):
        self.routes = {}

    def add_route(self, method, path, fn, **kwargs):
        self.routes[(method, path)] = (fn, kwargs)


class _FakeHandler:
    def __init__(self, user_id="u_pm_test", path="/"):
        self.current_user = {"user_id": user_id, "authenticated": True}
        self.path = path
        self.payload = None

    def send_json(self, obj, status=200):
        self.payload = obj


def test_four_previously_unwired_engines_now_have_live_src_callers():
    """Verify none of the 4 thesis engines remain at 0 production callers in src/."""
    checks = {
        "AdaptiveInterventionEngine": "src/agent/energy/intervention_review.py",
        "BehaviorAdherenceReviewEngine": "src/agent/energy/adherence_review.py",
        "ContextualFramingBandit": "src/agent/behavior_closure.py",
        "energy_baseline_estimator": "src/agent/energy/ipmvp_baseline.py",
    }
    for sym, origin in checks.items():
        callers = []
        for p in (ROOT / "src").rglob("*.py"):
            rel = p.relative_to(ROOT).as_posix()
            if rel == origin or rel.startswith("src/evaluation/"):
                continue
            if sym in p.read_text(encoding="utf-8", errors="ignore"):
                callers.append(rel)
        assert len(callers) >= 1, f"{sym} still has 0 production callers in src/"


def test_p0_1_scenario_chip_writes_exposure_ledger_and_scope_toggle_writes_belief_store(tmp_path, monkeypatch):
    from server.routers.utility_prefs import register_utility_prefs_routes

    reg = _FakeRegistry()
    register_utility_prefs_routes(reg)

    # 1) POST /api/utility-weights with scenario preset writes ExposureChoiceLedger
    h = _FakeHandler(user_id="u_p01")
    put_fn, _ = reg.routes[("POST", "/api/utility-weights")]
    recorded_choices = []

    class _FakeLedger:
        def log_exposure(self, **kwargs):
            return SimpleNamespace(decision_id="dec_test_001")

        def record_choice(self, **kwargs):
            recorded_choices.append(kwargs)

    with patch("user_profile.utility_prefs.UtilityPrefStore.commit", return_value=({"money": 0.6, "carbon": 0.15, "comfort": 0.15, "effort": 0.1}, "rev1")):
        with patch("agent.decision.exposure_ledger.ExposureChoiceLedger", _FakeLedger):
            put_fn(h, {
                "domain": "energy",
                "weights": {"money": 0.6, "carbon": 0.15, "comfort": 0.15, "effort": 0.1},
                "preset": "money",
                "selected_id": "money",
                "candidates": ["ac_26", "standby_off"],
            })
    assert h.payload["ok"] is True
    assert len(recorded_choices) == 1
    assert recorded_choices[0]["selected_ids"] == ["money"]

    # 2) POST /api/belief/scope-toggle writes ScopedBeliefStore
    toggle_fn, _ = reg.routes[("POST", "/api/belief/scope-toggle")]
    h2 = _FakeHandler(user_id="u_p01")
    recorded_beliefs = []

    class _FakeBeliefStore:
        def record_event(self, **kwargs):
            recorded_beliefs.append(kwargs)
            return SimpleNamespace(event_id="ev_scope_001")

    with patch("user_profile.belief_ledger.ScopedBeliefStore", _FakeBeliefStore):
        toggle_fn(h2, {
            "domain": "travel",
            "target": "no_cycling_today",
            "scope_type": "standing",
            "value": True,
        })
    assert h2.payload["ok"] is True
    assert h2.payload["scope_type"] == "standing"
    assert recorded_beliefs[0]["scope_type"] == "standing"


def test_p0_2_and_p0_3_commit_intention_barrier_rescue_and_growth_summary():
    from server.routers.utility_prefs import register_utility_prefs_routes

    reg = _FakeRegistry()
    register_utility_prefs_routes(reg)

    # 1) POST /api/behavior/commit-intention -> If-Then summary + ContextualFramingBandit reward
    commit_fn, _ = reg.routes[("POST", "/api/behavior/commit-intention")]
    h_commit = _FakeHandler(user_id="u_p02")
    with patch("agent.behavior_closure.ContextualFramingBandit.record_outcome", return_value=True) as mock_bandit:
        commit_fn(h_commit, {
            "action_id": "ac_26",
            "action_title": "空调调高1℃",
            "framing_arm": "money_loss",
        })
    assert h_commit.payload["ok"] is True
    assert "如果" in h_commit.payload["summary_sentence"]
    assert h_commit.payload["bandit_updated"] is True
    assert mock_bandit.called

    # 2) POST /api/behavior/barrier-rescue -> AdaptiveInterventionEngine + fallback If-Then
    rescue_fn, _ = reg.routes[("POST", "/api/behavior/barrier-rescue")]
    h_rescue = _FakeHandler(user_id="u_p02")
    with patch("agent.behavior_closure.load_user_behavior_events", return_value=[]):
        with patch("user_profile.belief_ledger.ScopedBeliefStore.record_event", return_value=SimpleNamespace(event_id="ev_b1")):
            rescue_fn(h_rescue, {
                "barrier": "comfort",
                "action_id": "ac_26",
                "action_title": "空调调高1℃",
            })
    assert h_rescue.payload["ok"] is True
    assert h_rescue.payload["ttm_intervention"] is not None
    assert h_rescue.payload["if_then_plan"]["fallback"]

    # 3) GET /api/behavior/growth-summary -> TTM + adherence + framing arm
    growth_fn, _ = reg.routes[("GET", "/api/behavior/growth-summary")]
    h_growth = _FakeHandler(user_id="u_p02")
    with patch("agent.behavior_closure.load_user_behavior_events", return_value=[{"value": True, "level": "full"}] * 3):
        growth_fn(h_growth)
    assert h_growth.payload["ok"] is True
    assert h_growth.payload["ttm_stage"] == "action"
    assert h_growth.payload["adherence_review"] is not None
    assert h_growth.payload["ttm_intervention"] is not None
    assert h_growth.payload["framing_arm"] is not None


def test_p1_1_bill_verify_pipeline_wires_ipmvp_and_stays_honest_on_short_sample():
    from server.routers.bill_ocr import register_bill_ocr_routes

    reg = _FakeRegistry()
    register_bill_ocr_routes(reg)
    verify_fn, _ = reg.routes[("POST", "/api/energy/bill-verify")]
    h = _FakeHandler(user_id="u_p11")

    with patch("server.routers.bill_ocr._require_authenticated_user", return_value="u_p11"):
        verify_fn(h, {
            "previous": {"energy_kwh": 310.0, "days": 31, "billed_amount_cny": 186.0},
            "current": {"energy_kwh": 260.0, "days": 30, "billed_amount_cny": 156.0},
        })
    assert h.payload["ok"] is True
    assert h.payload["comparison"]["daily_avg_kwh"][0] == pytest.approx(10.0, abs=1e-3)
    assert h.payload["ipmvp_verification"]["status"] == "unverified"
    assert h.payload["verified_savings_kwh"] is None
    assert "未核证" in h.payload["honest_status_badge"]


def test_p1_2_static_assets_and_index_include_behavior_and_pm_theory_ux():
    sys_src = (ROOT / "src/server/routers/system.py").read_text(encoding="utf-8")
    idx_src = (ROOT / "web/index.html").read_text(encoding="utf-8")
    assert '"/behavior.js"' in sys_src
    assert '"/pm-theory-ux.js"' in sys_src
    assert "/behavior.js" in idx_src
    assert "/pm-theory-ux.js" in idx_src
