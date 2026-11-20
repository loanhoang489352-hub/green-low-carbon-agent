"""Approximation is useful only when its inputs, bounds and ledger boundary survive."""
from copy import deepcopy

import pytest

from agent.energy.estimation import household_electricity_scenario, shower_scenario
from agent.energy.models import HouseholdProfile
from agent.energy.planner import EnergyPlanner
from agent.energy.variants import summarize_actions
from agent.travel.carbon import assess_route_carbon, transit_carbon_segments, provider_distance_km
from agent.tools.extended import CarbonBehaviorQuantificationTool
from carbon.accounting import quantify_behavior


def profile(**changes):
    values = dict(user_id="synthetic-carbon", family_size=3, city="北京",
                  appliances=["洗衣机", "电热水器"], monthly_electricity_bill=200,
                  monthly_water_bill=50, shower_minutes=10)
    values.update(changes)
    return HouseholdProfile(**values)


def test_bill_range_and_target_are_separate_deterministic_scenarios():
    p = profile()
    before = deepcopy(p.to_dict())
    result = household_electricity_scenario(p)
    assert result == household_electricity_scenario(p)
    assert result["electricity_kwh_range"]["low"] == pytest.approx(200 / .8469, abs=.001)
    assert result["emission_kg_range"]["high"] == pytest.approx(200 / .5469 * .5554, abs=.001)
    assert result["saving_target_kg_range"]["low"] == pytest.approx(200 / .8469 * .5554 * .05, abs=.001)
    assert result["factor"]["gas"] == "CO2"
    assert result["factor"]["reporting_year"] == 2023
    assert any("不是官方承诺" in text for text in result["assumptions"])
    assert p.to_dict() == before


@pytest.mark.parametrize("bill", [None, -1, True, float("nan"), float("inf")])
def test_invalid_or_unknown_bill_never_becomes_zero(bill):
    assert household_electricity_scenario(profile(monthly_electricity_bill=bill)) is None


def test_unknown_tariff_does_not_invent_a_price():
    assert household_electricity_scenario(profile(city="unmapped")) is None
    assert household_electricity_scenario(profile(city="华东")) is None
    zero = household_electricity_scenario(profile(monthly_electricity_bill=0))
    assert zero["emission_kg_range"] == {"low": 0, "high": 0}


def test_shower_unknown_flow_uses_disclosed_bounds_without_mutating_profile():
    p = profile(showers_per_person_week=7)
    before = deepcopy(p.to_dict())
    result = shower_scenario(p, electricity_price=.5469)
    assert result["water_m3"] == pytest.approx(3 * 9 * 7 * 52 / 1000)
    assert result["water_m3_range"] == {"low": 6.552, "high": 13.104}
    assert result["carbon_kg_range"]["low"] < result["carbon_kg"] < result["carbon_kg_range"]["high"]
    assert result["electricity_kwh"] == pytest.approx(result["water_m3"] * 1000 * 4.186 * 25 / 3600 / .95, abs=.001)
    assert any("不是用户实测" in text for text in result["assumptions"])
    assert p.to_dict() == before


def test_entered_flow_replaces_scenario_and_zero_frequency_is_real_zero():
    p = profile(shower_flow_lpm=4, showers_per_person_week=7, water_price_per_m3=5)
    result = shower_scenario(p)
    assert result["water_m3_range"] == {"low": 4.368, "high": 4.368}
    p.showers_per_person_week = 0
    zero = shower_scenario(p)
    assert zero["water_m3"] == 0 and zero["carbon_kg"] == 0


@pytest.mark.parametrize("appliances", [["热水器"], ["燃气热水器"], ["冰箱"]])
def test_unknown_or_gas_water_heater_does_not_become_electric(appliances):
    result = shower_scenario(profile(appliances=appliances))
    assert result["water_m3"] > 0
    assert "carbon_kg" not in result and "electricity_kwh" not in result
    assert result["saving_cny"] is None


