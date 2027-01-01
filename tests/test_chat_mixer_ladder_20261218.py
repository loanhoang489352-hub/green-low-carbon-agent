"""2026-12-18: in-chat preference mixer, saved weights (energy + travel),
check-in driven Beta-Bernoulli ladder, 6-barrier rescue APIs, and thesis theory showcase."""
import json
import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import pytest

from agent.behavior_closure import (
    compute_adaptive_difficulty,
    events_from_completions,
    load_user_behavior_events,
    select_behavior_scaffold,
)
from agent.decision.scorer import score_travel_routes
from agent.energy.models import HouseholdProfile
from agent.energy.planner import EnergyPlanner
from agent.energy.tracker import ActionTracker
from user_profile.utility_prefs import UtilityPrefError, UtilityPrefStore, normalize


def _tracker(tmp_path) -> ActionTracker:
    db = tmp_path / "energy_actions.db"
    conn = sqlite3.connect(str(db))
    conn.executescript(
        """
        CREATE TABLE energy_completions (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, plan_id TEXT, action_id TEXT NOT NULL,
            action_date TEXT NOT NULL, completion_level TEXT NOT NULL, created_at TEXT,
            UNIQUE(user_id, action_id, action_date));
        CREATE TABLE energy_daily_streak (
            user_id TEXT NOT NULL, action_date TEXT NOT NULL, has_activity INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(user_id, action_date));
        """
    )
    conn.commit()
    conn.close()
    return ActionTracker(db_path=db)


def _days(tracker, user, levels):
    today = date.today()
    for offset, level in enumerate(levels):
        day = (today - timedelta(days=len(levels) - offset)).isoformat()
        tracker.mark_completion(user, "plan-1", "act-1", level, action_date=day)


def _make_behavior_store(tmp_path):
    from user_profile.behavior_store import BehaviorStore

    policy_path = tmp_path / "behavior_support.json"
    policy_path.write_text(json.dumps({
        "version": "B1-20261115",
        "mode": "shadow",
        "target": "eligible_opportunity_completion",
        "source": "user_report",
        "alpha": 1.0,
        "beta": 1.0,
    }), encoding="utf-8")
    return BehaviorStore(path=tmp_path / "behavior_events.db", policy_path=policy_path)


# ---------- saved utility weights (energy + travel) ----------

def test_normalize_weights_and_validation():
    w = normalize("energy", {"cost": 50, "carbon": 25, "comfort": 25, "effort": 0})
    assert w == {"cost": 0.5, "carbon": 0.25, "comfort": 0.25, "effort": 0.0}
    assert abs(sum(normalize("travel", {"cost": 1, "carbon": 1, "time": 1, "comfort": 1}).values()) - 1.0) < 1e-9
    for bad in ({}, {"cost": 0, "carbon": 0, "comfort": 0, "effort": 0}, {"cost": "x"}, {"cost": True}, {"cost": float("nan")}):
        with pytest.raises(UtilityPrefError):
            normalize("energy", bad)
    with pytest.raises(UtilityPrefError):
        normalize("unknown", {"cost": 1})


def test_utility_prefs_are_owner_scoped_and_resettable(tmp_path):
    store = UtilityPrefStore(tmp_path / "prefs.db")
    store.set("alice", "energy", {"cost": 1, "carbon": 1, "comfort": 1, "effort": 1})
    store.set("alice", "energy", {"cost": 4, "carbon": 0, "comfort": 0, "effort": 0})
    assert store.get("alice", "energy")["cost"] == 1.0
    assert store.get("bob", "energy") is None
    assert store.get("alice", "travel") is None
    store.delete("alice", "energy")
    assert store.get("alice", "energy") is None
    with pytest.raises(UtilityPrefError):
        store.set("", "energy", {"cost": 1})


def test_all_new_routes_require_auth():
    from server.router import RouterRegistry
    from server.routers.utility_prefs import register_utility_prefs_routes

    reg = RouterRegistry()
    register_utility_prefs_routes(reg)
    by_path = {(r.method, r.path): r for r in reg._routes}
    expected = {
        ("GET", "/api/utility-weights"),
        ("POST", "/api/utility-weights"),
        ("POST", "/api/behavior/quick-checkin"),
        ("POST", "/api/behavior/barrier-rescue"),
    }
    assert expected <= set(by_path)
    assert all(by_path[k].auth_required is True for k in expected)


