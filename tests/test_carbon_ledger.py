"""Isolated tests for activity/estimate boundaries, user scope and atomic retries."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import sqlite3

import pytest

from carbon.accounting import quantify_behavior
from db.connection import close_all
from db_schema import ensure_behavior_schema
from user_profile.behavior_tracker import BehaviorTracker
from user_profile.persistence import BehaviorPersistence


@pytest.fixture
def ledger(tmp_path):
    instance = BehaviorPersistence(str(tmp_path / "ledger.db"))
    yield instance
    close_all()


def record(ledger, user="alice", event="activity-1", behavior="electricity_consumption", amount=10, details=None):
    result = quantify_behavior(behavior, amount, details)
    return ledger.record_carbon_quantification(user, event, "用电", amount, "kWh", result, "test")


def test_legacy_logs_are_preserved_and_not_credited(ledger):
    ledger.record_carbon("alice", "出行", 12.5, metadata={"action": "公交"})
    ledger.record_carbon("alice", "低碳", -3.0)
    with sqlite3.connect(ledger.db_path) as conn:
        original = conn.execute("SELECT * FROM carbon_footprint_log ORDER BY id").fetchall()
        ensure_behavior_schema(conn)
        ensure_behavior_schema(conn)
        assert conn.execute("SELECT * FROM carbon_footprint_log ORDER BY id").fetchall() == original
    report = ledger.get_carbon_report("alice")
    assert report["actual_emission_kg"] == {"CO2": None, "CO2e": None}
    assert report["avoided_emission_kg"] == {"CO2": None, "CO2e": None}
    assert [r["amount_kg_co2e"] for r in report["legacy_records"]] == [12.5, -3.0]
    assert all(r["record_kind"] == "legacy_unclassified" and r["gas"] == "unknown" for r in report["legacy_records"])
    assert ledger.calculate_weekly_total("alice") is None


def test_estimates_are_persisted_by_gas_with_provenance(ledger):
    co2 = record(ledger)
    co2e = record(ledger, event="lifecycle", details={"boundary": "electricity_lifecycle"})
    report = ledger.get_carbon_report("alice")
    assert report["actual_emission_kg"]["CO2"] == co2["result"]["actual_emission_kg"]
    assert report["actual_emission_kg"]["CO2e"] == co2e["result"]["actual_emission_kg"]
    assert "net_emission_kg" not in report
    assert ledger.calculate_weekly_total("alice") == co2e["result"]["actual_emission_kg"]
    entry = report["entries"][0]
    assert entry["factor_year"] == co2["result"]["factor"]["reporting_year"]
    assert entry["activity_amount"] == 10 and entry["activity_unit"] == "kWh"
    assert entry["metadata"]["quantification"]["factor"]["source_url"].startswith("https://")
    assert entry["status"] == "estimated" and entry["evidence_level"] == "self_reported"
    assert report["category_breakdown"]["用电"]["actual_emission"] == report["actual_emission_kg"]


def test_same_id_is_scoped_to_user_and_retries_are_idempotent(ledger):
    first = record(ledger)
    retry = record(ledger)
    second_user = record(ledger, user="bob", amount=30)
    assert first["created"] is True and retry["created"] is False
    assert first["log_ids"] == retry["log_ids"] and first["result"] == retry["result"]
    assert second_user["created"] is True
    assert len(ledger.get_user_events("alice")) == 1
    assert len(ledger.get_carbon_report("alice")["entries"]) == 1
    assert ledger.get_carbon_report("bob")["actual_emission_kg"]["CO2"] == second_user["result"]["actual_emission_kg"]
    with pytest.raises(ValueError, match="different activity"):
        record(ledger, amount=11)


def test_concurrent_retries_have_one_created_receipt(ledger):
    with ThreadPoolExecutor(max_workers=2) as pool:
        receipts = list(pool.map(lambda _: record(ledger), range(2)))
    assert sum(receipt["created"] for receipt in receipts) == 1
    assert len(ledger.get_carbon_report("alice")["entries"]) == 1


def test_unknown_is_null_and_visible_as_a_behavior(ledger):
    record(ledger, behavior="bus", amount=4)
    report = ledger.get_carbon_report("alice")
    assert report["unquantified_count"] == 1
    assert report["entries"][0]["amount_kg"] is None
    assert report["actual_emission_kg"]["CO2"] is None
    assert len(ledger.get_user_events("alice")) == 1
    assert report["entries"][0]["metadata"]["quantification"]["missing_fields"]


def test_zero_operational_emissions_do_not_imply_avoided_emissions(ledger):
    record(ledger, behavior="bike", amount=5)
    report = ledger.get_carbon_report("alice")
    assert report["actual_emission_kg"]["CO2"] == 0
    assert report["avoided_emission_kg"]["CO2"] is None


def test_negative_comparison_stays_negative_without_netting(ledger):
    details = {"baseline_kwh": 10, "actual_kwh": 20, "baseline_description": "same home same month", "period": "2026-09"}
    receipt = record(ledger, behavior="electricity", amount=20, details=details)
    report = ledger.get_carbon_report("alice")
    assert report["avoided_emission_kg"]["CO2"] == receipt["result"]["avoided_emission_kg"] < 0
    assert report["actual_emission_kg"]["CO2"] == receipt["result"]["actual_emission_kg"]


def test_plans_are_excluded_from_reported_activity_totals(ledger):
    receipt = record(ledger, details={"evidence_level": "planned"})
    report = ledger.get_carbon_report("alice")
    assert report["actual_emission_kg"]["CO2"] is None
    assert report["planned_emission_kg"]["actual_emission"]["CO2"] == receipt["result"]["actual_emission_kg"]


def test_failed_calculation_log_rolls_back_raw_event(ledger):
    with sqlite3.connect(ledger.db_path) as conn:
        conn.execute("CREATE TRIGGER reject_avoided BEFORE INSERT ON carbon_quantifications "
                     "WHEN NEW.record_kind='avoided_emission' BEGIN SELECT RAISE(ABORT,'test failure'); END")
    details = {"baseline_kwh": 20, "actual_kwh": 10, "baseline_description": "same home", "period": "month"}
    with pytest.raises(sqlite3.IntegrityError, match="test failure"):
        record(ledger, behavior="electricity", amount=10, details=details)
    assert ledger.get_user_events("alice") == []
    assert ledger.get_carbon_report("alice")["entries"] == []


def test_period_filters_do_not_use_global_calculator_records(ledger):
    tracker = BehaviorTracker(ledger.db_path)
    a = tracker.record_electricity("alice", 10, event_id="a")
    tracker.record_electricity("bob", 500, event_id="b")
    tracker.carbon.record_action("用电", "照明", 999, "kWh")
    assert tracker.get_carbon_report("alice")["actual_emission_kg"]["CO2"] == a["carbon_kg"]
    with sqlite3.connect(ledger.db_path) as conn:
        conn.execute("UPDATE carbon_quantifications SET recorded_at=? WHERE user_id='alice'",
                     ((datetime.now() - timedelta(days=20)).isoformat(),))
    assert tracker.get_carbon_report("alice", days=7)["actual_emission_kg"]["CO2"] is None
    assert tracker.get_carbon_report()["error"]


def test_consumption_or_missing_baseline_cannot_earn_saving_points(ledger):
    tracker = BehaviorTracker(ledger.db_path)
    consumed = tracker.record_electricity("alice", 100, event_id="used")
    claim = tracker.record_green_action("alice", "省电1度", 100, event_id="claim")
    vegetables = tracker.record_diet("alice", "蔬菜", 1, event_id="food")
    assert consumed["points_earned"] == claim["points_earned"] == vegetables["points_earned"] == 0
    assert claim["减排量_kg"] is None
    assert tracker.get_achievements("alice").get("total_points", 0) == 0


def test_saving_rewards_use_quantified_activity_and_retry_cannot_reaward(ledger):
    tracker = BehaviorTracker(ledger.db_path)
    tracker.create_goal("周减排5kg", user_id="alice")
    tracker.create_goal("周减排5kg", user_id="bob")
    details = {"saved_kwh": 2, "baseline_description": "matched period utility bills", "period": "month"}
    first = tracker.record_green_action("alice", "省电1度", 100, event_id="saved", details=details)
    retry = tracker.record_green_action("alice", "省电1度", 100, event_id="saved", details=details)
    assert first["points_earned"] == 4 and retry["points_earned"] == 0
    assert tracker.get_goals_status("alice")["goals"][0]["current"] > 0
    assert tracker.get_goals_status("bob")["goals"][0]["current"] == 0
    assert tracker.get_goals_status()["error"]


@pytest.mark.parametrize("amount", [True, -1, float("nan"), float("inf")])
def test_invalid_activity_never_writes(ledger, amount):
    tracker = BehaviorTracker(ledger.db_path)
    with pytest.raises(ValueError):
        tracker.record_electricity("alice", amount, event_id="bad")
    assert ledger.get_user_events("alice") == []


def test_inconsistent_gas_and_verified_claim_are_rejected(ledger):
    result = quantify_behavior("electricity_consumption", 1)
    result["gas"] = "CO2e"
    with pytest.raises(ValueError, match="unit and gas"):
        ledger.record_carbon_quantification("alice", "badgas", "用电", 1, "kWh", result)
    result = quantify_behavior("electricity_consumption", 1)
    result["evidence_level"] = "verified"
    with pytest.raises(ValueError, match="evidence"):
        ledger.record_carbon_quantification("alice", "fakeverified", "用电", 1, "kWh", result)
    assert ledger.get_user_events("alice") == []


def test_category_filter_applies_to_typed_and_legacy_logs(ledger):
    record(ledger)
    ledger.record_carbon("alice", "饮食", 2)
    result = quantify_behavior("bike", 5)
    ledger.record_carbon_quantification("alice", "bike", "出行", 5, "km", result)
    report = ledger.get_carbon_report("alice", category="出行")
    assert report["actual_emission_kg"]["CO2"] == 0
    assert len(report["entries"]) == 1 and report["legacy_count"] == 0
    assert ledger.get_carbon_report("alice", category="饮食")["legacy_count"] == 1


def test_raw_evidence_is_retained_and_masked(ledger):
    tracker = BehaviorTracker(ledger.db_path)
    details = {"receipt_note": "账单联系人手机 13800001234", "city": "上海"}
    tracker.record_electricity("alice", 10, event_id="receipt", details=details)
    entry = ledger.get_carbon_report("alice")["entries"][0]
    stored = entry["metadata"]["quantification"]["reported_activity"]["details"]
    assert stored["city"] == "上海"
    assert "138****1234" in stored["receipt_note"] and "13800001234" not in stored["receipt_note"]
    with pytest.raises(ValueError, match="different activity"):
        tracker.record_electricity("alice", 10, event_id="receipt", details={"city": "上海"})


def test_same_gas_different_boundaries_never_form_a_main_total(ledger):
    record(ledger)
    result = quantify_behavior("bike", 5)
    ledger.record_carbon_quantification("alice", "bike", "用电", 5, "km", result)
    report = ledger.get_carbon_report("alice")
    assert report["actual_emission_kg"]["CO2"] is None
    assert report["category_breakdown"]["用电"]["actual_emission"]["CO2"] is None
    assert len(report["mixed_boundaries"]["actual_emission"]["CO2"]) == 2
    assert len(report["category_mixed_boundaries"]["用电"]["actual_emission"]["CO2"]) == 2
    assert report["boundary_breakdown"][result["boundary"]]["actual_emission"]["CO2"] == 0
    assert report["status"] == "estimated"


def test_boundary_conflict_applies_to_avoided_and_planned_quantities(ledger):
    details = {"saved_kwh": 1, "baseline_description": "test same month", "period": "month"}
    result = quantify_behavior("electricity", 1, details)
    ledger.record_carbon_quantification("alice", "avoided-a", "用电", 1, "kWh", result)
    second = {**result, "boundary": "different_test_boundary"}
    ledger.record_carbon_quantification("alice", "avoided-b", "用电", 1, "kWh", second)
    report = ledger.get_carbon_report("alice")
    assert report["avoided_emission_kg"]["CO2"] is None
    assert len(report["mixed_boundaries"]["avoided_emission"]["CO2"]) == 2
    assert report["boundary_breakdown"][second["boundary"]]["avoided_emission"]["CO2"] == result["avoided_emission_kg"]
    for event, estimate in (("plan-a", result), ("plan-b", second)):
        ledger.record_carbon_quantification("bob", event, "用电", 1, "kWh", {**estimate, "evidence_level": "planned"})
    planned = ledger.get_carbon_report("bob")
    assert planned["avoided_emission_kg"]["CO2"] is None
    assert planned["planned_emission_kg"]["avoided_emission"]["CO2"] is None
    assert len(planned["planned_mixed_boundaries"]["avoided_emission"]["CO2"]) == 2
    assert len(planned["planned_boundary_breakdown"]) == 2