def test_short_shower_does_not_create_negative_or_unsafe_saving():
    for minutes in (0, 1, 3):
        result = shower_scenario(profile(shower_minutes=minutes))
        assert result["water_m3"] == 0 and result["carbon_kg"] == 0


def test_unknown_water_price_can_quantify_water_without_fake_free_water():
    result = shower_scenario(profile(appliances=["热水器"], shower_flow_lpm=8,
                                     showers_per_person_week=5, water_price_per_m3=None))
    assert result["water_m3"] == 6.24
    assert result["saving_cny"] is None and "saving_cny_range" not in result


def test_plan_surfaces_scenario_metadata_and_does_not_sum_bill_target(monkeypatch):
    monkeypatch.setattr("agent.energy.jev_ranker.rank_actions", lambda actions, *a, **kw: (actions, False))
    p = profile()
    result = EnergyPlanner().generate_plan(p).to_dict()
    shower = next(a for a in result["actions"] if a["id"] == "water_bathing_shorter")
    assert shower["estimate_kind"] == "reference"
    assert shower["estimate_details"]["carbon_kg_range"]["low"] > 0
    assert "estimated_saving_co2_kg" in shower["quantified_fields"]
    expected = sum(a["estimated_saving_co2_kg"] for a in result["actions"])
    assert result["total_estimated_saving_co2_kg"] == pytest.approx(expected, abs=.01)
    assert result["household_energy_estimate"]["period"] == "month"
    assert summarize_actions([shower])["quantified_co2_count"] == 1
    assert p.shower_flow_lpm is None and p.showers_per_person_week is None


def test_travel_distance_produces_traceable_national_reference_co2_scenario():
    bus = assess_route_carbon("公交", 10, "北京")
    assert bus["carbon_kg"] == pytest.approx(.15)
    assert bus["carbon_status"] == "estimated_scenario"
    assert bus["carbon_factor_version"] == "2024-appendix-f"
    assert bus["carbon_reference_scope"]["historical_reference"] is False
    assert bus["carbon_reference_scope"]["geography_transfer"] is False
    assert "CO2e" in bus["carbon_factor_unit"]
    # 城际方式补齐了全国平均参考；自驾仍沿用历史高碳代理（无当前车辆实测）
    assert assess_route_carbon("高铁", 300, "上海")["carbon_kg"] == pytest.approx(7.8)
    assert assess_route_carbon("飞机", 800, "上海")["carbon_kg"] == pytest.approx(65.6)
    drive = assess_route_carbon("自驾", 10, "北京")
    assert drive["carbon_kg"] == pytest.approx(2.5)
    assert drive["carbon_factor_version"] == "2018-pdd-2020-11-30"
    assert drive["carbon_reference_scope"]["historical_reference"] is True


@pytest.mark.parametrize("distance", [None, -1, float("nan"), True, "10"])
def test_invalid_travel_distance_stays_unknown(distance):
    assert assess_route_carbon("公交", distance)["carbon_kg"] is None


def test_transit_alternative_lines_are_not_double_counted_and_walk_is_separate():
    parts = transit_carbon_segments([
        {"walking": {"distance": "1000"}, "bus": {"buslines": [
            {"name": "1路", "distance": "2000"}, {"name": "2路", "distance": "2000"}]}},
        {"bus": {"buslines": [{"name": "地铁1号线", "distance": "7000"}]}},
    ])
    assert sum(p["distance_km"] for p in parts) == 10
    result = assess_route_carbon("公交+地铁", 10, "北京", parts)
    assert result["carbon_kg"] == pytest.approx(2 * .015 + 7 * .04314, abs=.0001)
    assert "Σ" in result["carbon_formula"]


def test_incomplete_transit_has_composition_range_not_fake_zero():
    result = assess_route_carbon("公交+地铁", 10, "北京")
    assert result["carbon_kg_range"] == {"low": 0, "high": .4314}
    assert result["carbon_kg"] == .2157
    assert any("不是置信区间" in text for text in result["carbon_assumptions"])
    rail = transit_carbon_segments([{"railway": {"distance": "10000"}}])
    assert assess_route_carbon("公交+地铁", 10, "北京", rail)["carbon_kg"] is None