def test_saved_weights_drive_energy_and_travel_scoring():
    profile = HouseholdProfile(
        user_id="alice", family_size=3, home_size_sqm=90.0, city="beijing", monthly_electricity_bill=200.0,
        monthly_water_bill=60.0, monthly_gas_bill=80.0, appliances=["空调", "热水器", "冰箱", "洗衣机"],
        peak_offpeak_usage="mixed", ac_temp_setting=24, delegation_level=1,
    )
    base = EnergyPlanner().generate_plan(profile)
    planner = EnergyPlanner()
    planner.saved_preference_weights = {"cost": 0.0, "carbon": 1.0, "comfort": 0.0, "effort": 0.0}
    saved = planner.generate_plan(profile)
    assert saved.scoring_summary["weights"]["carbon"] == 1.0
    assert base.scoring_summary["weights"]["carbon"] != 1.0

    # Travel scoring flips top pick when saved weights shift from carbon-dominant to time-dominant
    routes = [
        {"type": "骑行", "duration_min": 42, "cost_yuan": 1.5, "carbon_kg": 0.0, "distance_km": 2.6},
        {"type": "地铁", "duration_min": 18, "cost_yuan": 4.0, "carbon_kg": 0.25, "distance_km": 6.0},
        {"type": "驾车", "duration_min": 12, "cost_yuan": 28.0, "carbon_kg": 1.45, "distance_km": 6.5},
    ]
    r_carbon, _, m_c = score_travel_routes(routes, weights={"cost": 0.1, "carbon": 0.75, "time": 0.1, "comfort": 0.05})
    r_time, _, m_t = score_travel_routes(routes, weights={"cost": 0.05, "carbon": 0.05, "time": 0.85, "comfort": 0.05})
    assert r_carbon[0]["type"] == "骑行"
    assert r_time[0]["type"] in ("驾车", "地铁") and r_time[0]["type"] != r_carbon[0]["type"]
    assert m_c["weights"]["carbon"] == 0.75
    assert m_t["weights"]["duration"] == 0.85


# ---------- check-in driven difficulty ladder (energy + travel) ----------

def test_events_from_completions_semantics():
    recs = [
        {"action_date": "2026-12-01", "completion_level": "full"},
        {"action_date": "2026-12-02", "completion_level": "partial"},
        {"action_date": "2026-12-03", "completion_level": "none"},
        {"action_date": "2026-12-04", "completion_level": "no_opportunity"},
        {"action_date": "2026-12-05", "completion_level": "bogus"},
        {"action_date": "2026-12-06", "completion_level": "none"},
        {"action_date": "2026-12-06", "completion_level": "full"},
    ]
    events = events_from_completions(recs, behavior_key="home_reduce_electricity")
    by_day = {e["opportunity_id"]: e["value"] for e in events}
    assert by_day == {"day-2026-12-01": True, "day-2026-12-02": True, "day-2026-12-03": False, "day-2026-12-06": True}
    assert all(e["source"] == "user_report" and e["confirmed"] and e["kind"] == "outcome" for e in events)


