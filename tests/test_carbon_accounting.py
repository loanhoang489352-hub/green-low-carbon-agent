"""Carbon results must preserve source, evidence, baseline and gas boundaries."""

import math
import pytest

from carbon.accounting import (
    ELECTRICITY_CO2_BOUNDARY, ELECTRICITY_LIFECYCLE_BOUNDARY,
    calculate_electricity_emission, electricity_factor_for, factor_registry,
    quantify_behavior,
)
from user_profile.carbon_footprint import CarbonFootprintCalculator


def saving_details(**changes):
    return {"baseline_kwh": 100, "actual_kwh": 80, "city": "北京",
            "period": "2026-10", "baseline_description": "同月原使用方式的用电基线",
            **changes}


def test_official_source_provenance_and_province_resolution():
    factor = electricity_factor_for("深圳市")
    assert factor.value == 0.4419
    assert factor.geography == "广东"
    assert factor.reporting_year == 2023
    assert factor.published_at == "2025-12-31"
    assert factor.source_url.endswith("W020251231726284332528.pdf")
    assert not factor.geography_fallback
    unknown = electricity_factor_for("未收录地点")
    assert unknown.geography == "全国" and unknown.geography_fallback


def test_registry_copy_cannot_override_active_factor():
    registry = factor_registry()
    registry["electricity"][ELECTRICITY_CO2_BOUNDARY]["values"]["全国"] = 99
    assert calculate_electricity_emission(10) == 5.306


def test_lifecycle_and_co2_use_distinct_official_years_and_units():
    consumption = quantify_behavior("electricity_consumption", 10, {
        "city": "北京", "boundary": ELECTRICITY_LIFECYCLE_BOUNDARY,
    })
    assert consumption["actual_emission_kg"] == 5.777
    assert consumption["gas"] == "CO2e" and consumption["unit"] == "kgCO2e"
    assert consumption["factor"]["geography"] == "全国"
    assert consumption["factor"]["reporting_year"] == 2024
    assert consumption["factor"]["published_at"] == "2025-10-24"
    with pytest.raises(ValueError, match="CO2e"):
        electricity_factor_for("北京", ELECTRICITY_LIFECYCLE_BOUNDARY).kg_co2_per_kwh


def test_activity_consumption_never_implies_saving():
    result = quantify_behavior("electricity_consumption", 100, {"city": "北京"})
    assert result["actual_emission_kg"] == 55.54
    assert result["avoided_emission_kg"] is None
    unverified = quantify_behavior("electricity", 100)
    assert unverified["actual_emission_kg"] is None
    assert unverified["avoided_emission_kg"] is None
    assert unverified["status"] == "unquantified"


def test_baseline_difference_keeps_actual_and_avoided_separate():
    result = quantify_behavior("electricity", 1, saving_details())
    assert result["actual_emission_kg"] == 44.432
    assert result["avoided_emission_kg"] == 11.108
    assert result["status"] == "estimated"
    assert result["evidence_level"] == "self_reported"
    assert result["factor"]["version"] == "2023-published-2025-12-31"


def test_usage_increase_is_negative_avoided_emissions():
    result = quantify_behavior("electricity", 1, saving_details(actual_kwh=120))
    assert result["actual_emission_kg"] == 66.648
    assert result["avoided_emission_kg"] == -11.108


@pytest.mark.parametrize("missing", ["period", "baseline_description"])
def test_saving_claim_requires_period_and_baseline_description(missing):
    details = saving_details()
    details.pop(missing)
    result = quantify_behavior("electricity", 1, details)
    assert result["avoided_emission_kg"] is None
    assert result["status"] == "unquantified"
    assert missing in result["missing_fields"]


def test_explicit_saved_kwh_requires_context_and_ignores_client_factor():
    result = quantify_behavior("electricity", 999, {
        "saved_kwh": 10, "period": "2026-10", "baseline_description": "旧设备同期基线",
        "factor": {"value": 999}, "evidence_level": "verified", "verified": True,
    })
    assert result["avoided_emission_kg"] == 5.306
    assert result["actual_emission_kg"] is None
    assert result["evidence_level"] == "self_reported"
    assert result["factor"]["value"] == 0.5306


def test_planned_quantification_remains_planned():
    result = quantify_behavior("electricity", 1, saving_details(evidence_level="planned"))
    assert result["evidence_level"] == "planned"
    assert result["status"] == "estimated"


@pytest.mark.parametrize("bad", [-1, math.nan, math.inf, -math.inf, 10 ** 400, True, "1", None])
def test_reject_invalid_activity_without_silent_defaults(bad):
    with pytest.raises(ValueError):
        quantify_behavior("bus", bad)
    with pytest.raises(ValueError):
        calculate_electricity_emission(bad)


def test_reject_invalid_nested_or_conflicting_electricity_inputs():
    with pytest.raises(ValueError):
        quantify_behavior("electricity", 1, saving_details(actual_kwh=math.nan))
    with pytest.raises(ValueError, match="conflicts"):
        quantify_behavior("electricity", 1, saving_details(saved_kwh=50))
    with pytest.raises(ValueError, match="conflicts"):
        quantify_behavior("electricity_consumption", 100, {"actual_kwh": 1})
    with pytest.raises(ValueError):
        quantify_behavior("electricity", 1, {"boundary": []})


