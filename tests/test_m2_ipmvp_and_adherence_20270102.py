"""Tests for Track 3 (M2): B04 IPMVP Weather-Normalized Baseline (CE-9.3) & E01 3-State Adherence Review (CE-9.4)."""
from __future__ import annotations

import math
import pytest

from agent.energy.baseline_contracts import ADHERENCE_FORMULA_NOTE, PlannedOpportunity
from agent.energy.ipmvp_baseline import (
    MODEL_STATUS_FITTED,
    MODEL_STATUS_INSUFFICIENT_SAMPLES,
    MODEL_STATUS_MISSING_WEATHER,
    MODEL_STATUS_POOR_FIT,
    MODEL_STATUS_STRUCTURAL_BREAK,
    PROJECT_GATE_MAX_CV_RMSE,
    PROJECT_GATE_MIN_R2,
    energy_baseline_estimator,
)
from agent.energy.adherence_review import (
    BehaviorAdherenceReviewEngine,
    normalize_outcome,
    review_adherence,
)


# ========== Synthetic Helpers for B04 ==========

def _make_seasonal_baseline(
    count: int = 15,
    *,
    beta0: float = 10.0,
    betah: float = 0.5,
    betac: float = 0.8,
    noise_pattern: tuple[float, ...] = (0.0,),
    start_year: int = 2025,
) -> list[dict]:
    """Generate deterministic monthly periods following E_t = b0*d + bh*HDD + bc*CDD + eps."""
    # Monthly (days, hdd, cdd) across a full seasonal cycle
    month_profiles = [
        (31, 420.0, 0.0),    # Jan
        (28, 340.0, 0.0),    # Feb
        (31, 180.0, 5.0),    # Mar
        (30, 50.0, 20.0),    # Apr
        (31, 5.0, 90.0),     # May
        (30, 0.0, 210.0),    # Jun
        (31, 0.0, 320.0),    # Jul
        (31, 0.0, 300.0),    # Aug
        (30, 10.0, 140.0),   # Sep
        (31, 70.0, 20.0),    # Oct
        (30, 220.0, 0.0),    # Nov
        (31, 390.0, 0.0),    # Dec
    ]
    periods = []
    for idx in range(count):
        year = start_year + (idx // 12)
        month = (idx % 12) + 1
        days, hdd, cdd = month_profiles[month - 1]
        next_year = year + (1 if month == 12 else 0)
        next_month = 1 if month == 12 else month + 1
        eps = noise_pattern[idx % len(noise_pattern)]
        energy = beta0 * days + betah * hdd + betac * cdd + eps
        periods.append({
            "start": f"{year:04d}-{month:02d}-01",
            "end": f"{next_year:04d}-{next_month:02d}-01",
            "days": days,
            "hdd": hdd,
            "cdd": cdd,
            "energy_kwh": energy,
            "read_type": "actual",
        })
    return periods


# ========== B04: IPMVP Weather-Normalized Baseline & CE-9.3 ==========

def test_b04_ce93_positive_control_1000_vs_900_and_sly_comparison():
    """CE-9.3 positive control: (R^2=0.85, CV-RMSE=10%), baseline=1000 kWh, actual=900 kWh -> verified_savings_kwh=100.0."""
    # Exact linear baseline: E = 10*d + 0.5*HDD + 0.8*CDD (tiny noise so prediction interval is tight)
    baseline = _make_seasonal_baseline(count=15, noise_pattern=(0.4, -0.4, 0.2, -0.2))
    # Construct 2 reporting periods whose exact model baseline is 1000.0 kWh:
    # Period 1: d=30, hdd=200, cdd=125 -> 10*30 + 0.5*200 + 0.8*125 = 300 + 100 + 100 = 500 kWh
    # Period 2: d=30, hdd=200, cdd=125 -> 500 kWh; total baseline = 1000.0 kWh; actual = 900.0 kWh
    reporting = [
        {"start": "2026-04-01", "end": "2026-05-01", "days": 30, "hdd": 200.0, "cdd": 125.0, "energy_kwh": 450.0},
        {"start": "2026-05-01", "end": "2026-06-01", "days": 30, "hdd": 200.0, "cdd": 125.0, "energy_kwh": 450.0},
    ]

    # Natural OLS fit check
    natural = energy_baseline_estimator(baseline, reporting, holdout_count=3)
    assert natural["model_status"] == MODEL_STATUS_FITTED
    assert natural["degraded"] is False
    assert natural["fit_calls"] == 1
    assert natural["r2"] >= PROJECT_GATE_MIN_R2
    assert natural["cv_rmse"] <= PROJECT_GATE_MAX_CV_RMSE
    assert natural["baseline_kwh"] == pytest.approx(1000.0, abs=1.5)
    assert natural["actual_kwh"] == 900.0
    assert natural["net_saving_kwh"] == pytest.approx(100.0, abs=1.5)
    assert natural["direction_certain"] is True
    assert natural["certain_saving_kwh"] is not None and natural["certain_saving_kwh"] > 0
    assert natural["verified_savings_kwh"] == pytest.approx(100.0, abs=1.5)
    assert natural["sly_daily_avg"]["method"] == "sly_daily_avg"
    assert natural["ipmvp_certified"] is False
    assert natural["checkin_to_kwh_conversion"] is False
    assert "项目验收门禁" in natural["fit_gate_note"]

    # Exact CE-9.3 boundary fixture: (R^2=0.85, CV-RMSE=0.10), exact zero-noise baseline=1000, actual=900
    exact_baseline = _make_seasonal_baseline(count=15, noise_pattern=(0.0,))
    ce93_pos = energy_baseline_estimator(
        exact_baseline,
        reporting,
        holdout_count=3,
        fit_metrics_override={"r2": 0.85, "cv_rmse": 0.10},
    )
    assert ce93_pos["model_status"] == MODEL_STATUS_FITTED
    assert ce93_pos["r2"] == 0.85
    assert ce93_pos["cv_rmse"] == 0.10
    assert ce93_pos["baseline_kwh"] == pytest.approx(1000.0, abs=1e-3)
    assert ce93_pos["actual_kwh"] == 900.0
    assert ce93_pos["verified_savings_kwh"] == pytest.approx(100.0, abs=1e-3)


def test_b04_ce93_insufficient_samples_11_months_zero_fit_calls():
    """CE-9.3: 11 baseline months (<12) -> fit_calls == 0, verified_savings_kwh is None, degraded."""
    baseline_11 = _make_seasonal_baseline(count=11)
    reporting = [
        {"start": "2026-01-01", "end": "2026-02-01", "days": 31, "hdd": 400.0, "cdd": 0.0, "energy_kwh": 480.0},
    ]
    res = energy_baseline_estimator(baseline_11, reporting)
    assert res["model_status"] == MODEL_STATUS_INSUFFICIENT_SAMPLES
    assert res["status_code"] == "DEGRADED"
    assert res["degraded"] is True
    assert res["fit_calls"] == 0
    assert res["verified_savings_kwh"] is None
    assert res["certain_saving_kwh"] is None
    assert res["direction_certain"] is False
    assert res["sample_count"] == 11


def test_b04_ce93_missing_one_month_hdd_cdd_forbids_interpolation():
    """CE-9.3: missing 1 month of HDD/CDD -> forbid interpolation, fit_calls == 0, degraded_missing_weather."""
    baseline = _make_seasonal_baseline(count=12)
    baseline[5]["hdd"] = None  # Missing weather in 1 month
    reporting = [
        {"start": "2026-01-01", "end": "2026-02-01", "days": 31, "hdd": 400.0, "cdd": 0.0, "energy_kwh": 480.0},
    ]
    res = energy_baseline_estimator(baseline, reporting)
    assert res["model_status"] == MODEL_STATUS_MISSING_WEATHER
    assert res["status_code"] == "DEGRADED"
    assert res["degraded"] is True
    assert res["fit_calls"] == 0
    assert res["verified_savings_kwh"] is None
    assert res["certain_saving_kwh"] is None
    assert res["fallback_method"] == "sly_daily_avg"
    assert res["baseline_kwh"] is not None  # Descriptive daily average fallback provided
    assert "气象" in res["note"]


def test_b04_ce93_poor_fit_r2_074_or_cv_rmse_016_degrades():
    """CE-9.3: (R^2=0.74, CV-RMSE=10%) OR (R^2=0.85, CV-RMSE=16%) -> DEGRADED, expose metrics + reason, verified_savings_kwh=None."""
    baseline = _make_seasonal_baseline(count=15)
    reporting = [
        {"start": "2026-04-01", "end": "2026-05-01", "days": 30, "hdd": 200.0, "cdd": 125.0, "energy_kwh": 450.0},
    ]

    low_r2 = energy_baseline_estimator(
        baseline,
        reporting,
        fit_metrics_override={"r2": 0.74, "cv_rmse": 0.10},
    )
    assert low_r2["model_status"] == MODEL_STATUS_POOR_FIT
    assert low_r2["status_code"] == "DEGRADED"
    assert low_r2["degraded"] is True
    assert low_r2["fit_calls"] == 1
    assert low_r2["r2"] == 0.74
    assert low_r2["cv_rmse"] == 0.10
    assert low_r2["verified_savings_kwh"] is None
    assert low_r2["certain_saving_kwh"] is None
    assert any("r2_below_threshold" in r for r in low_r2["degradation_reasons"])

    high_cv = energy_baseline_estimator(
        baseline,
        reporting,
        fit_metrics_override={"r2": 0.85, "cv_rmse": 0.16},
    )
    assert high_cv["model_status"] == MODEL_STATUS_POOR_FIT
    assert high_cv["status_code"] == "DEGRADED"
    assert high_cv["degraded"] is True
    assert high_cv["r2"] == 0.85
    assert high_cv["cv_rmse"] == 0.16
    assert high_cv["verified_savings_kwh"] is None
    assert high_cv["certain_saving_kwh"] is None
    assert any("cv_rmse_above_threshold" in r for r in high_cv["degradation_reasons"])

    # Natural noisy series failing holdout gate without override
    noisy = _make_seasonal_baseline(count=15, noise_pattern=(180.0, -160.0, 210.0, -190.0, 140.0))
    noisy_res = energy_baseline_estimator(noisy, reporting)
    assert noisy_res["model_status"] == MODEL_STATUS_POOR_FIT
    assert noisy_res["degraded"] is True
    assert noisy_res["verified_savings_kwh"] is None


@pytest.mark.parametrize("event_type", ["meter_swap", "occupancy_change", "pv_install", "long_vacancy"])
def test_b04_structural_break_cuts_comparison(event_type: str):
    baseline = _make_seasonal_baseline(count=15)
    reporting = [
        {"start": "2026-04-01", "end": "2026-05-01", "days": 30, "hdd": 50.0, "cdd": 20.0, "energy_kwh": 260.0},
    ]
    res = energy_baseline_estimator(
        baseline,
        reporting,
        structural_events=[{"type": event_type, "date": "2026-03-15"}],
    )
    assert res["model_status"] == MODEL_STATUS_STRUCTURAL_BREAK
    assert res["degraded"] is True
    assert res["fit_calls"] == 0
    assert res["baseline_kwh"] is None
    assert res["certain_saving_kwh"] is None
    assert res["verified_savings_kwh"] is None
    assert f"structural_break:{event_type}" in res["degradation_reasons"]


def test_b04_zero_crossing_interval_and_negative_savings_preserved():
    """Interval crossing zero -> direction_certain=False & never claim certain savings; negative savings preserved."""
    # Moderate noise so R^2 >= 0.75 and CV-RMSE <= 0.15, but prediction interval width ~ +-30 kWh
    baseline = _make_seasonal_baseline(count=15, noise_pattern=(12.0, -11.0, 9.0, -10.0, 8.0, -8.0))
    # Baseline for d=30, hdd=50, cdd=20 is 300 + 25 + 16 = 341 kWh.
    # Actual = 335 kWh -> net_saving ~ +6 kWh, well inside [-30, +42] crossing zero!
    rep_uncertain = [
        {"start": "2026-04-01", "end": "2026-05-01", "days": 30, "hdd": 50.0, "cdd": 20.0, "energy_kwh": 335.0},
    ]
    res_uncertain = energy_baseline_estimator(baseline, rep_uncertain, holdout_count=3)
    assert res_uncertain["model_status"] == MODEL_STATUS_FITTED
    lo, hi = res_uncertain["saving_interval"]
    assert lo < 0.0 < hi
    assert res_uncertain["direction_certain"] is False
    assert res_uncertain["certain_saving_kwh"] is None
    assert res_uncertain["verified_savings_kwh"] is None

    # Actual = 450 kWh > baseline 341 kWh -> negative net saving preserved honestly!
    rep_negative = [
        {"start": "2026-04-01", "end": "2026-05-01", "days": 30, "hdd": 50.0, "cdd": 20.0, "energy_kwh": 450.0},
    ]
    res_neg = energy_baseline_estimator(baseline, rep_negative, holdout_count=3)
    assert res_neg["model_status"] == MODEL_STATUS_FITTED
    assert res_neg["net_saving_kwh"] < -80.0
    assert res_neg["certain_saving_kwh"] is None
    assert res_neg["verified_savings_kwh"] is None
    assert res_neg["direction"] == "increase"


def test_b04_strict_chronological_holdout_zero_data_leakage_with_daily_temps():
    """Mutating holdout energy MUST NOT affect fitted coefficients or selected base temperatures."""
    # Generate 15 months with daily_temps where true balance points are (18.0, 24.0)
    monthly_mean_temps = [2.0, 5.0, 11.0, 17.0, 22.0, 27.0, 31.0, 30.0, 25.0, 18.0, 10.0, 4.0]
    base_periods = []
    for idx in range(15):
        year = 2025 + (idx // 12)
        month = (idx % 12) + 1
        days = 30
        next_year = year + (1 if month == 12 else 0)
        next_month = 1 if month == 12 else month + 1
        t_mean = monthly_mean_temps[month - 1]
        daily_temps = [t_mean] * days
        hdd = sum(max(18.0 - t, 0.0) for t in daily_temps)
        cdd = sum(max(t - 24.0, 0.0) for t in daily_temps)
        energy = 9.0 * days + 0.6 * hdd + 0.9 * cdd
        base_periods.append({
            "start": f"{year:04d}-{month:02d}-01",
            "end": f"{next_year:04d}-{next_month:02d}-01",
            "days": days,
            "daily_temps": daily_temps,
            "energy_kwh": energy,
        })

    reporting = [{
        "start": "2026-04-01",
        "end": "2026-05-01",
        "days": 30,
        "daily_temps": [17.0] * 30,
        "energy_kwh": 250.0,
    }]

    res_a = energy_baseline_estimator(base_periods, reporting, holdout_count=3)
    assert res_a["model_status"] == MODEL_STATUS_FITTED
    assert res_a["selected_base_temps"] == {"t_heat": 18.0, "t_cool": 24.0}
    assert res_a["train_count"] == 12
    assert res_a["holdout_count"] == 3

    # Corrupt ONLY the holdout slice (last 3 baseline periods); train slice unchanged
    corrupted = [dict(p) for p in base_periods]
    corrupted[-1]["energy_kwh"] += 500.0
    corrupted[-2]["energy_kwh"] -= 250.0
    res_b = energy_baseline_estimator(corrupted, reporting, holdout_count=3)

    # Coefficients & selected base temps must be IDENTICAL (proving zero leakage from holdout!)
    assert res_b["coefficients"] == res_a["coefficients"]
    assert res_b["selected_base_temps"] == res_a["selected_base_temps"]
    # Holdout MAE must reflect the corruption (and trigger poor fit degradation)
    assert res_b["mae"] > res_a["mae"]
    assert res_b["model_status"] == MODEL_STATUS_POOR_FIT


# ========== E01: 3-State & 6-State Behavior Adherence Review Engine & CE-9.4 ==========

def _make_opp_dicts(outcomes: list[str], *, action_id: str = "ac_temp_up_1c", household: str = "hh-001") -> list[dict]:
    items = []
    for idx, outcome in enumerate(outcomes):
        day = idx + 1
        items.append({
            "household_alias": household,
            "action_id": action_id,
            "plan_version": "p1",
            "scheduled_at": f"2027-01-{day:02d}T20:00:00+08:00",
            "opportunity_id": f"{action_id}-opp-{day}",
            "decision_id": f"dec-{day}",
            "outcome": outcome,
            "event_time": None if outcome in {"no_reply", "no_response"} else f"2027-01-{day:02d}T21:00:00+08:00",
            "revision": 1,
        })
    return items


def test_e01_7_sample_aliases_and_dual_encoded_3_state_badges():
    """7-sample fixture with alias normalization: adherence=2/7, legacy=3/4, dual-encoded badges."""
    assert normalize_outcome("completed") == "full_execution"
    assert normalize_outcome("partial") == "partial_execution"
    assert normalize_outcome("no_response") == "no_reply"

    raw_outcomes = [
        "completed",           # -> full_execution
        "full_execution",      # -> full_execution
        "partial",             # -> partial_execution
        "explicit_not_done",   # -> explicit_not_done
        "no_opportunity",      # -> no_opportunity
        "no_response",         # -> no_reply
        "no_reply",            # -> no_reply
    ]
    res = review_adherence(_make_opp_dicts(raw_outcomes), action_id="ac_temp_up_1c")
    assert res["eligible_planned_opportunities"] == 7
    assert res["adherence_rate"] == pytest.approx(2 / 7)
    assert res["full_planned_rate"] == pytest.approx(2 / 7)
    assert res["legacy_encouragement_rate"] == pytest.approx(3 / 4)
    assert res["formula_note"] == ADHERENCE_FORMULA_NOTE == "坚持率 = 完整执行 / 应执行项；未回复单列，不计入成功或失败"
    assert res["capability_penalty"] == 0.0
    assert res["cross_action_backfill"] is False

    badges = res["three_state_badges"]
    assert badges == [
        {"state": "completed", "canonical_outcome": "full_execution", "label": "完整执行", "symbol": "✓", "display": "✓ 完整执行", "count": 2},
        {"state": "partial", "canonical_outcome": "partial_execution", "label": "部分执行", "symbol": "◐", "display": "◐ 部分执行", "count": 1},
        {"state": "no_response", "canonical_outcome": "no_reply", "label": "未回复", "symbol": "○", "display": "○ 未回复", "count": 2},
    ]


def test_e01_ce94_10_sample_fixture_and_export_consistency():
    """CE-9.4: completed=2, partial_or_failed=1, no_response=7 -> numerator=2, denominator=3, responded=2/3, response=3/10, full_planned=2/10."""
    outcomes = ["completed", "completed", "partial"] + ["no_response"] * 7
    res = review_adherence(_make_opp_dicts(outcomes), action_id="ac_temp_up_1c")

    assert res["adherence_numerator"] == 2
    assert res["adherence_denominator"] == 3  # no_response MUST NEVER enter denominator!
    assert res["responded_adherence_rate"] == pytest.approx(2 / 3)
    assert res["response_rate"] == pytest.approx(3 / 10)
    assert res["full_planned_rate"] == pytest.approx(2 / 10)
    assert res["display_status"] == "已计算"

    # Strict API / UI / export payload consistency
    export = res["export_payload"]
    assert export["adherence_numerator"] == res["adherence_numerator"] == 2
    assert export["adherence_denominator"] == res["adherence_denominator"] == 3
    assert export["responded_adherence_rate"] == res["responded_adherence_rate"]
    assert export["response_rate"] == res["response_rate"]
    assert export["full_planned_rate"] == res["full_planned_rate"]
    assert export["display_status"] == res["display_status"]
    assert export["three_state_badges"] == res["three_state_badges"]
    assert export["formula_note"] == res["formula_note"]


def test_e01_ce94_all_no_response_and_zero_opportunities():
    """All no_response -> responded_adherence_rate=None, display_status='暂无有效回复', capability_penalty=0.0."""
    all_silent = _make_opp_dicts(["no_response"] * 5)
    res_silent = review_adherence(all_silent, action_id="ac_temp_up_1c")
    assert res_silent["adherence_numerator"] == 0
    assert res_silent["adherence_denominator"] == 0
    assert res_silent["responded_adherence_rate"] is None
    assert res_silent["response_rate"] == 0.0
    assert res_silent["display_status"] == "暂无有效回复"
    assert res_silent["capability_penalty"] == 0.0

    # Zero opportunities -> cannot compute
    res_empty = review_adherence([], action_id="ac_temp_up_1c")
    assert res_empty["adherence_rate"] is None
    assert res_empty["responded_adherence_rate"] is None
    assert res_empty["cannot_compute"] is True
    assert res_empty["display_status"] == "暂无有效回复"


def test_e01_no_cross_action_backfill_and_no_opportunity_zero_penalty():
    opps_a = _make_opp_dicts(["no_opportunity", "no_reply"], action_id="ac_temp_up_1c")
    opps_b = _make_opp_dicts(["completed", "completed"], action_id="unplug_standby")
    mixed = review_adherence(opps_a + opps_b)

    assert mixed["cross_action_backfill"] is False
    assert mixed["by_action"]["ac_temp_up_1c"]["adherence_rate"] == 0.0
    assert mixed["by_action"]["ac_temp_up_1c"]["capability_penalty"] == 0.0
    assert mixed["by_action"]["ac_temp_up_1c"]["responded_adherence_rate"] is None
    assert mixed["by_action"]["unplug_standby"]["adherence_rate"] == 1.0


def test_e01_withdrawn_and_unsubscribed_cancel_reminders_and_block_grouping():
    engine = BehaviorAdherenceReviewEngine()
    opps = _make_opp_dicts(["completed", "no_response"], household="hh-withdrawn")

    res_withdrawn = engine.review(opps, action_id="ac_temp_up_1c", consent_state="withdrawn")
    assert res_withdrawn["pending_reminders_cancelled"] is True
    assert res_withdrawn["new_reminders_scheduled"] == 0
    assert res_withdrawn["reminders_allowed"] is False
    assert res_withdrawn["research_grouping_allowed"] is False
    assert res_withdrawn["adherence_rate"] is None

    res_by_id = engine.review(opps, action_id="ac_temp_up_1c", consent_state="granted", withdrawn_ids={"hh-withdrawn"})
    assert res_by_id["pending_reminders_cancelled"] is True
    assert res_by_id["new_reminders_scheduled"] == 0
    assert res_by_id["withdrawn_excluded_count"] == 2

    gate = engine.evaluate_reminder_gate("hh-withdrawn", consent_state="unsubscribed")
    assert gate["pending_reminders_cancelled"] is True
    assert gate["new_reminders_scheduled"] == 0
    assert gate["reminders_allowed"] is False