def test_ladder_moves_with_real_checkins_energy_and_travel(tmp_path, monkeypatch):
    import agent.energy.tracker as tracker_mod
    import user_profile.behavior_store as bstore_mod

    tracker = _tracker(tmp_path)
    bstore = _make_behavior_store(tmp_path)
    monkeypatch.setattr(tracker_mod, "get_action_tracker", lambda: tracker)
    monkeypatch.setattr(bstore_mod, "BehaviorStore", lambda *a, **kw: bstore)

    key = "home_reduce_electricity"
    assert select_behavior_scaffold(stage="行动", user_id="nobody")["adaptive_difficulty"]["band"] == "steady"

    _days(tracker, "good", ["full", "full", "partial", "full", "full"])
    up = select_behavior_scaffold(stage="行动", user_id="good", behavior_key=key)["adaptive_difficulty"]
    assert up["band"] == "stretch" and up["max_difficulty"] == 3 and "完成 5 天" in up["reason"]

    _days(tracker, "lapsed", ["none", "none", "none", "full", "none"])
    down = select_behavior_scaffold(stage="行动", user_id="lapsed", behavior_key=key)["adaptive_difficulty"]
    assert down["band"] == "step_down" and down["max_difficulty"] == 1

    # Travel check-ins read-only from BehaviorStore move commute_transit ladder cleanly
    for i in range(1, 6):
        bstore.append("commuter", {
            "event_id": f"ev-trv-{i}",
            "behavior_key": "commute_transit",
            "scope": "weekly_window",
            "kind": "outcome",
            "value": True,
            "opportunity_id": f"day-2026-12-1{i}",
            "consent": True,
            "source": "user_report",
        })
    trv_up = select_behavior_scaffold(stage="准备", user_id="commuter", behavior_key="commute_transit")["adaptive_difficulty"]
    assert trv_up["band"] == "stretch" and trv_up["eligible_successes"] == 5


def test_quick_checkin_and_barrier_rescue_endpoints(tmp_path, monkeypatch):
    import agent.energy.tracker as tracker_mod
    import user_profile.behavior_store as bstore_mod
    from server.router import RouterRegistry
    from server.routers.utility_prefs import register_utility_prefs_routes

    tracker = _tracker(tmp_path)
    bstore = _make_behavior_store(tmp_path)
    monkeypatch.setattr(tracker_mod, "get_action_tracker", lambda: tracker)
    monkeypatch.setattr(bstore_mod, "BehaviorStore", lambda *a, **kw: bstore)

    reg = RouterRegistry()
    register_utility_prefs_routes(reg)
    handlers = {(r.method, r.path): r.handler for r in reg._routes}

    class FakeHandler:
        def __init__(self, uid):
            self.current_user = {"user_id": uid}
            self.path = "/api/behavior/quick-checkin"
            self.out = None

        def send_json(self, payload):
            self.out = payload

    # 5 days of full energy check-ins push ladder to stretch
    for idx in range(5):
        h = FakeHandler("u-live")
        handlers[("POST", "/api/behavior/quick-checkin")](h, {
            "consent": True,
            "level": "full",
            "behavior_key": "home_reduce_electricity",
            "action_id": "ac_temp_26",
            "action_date": f"2026-12-1{idx + 1}",
        })
        assert h.out["ok"] is True and h.out["recorded"] is True
    assert h.out["adaptive_difficulty"]["band"] == "stretch"

    # no_opportunity never adds a failure
    h_no = FakeHandler("u-live")
    handlers[("POST", "/api/behavior/quick-checkin")](h_no, {
        "consent": True,
        "level": "no_opportunity",
        "behavior_key": "home_reduce_electricity",
    })
    assert h_no.out["no_opportunity"] is True and h_no.out["adaptive_difficulty"]["eligible_failures"] == 0

    # Barrier rescue covers all 6 canonical thesis barriers
    for barrier in ("comfort", "family", "forgot", "temporary_barrier", "unsupported", "already"):
        hb = FakeHandler("u-live")
        handlers[("POST", "/api/behavior/barrier-rescue")](hb, {
            "barrier": barrier,
            "action_id": "ac_temp_26",
            "action_title": "夏季空调调高1°C",
            "behavior_key": "home_reduce_electricity",
        })
        assert hb.out["ok"] is True
        assert hb.out["adaptation"]["coaching_notes"]
        assert hb.out["if_then_plan"]["fallback"]


def test_ladder_kill_switch(tmp_path, monkeypatch):
    import agent.energy.tracker as tracker_mod

    tracker = _tracker(tmp_path)
    monkeypatch.setattr(tracker_mod, "get_action_tracker", lambda: tracker)
    _days(tracker, "good", ["full"] * 5)
    monkeypatch.setenv("GREEN_AGENT_ADAPTIVE_LADDER", "0")
    assert load_user_behavior_events("good", "home_reduce_electricity") == []
    assert select_behavior_scaffold(stage="行动", user_id="good")["adaptive_difficulty"]["band"] == "steady"