@pytest.mark.parametrize("behavior", ["bus", "metro", "drive", "food", "purchase", "recycle", "plastic", "plant"])
def test_no_unsupported_universal_carbon_or_avoidance_constants(behavior):
    result = quantify_behavior(behavior, 10, {"factor": 0.21, "carbon_saved": 100})
    assert result["actual_emission_kg"] is None
    assert result["avoided_emission_kg"] is None
    assert result["status"] == "unquantified"


@pytest.mark.parametrize("behavior", ["walk", "bike", "WALKING", "CYCLING", "步行", "骑行"])
def test_active_travel_zero_is_only_actual_direct_operation(behavior):
    result = quantify_behavior(behavior, 5)
    assert result["actual_emission_kg"] == 0
    assert result["avoided_emission_kg"] is None
    assert result["boundary"] == "direct_vehicle_operation_only"


def test_legacy_calculator_drops_fixed_estimates_and_false_netted_report():
    calculator = CarbonFootprintCalculator()
    assert calculator.calculate_travel_emission(10, "公交车") is None
    assert calculator.calculate_diet_emission("牛肉", 1) is None
    assert calculator.calculate_consumption_emission("服装", 100) is None
    assert calculator.calculate_electricity_emission(10, "北京") == 5.554
    unknown = calculator.record_action("饮食", "牛肉", 1, "kg")
    assert unknown.amount is None and unknown.quantification["status"] == "unquantified"
    assert calculator.record_reduction("公共交通", 10)["减排量"] is None
    calculator.record_reduction("electricity", 1, saving_details())
    report = calculator.get_monthly_report()
    assert report["总排放_kg_CO2"] == 44.432
    assert report["总减排_kg_CO2"] == 11.108
    assert "净排放_kg_CO2" not in report
    assert "评级" not in report and "对比全国平均" not in report


def test_empty_report_unknown_and_boundary_totals_never_merge_co2e():
    calculator = CarbonFootprintCalculator()
    empty = calculator.get_monthly_report()
    assert empty["总排放_kg_CO2"] is None
    assert empty["总减排_kg_CO2"] is None
    assert empty["status"] == "unquantified"
    calculator.record_action("用电", "用电", 10, "kWh")
    calculator.record_action("用电", "用电", 10, "kWh", {"boundary": ELECTRICITY_LIFECYCLE_BOUNDARY})
    report = calculator.get_monthly_report()
    assert report["总排放_kg_CO2"] == 5.306
    assert report["totals_by_boundary"]["CO2e:electricity_lifecycle"]["actual_emission_kg"] == 5.777
    assert len(report["totals_by_boundary"]) == 2


def test_planned_consumption_and_savings_never_enter_actual_report_totals():
    calculator = CarbonFootprintCalculator()
    calculator.record_action("用电", "用电", 100, "kWh", {"evidence_level": "planned"})
    calculator.record_reduction("electricity", 1, saving_details(evidence_level="planned"))
    assert calculator.get_total_emission() is None
    assert calculator.get_total_reduction() is None
    assert calculator.get_category_breakdown() == {}
    report = calculator.get_monthly_report()
    assert report["总排放_kg_CO2"] is None and report["总减排_kg_CO2"] is None
    assert report["planned_emission_kg"]["CO2"] == 97.492
    assert report["planned_avoided_emission_kg"]["CO2"] == 11.108
    assert report["planned_record_count"] == 2
    assert report["totals_by_boundary"] == {}
    assert report["status"] == "unquantified"


def test_multiple_co2_boundaries_keep_main_and_category_totals_unknown():
    calculator = CarbonFootprintCalculator()
    calculator.record_action("其他", "用电", 10, "kWh")
    calculator.record_action("其他", "步行", 5, "km")
    assert calculator.get_total_emission() is None
    assert calculator.get_category_breakdown()["其他"] is None
    report = calculator.get_monthly_report()
    assert report["总排放_kg_CO2"] is None
    assert report["totals_by_boundary"]["CO2:electricity_generation_co2"]["actual_emission_kg"] == 5.306
    assert report["totals_by_boundary"]["CO2:direct_vehicle_operation_only"]["actual_emission_kg"] == 0


def test_plan_in_same_boundary_does_not_change_completed_total_or_breakdown():
    calculator = CarbonFootprintCalculator()
    calculator.record_action("用电", "用电", 10, "kWh")
    calculator.record_action("用电", "用电", 100, "kWh", {"evidence_level": "planned"})
    assert calculator.get_total_emission() == 5.306
    assert calculator.get_category_breakdown()["用电"] == 5.306
    report = calculator.get_monthly_report()
    assert report["totals_by_boundary"]["CO2:electricity_generation_co2"]["actual_emission_kg"] == 5.306
    assert report["planned_emission_kg"]["CO2"] == 53.06