@pytest.mark.parametrize("distance", [None, "", True, False, "nan", "inf", -1, [], {}])
def test_absent_or_invalid_provider_distance_never_becomes_a_zero_route(distance):
    assert provider_distance_km(distance) is None


def test_provider_distance_retains_precision_for_calculation():
    assert provider_distance_km("10043") == 10.043
    assert provider_distance_km("0") == 0
    result = assess_route_carbon("自驾", 10.043, "北京")
    assert result["carbon_kg"] == pytest.approx(10.043 * .25, abs=.000051)
    assert result["carbon_activity_distance_km"] == 10.043


def test_missing_walking_step_distance_requires_composition_bounds():
    parts = transit_carbon_segments([
        {"walking": {"steps": [{"instruction": "步行至站点"}]},
         "bus": {"buslines": [{"name": "真实公交", "distance": "10000"}]}},
    ])
    assert parts[0]["distance_km"] is None
    result = assess_route_carbon("公交+地铁", 10, "北京", parts)
    assert result["carbon_kg_range"] == {"low": 0, "high": .4314}
    assert "Σ" not in result["carbon_formula"]


def test_malformed_transit_segment_cannot_hide_unsupported_activity():
    parts = transit_carbon_segments([None])
    assert assess_route_carbon("公交+地铁", 10, "北京", parts)["carbon_kg"] is None


def test_rail_service_inside_buslines_does_not_take_bus_factor():
    parts = transit_carbon_segments([
        {"bus": {"buslines": [{"type": "市郊铁路", "name": "S2线", "distance": "10000"}]}},
    ])
    assert parts[0]["mode"] == "rail_conventional"
    assert assess_route_carbon("公交+地铁", 10, "北京", parts)["carbon_kg"] is None


def test_readonly_tool_scenario_does_not_promote_activity_to_actual_or_avoided_carbon():
    result = CarbonBehaviorQuantificationTool().execute(behavior_type="bus", amount=10,
                                                        details={"city": "北京"})
    assert result.success and result.data["planning_estimate"]["carbon_kg"] == .15
    assert result.data["actual_emission_kg"] is None and result.data["avoided_emission_kg"] is None
    # Ledger and reward code use this shared accounting path, which is unchanged.
    assert "planning_estimate" not in quantify_behavior("bus", 10)
    assert quantify_behavior("bus", 10)["actual_emission_kg"] is None


def test_explicit_saved_kwh_without_baseline_period_still_has_a_conditional_estimate():
    result = CarbonBehaviorQuantificationTool().execute(
        behavior_type="electricity", amount=10, details={"saved_kwh": 10, "city": "北京"})
    assert result.success
    assert result.data["status"] == "unquantified"
    assert result.data["planning_estimate"]["carbon_kg"] == 5.554
    assert result.data["planning_estimate"]["period"] is None
    assert result.data["planning_estimate"]["planned_saved_kwh"] == 10
    assert result.data["actual_emission_kg"] is None and result.data["avoided_emission_kg"] is None
    assert "baseline_description" in result.data["missing_fields"]
    assert "planning_estimate" not in quantify_behavior("electricity", 10, {"saved_kwh": 10})


def test_unknown_saved_kwh_never_becomes_an_assumed_saving_from_the_activity_count():
    result = CarbonBehaviorQuantificationTool().execute(behavior_type="electricity", amount=10)
    assert result.success and "planning_estimate" not in result.data


def test_conditional_electricity_lifecycle_scenario_keeps_its_own_gas_and_boundary():
    result = CarbonBehaviorQuantificationTool().execute(
        behavior_type="electricity", amount=10,
        details={"saved_kwh": 10, "boundary": "electricity_lifecycle"})
    scenario = result.data["planning_estimate"]
    assert scenario["carbon_kg"] == 5.777
    assert scenario["carbon_unit"] == "kgCO2e"
    assert scenario["carbon_boundary"] == "electricity_lifecycle"
    assert scenario["factor"]["gas"] == "CO2e"