def test_explicit_events_still_win_over_user_lookup():
    events = events_from_completions(
        [{"action_date": f"2026-12-0{i}", "completion_level": "none"} for i in range(1, 6)],
        behavior_key="home_reduce_electricity",
    )
    plan = compute_adaptive_difficulty(events, behavior_key="home_reduce_electricity")
    assert plan["band"] == "step_down"


# ---------- presentation payload & HTML reports ----------

def test_energy_presentation_exposes_weights_soft_penalty_and_utility_rows():
    from agent.energy.presentation import energy_presentation
    from agent.travel.presentation import presentation_snapshot

    profile = HouseholdProfile(
        user_id="alice", family_size=3, home_size_sqm=90.0, city="beijing", monthly_electricity_bill=200.0,
        monthly_water_bill=60.0, monthly_gas_bill=80.0, appliances=["空调", "热水器", "冰箱", "洗衣机"],
        peak_offpeak_usage="mixed", ac_temp_setting=24, delegation_level=1, priority="comfort",
    )
    plan = EnergyPlanner().generate_plan(profile)
    result = energy_presentation(plan, profile)
    rows = result["energy"]["utility_rows"]
    assert rows and all({"id", "title", "cny", "co2", "comfort_norm", "effort_norm", "soft_penalized"} <= set(r) for r in rows)
    assert "weights" in result["energy"]
    assert isinstance(result["energy"]["comfort_preserved_count"], int)
    snap = presentation_snapshot({"tool_result": result, "intent": "energy_planning"})
    kept = snap["tool_result"]["energy"]["utility_rows"]
    assert [r["id"] for r in kept] == [r["id"] for r in rows]
    assert "weights" in snap["tool_result"]["energy"]
    json.dumps(snap, ensure_ascii=False)


def test_html_reports_render_beta_bernoulli_difficulty_strip():
    from agent.html_reporter import HTMLReporter
    from agent.travel_reporter import TravelHTMLReporter

    scaffold = {
        "stage": "行动",
        "adaptive_difficulty": {
            "band": "stretch",
            "max_difficulty": 3,
            "posterior_mean": 0.7778,
            "reason": "近期有行动机会的 5 天中完成 5 天，估计完成率 78%。",
            "recovery_message": "可以按需尝试一项进阶高收益行动。",
        },
        "if_then_plan": {"cue": "出门前10分钟", "action": "乘地铁通勤", "fallback": "改乘公交"},
    }
    html_t, audit_t = TravelHTMLReporter().render_travel_plan(
        tool_result={"origin": "国贸", "destination": "中关村", "routes": [{"type": "地铁", "duration_min": 35, "cost_yuan": 5, "carbon_kg": 0.4}]},
        behavior_scaffold=scaffold,
    )
    assert audit_t["passed"] is True and "Lv.3 进阶挑战" in html_t and "77.8%" in html_t

    profile = HouseholdProfile(
        user_id="alice", family_size=3, home_size_sqm=90.0, city="上海", monthly_electricity_bill=260.0,
        appliances=["空调", "冰箱", "洗衣机"], priority="comfort",
    )
    plan = EnergyPlanner().generate_plan(profile)
    html_e = HTMLReporter().render_energy_plan(
        user_id="alice",
        profile=profile.to_dict(),
        profile_sources={},
        plan=plan.to_dict(),
        today_card=EnergyPlanner().generate_today_card(plan).to_dict(),
        behavior_scaffold=scaffold,
    )
    assert "Lv.3 进阶挑战" in html_e and "77.8%" in html_e


def test_index_html_loads_mixer_and_theory_showcase_cleanly():
    from server.router import RouterRegistry
    from server.routers.system import register_system_routes

    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert "travel-report.js" not in html
    assert "/utility-mixer.js?v=20261220.2" in html
    assert "/theory-showcase.js?v=20261220.1" in html
    assert "/codex-stream.js?v=20261218.4" in html
    assert (ROOT / "web" / "utility-mixer.js").is_file()
    assert (ROOT / "web" / "theory-showcase.js").is_file()

    reg = RouterRegistry()
    register_system_routes(reg)
    static_paths = {r.path for r in reg._routes if r.method == "GET"}
    assert "/utility-mixer.js" in static_paths
    assert "/theory-showcase.js" in static_paths