def test_invalid_city_in_travel_tool_is_a_validation_error():
    result = CarbonBehaviorQuantificationTool().execute(
        behavior_type="bus", amount=10, details={"city": 123})
    assert not result.success and "city must be a string" in result.error


@pytest.mark.parametrize("level", ["full", "partial"])
def test_new_shower_reference_cannot_become_carbon_credit_by_completion(tmp_path, monkeypatch, level):
    """Real completion route + weekly service preserve plan/measurement boundary."""
    import sqlite3
    from types import SimpleNamespace
    from db.connection import close_all
    from db_schema import SCHEMAS
    from agent.energy.tracker import ActionTracker
    from agent.energy.weekly import WeeklyEnergy
    from server.routers.energy import register_energy_routes
    from user_profile.persistence import BehaviorPersistence

    db_path = tmp_path / "actions.db"
    with sqlite3.connect(db_path) as conn:
        for _, name, tables in SCHEMAS:
            if name == "energy_actions":
                for _, sql in tables:
                    conn.execute(sql)
    monkeypatch.setattr("agent.energy.jev_ranker.rank_actions", lambda actions, *a, **kw: (actions, False))
    planner = EnergyPlanner(db_path=db_path)
    p = profile()
    before = deepcopy(p.to_dict())
    plan = planner.generate_plan(p)
    action = next(a for a in plan.actions if a.id == "water_bathing_shorter")
    assert action.estimated_saving_co2_kg > 0 and action.estimate_kind == "reference"
    planner.save_plan(plan)
    tracker = ActionTracker(db_path=db_path)
    ledger = BehaviorPersistence(str(tmp_path / "ledger.db"))
    monkeypatch.setattr("agent.energy.household_store.get_active_plan", lambda uid: plan)
    monkeypatch.setattr("agent.energy.tracker.get_action_tracker", lambda: tracker)
    monkeypatch.setattr("user_profile.persistence.get_behavior_persistence", lambda: ledger)
    monkeypatch.setattr("server.middleware.audit.record_audit", lambda **kw: None)
    registered = {}
    register_energy_routes(SimpleNamespace(add_route=lambda method, path, fn, **kw: registered.update({fn.__name__: fn})))
    handler = SimpleNamespace(current_user={"user_id": p.user_id}, command="POST",
                              path="/api/energy/actions/water_bathing_shorter/complete")
    handler.send_json = lambda value: setattr(handler, "result", value)
    try:
        registered["energy_action_complete"](handler, {
            "plan_id": plan.id, "completion_level": level,
            "estimated_saving_co2_kg": action.estimated_saving_co2_kg,
            "confirmed_saved_kwh": action.estimated_saving_kwh,
        })
        assert handler.result["ok"]
        assert handler.result["credited_saving_co2_kg"] == 0
        assert handler.result["credited_saving_kwh"] == 0
        assert tracker.get_stats(p.user_id)["completions_count"] == 1
        assert tracker.get_stats(p.user_id)["total_saving_co2_kg"] == 0

        week = WeeklyEnergy(tmp_path / "weekly.db")
        active = week.start(p.user_id, plan, [action.id])["week"]
        reported = week.feedback(p.user_id, active["week_id"], action.id, level)["week"]
        assert reported["active_days"] == 1 and reported["verified_savings"] is None
        assert reported["measurement_status"] == "self_reported"
        report = ledger.get_carbon_report(p.user_id)
        assert report["actual_emission_kg"] == {"CO2": None, "CO2e": None}
        assert report["avoided_emission_kg"] == {"CO2": None, "CO2e": None}
        with sqlite3.connect(ledger.db_path) as conn:
            assert conn.execute("SELECT COUNT(*) FROM carbon_quantifications").fetchone()[0] == 0
        assert p.to_dict() == before
        assert not hasattr(p, "confirmed_saved_kwh")
    finally:
        close_all()
