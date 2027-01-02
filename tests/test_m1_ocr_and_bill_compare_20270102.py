"""M1 Track 1 tests: B01 OCR Enhancement + B02 Multi-Period Bill Comparison + CE-9.1 fixture."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from agent.energy.baseline_contracts import BillPeriod
from agent.tools import bill_and_label_ocr as ocr
from agent.tools.energy_bill_compare import EnergyBillCompareTool, compare_energy_bills
from server.errors import APIError
from server.router import RouterRegistry
from server.routers.bill_ocr import register_bill_ocr_routes


def _get_route(method: str, path: str):
    registry = RouterRegistry()
    register_bill_ocr_routes(registry)
    entry = registry.find(method, path)
    assert entry is not None
    assert entry.auth_required
    return entry.handler


# ========== B01: OCR Enhancement & Validation Guards ==========


def test_b01_explicit_period_anonymized_meter_and_actual_read():
    text = (
        "户号 88776655\n"
        "抄表周期：2027-01-01至2027-02-01\n"
        "抄表方式：智能表实抄\n"
        "本期用电量 310 kWh\n"
        "峰时电量 190 kWh 谷时电量 120 kWh\n"
        "本月电费 186.00 元"
    )
    res = ocr.parse_fields(text)
    assert res["fields"]["monthly_kwh"] == 310
    assert res["meter_alias"].startswith("meter-")
    assert "88776655" not in str(res)
    assert res["read_type"] == "actual"
    assert res["measurement_scope"] == "grid_import"
    assert res["estimated_read_notice"] is None
    assert res["billing_period"]["start"] == "2027-01-01"
    assert res["billing_period"]["end"] == "2027-02-01"
    assert res["billing_period"]["days"] == 31
    assert res["billing_period"]["date_status"] == "explicit_period"
    assert res["requires_manual_review"] is False
    assert res["missing_fields"] == []
    assert res["low_confidence_fields"] == []
    assert res["tou_accounting_available"] is True
    assert res["field_confidences"]["monthly_kwh"] >= 0.90


def test_b01_invoice_date_never_treated_as_usage_period():
    text = (
        "开票日期：2027-02-05\n"
        "本期用电量 280 kWh\n"
        "本月电费 168.00 元"
    )
    res = ocr.parse_fields(text)
    assert res["billing_period"]["invoice_date"] == "2027-02-05"
    assert res["billing_period"]["start"] is None
    assert res["billing_period"]["end"] is None
    assert res["billing_period"]["days"] is None
    assert res["billing_period"]["date_status"] == "invoice_date_only"
    assert res["validation_flags"]["ambiguous_date"] is True
    assert res["requires_manual_review"] is True
    assert "billing_period_start" in res["missing_fields"]
    assert "billing_period_end" in res["missing_fields"]


def test_b01_estimated_read_net_meter_tou_exceeds_and_overlap_guards():
    text = (
        "户号 99001122\n"
        "抄表周期 2027-01-15至2027-02-15\n"
        "估抄 净计量 光伏并网\n"
        "总用电量 100 度\n"
        "峰电量 70 度\n"
        "谷电量 50 度"
    )
    existing = [{"meter_alias": ocr._anonymize_meter_id("99001122"), "start": "2027-01-01", "end": "2027-02-01"}]
    res = ocr.parse_fields(text, existing_periods=existing)
    assert res["read_type"] == "estimated"
    assert res["estimated_read_notice"] is not None
    assert res["measurement_scope"] == "net_meter"
    assert res["validation_flags"]["tou_exceeds_total"] is True
    assert res["validation_flags"]["overlap_detected"] is True
    assert res["requires_manual_review"] is True
    assert res["tou_accounting_available"] is False
    assert "99001122" not in str(res)


# ========== B02: Multi-Period Bill Comparison & Invariants ==========


def test_b02_310_over_31_vs_280_over_28_invariant():
    prev = BillPeriod(
        meter_alias="demo-A",
        start="2027-01-01",
        end="2027-02-01",
        timezone="Asia/Shanghai",
        measurement_scope="grid_import",
        read_type="actual",
        energy_kwh=310,
        source="manual",
        revision=1,
    )
    curr = BillPeriod(
        meter_alias="demo-A",
        start="2027-02-01",
        end="2027-03-01",
        timezone="Asia/Shanghai",
        measurement_scope="grid_import",
        read_type="actual",
        energy_kwh=280,
        source="manual",
        revision=1,
    )
    res = compare_energy_bills(prev, curr)
    assert res["comparison_status"] == "descriptive_only"
    assert res["days"] == [31, 28]
    assert res["total_delta_kwh"] == -30.0
    assert res["daily_delta_kwh"] == 0.0
    assert res["daily_change_rate"] == 0.0
    assert res["saving_estimate"] is None
    assert res["abnormal_load_fluctuation"] is False
    assert res["abnormal_fluctuation_alerts"] == 0
    assert "billed_amount" in res["missing"]
    assert "baseline_history" in res["missing"]
    assert "different_period_lengths" in res["reasons"]
    assert "insufficient_history_for_attribution" in res["reasons"]
    # Factor receipt bound and version-pinned (default 2024_v1 = 0.5089)
    receipt = res["factor_receipt"]
    assert receipt["factor_version"] == "2024_v1"
    assert receipt["factor_value"] == pytest.approx(0.5089)
    assert receipt["source"] == "生态环境部"
    assert "0.5306 -> 0.5302 -> 0.5089" in receipt["version_history_note"]
    assert res["co2_delta_kg"] == pytest.approx(-30.0 * 0.5089)
    assert res["daily_co2_delta_kg"] == 0.0


def test_b02_zero_baseline_and_period_unknown():
    zero_prev = {
        "meter_alias": "demo-Z",
        "start": "2027-01-01",
        "end": "2027-02-01",
        "energy_kwh": 0,
    }
    curr = {
        "meter_alias": "demo-Z",
        "start": "2027-02-01",
        "end": "2027-03-01",
        "energy_kwh": 120,
    }
    res_zero = compare_energy_bills(zero_prev, curr)
    assert res_zero["pct_change"] is None
    assert res_zero["daily_change_rate"] is None
    assert res_zero["total_delta_kwh"] == 120.0
    assert res_zero["saving_estimate"] is None

    # Invalid / missing period -> period_unknown, no daily normalization
    bad_curr = {
        "meter_alias": "demo-Z",
        "start": "2027-02-01",
        "end": "2027-02-01",
        "energy_kwh": 120,
    }
    res_bad = compare_energy_bills(zero_prev, bad_curr)
    assert res_bad["comparison_status"] == "period_unknown"
    assert res_bad["daily_delta_kwh"] is None
    assert res_bad["daily_change_rate"] is None
    assert res_bad["abnormal_fluctuation_alerts"] == 0


def test_b02_price_volume_decomposition_and_unexplained_residual():
    prev = {
        "meter_alias": "demo-PV",
        "start": "2027-01-01",
        "end": "2027-02-01",
        "energy_kwh": 200.0,
        "billed_amount_cny": 120.0,  # 200 * 0.60
    }
    curr = {
        "meter_alias": "demo-PV",
        "start": "2027-02-01",
        "end": "2027-03-01",
        "energy_kwh": 250.0,
        "billed_amount_cny": 180.0,  # modeled 250 * 0.70 = 175.0 -> +5.0 unexplained
    }
    tariff = {
        "previous": {"flat_rate": 0.60},
        "current": {"flat_rate": 0.70},
    }
    res = compare_energy_bills(prev, curr, tariff_ref=tariff)
    # C(p0,q0)=120, C(p0,q1)=150, C(p1,q1)=175
    assert res["volume_effect_cny"] == pytest.approx(30.0)
    assert res["price_effect_cny"] == pytest.approx(25.0)
    assert res["cost_decomposition"]["modeled_cost_delta_cny"] == pytest.approx(55.0)
    assert res["cost_delta_cny"] == pytest.approx(60.0)
    assert res["unexplained_amount_cny"] == pytest.approx(5.0)

    # Incomplete TOU tariff must NEVER back-solve
    incomplete = compare_energy_bills(
        prev,
        curr,
        tariff_ref={"peak_rate": 0.8, "valley_rate": 0.4},
    )
    assert incomplete["volume_effect_cny"] is None
    assert incomplete["price_effect_cny"] is None
    assert incomplete["unexplained_amount_cny"] == pytest.approx(60.0)
    assert incomplete["cost_decomposition"]["missing_reason"] == "tou_breakdown_incomplete"


def test_b02_abnormal_load_fluctuation_and_pinned_factor_versions():
    prev = {
        "meter_alias": "demo-F",
        "start": "2027-01-01",
        "end": "2027-02-01",
        "energy_kwh": 310.0,  # 10/day
    }
    curr = {
        "meter_alias": "demo-F",
        "start": "2027-02-01",
        "end": "2027-03-01",
        "energy_kwh": 420.0,  # 15/day -> +50% (> 35%)
    }
    res_orig = compare_energy_bills(prev, curr, pinned_factor_version="2023_v1_orig")
    res_rev = compare_energy_bills(prev, curr, pinned_factor_version="2023_v2_revised")
    assert res_orig["abnormal_load_fluctuation"] is True
    assert res_orig["abnormal_fluctuation_alerts"] == 1
    assert "abnormal_load_fluctuation" in res_orig["reasons"]
    assert res_orig["factor_receipt"]["factor_version"] == "2023_v1_orig"
    assert res_orig["factor_receipt"]["factor_value"] == pytest.approx(0.5306)
    assert res_rev["factor_receipt"]["factor_version"] == "2023_v2_revised"
    assert res_rev["factor_receipt"]["factor_value"] == pytest.approx(0.5302)
    # 100 kWh difference between 2023_v1_orig and 2023_v2_revised is 0.04 kg CO2
    assert (res_orig["previous_co2_kg"] - res_rev["previous_co2_kg"]) == pytest.approx(310.0 * 0.0004)


def test_b02_tool_contract():
    tool = EnergyBillCompareTool()
    schema = tool.get_schema()
    assert schema["name"] == "energy_bill_compare"
    assert tool.description
    assert not tool.validate()
    assert tool.validate(previous={}, current={})

    res = tool.execute(
        previous={"meter_alias": "m1", "start": "2027-01-01", "end": "2027-02-01", "energy_kwh": 310},
        current={"meter_alias": "m1", "start": "2027-02-01", "end": "2027-03-01", "energy_kwh": 280},
    )
    assert res.success is True
    assert res.data["daily_delta_kwh"] == 0.0
    assert res.data["saving_estimate"] is None


# ========== CE-9.1 Exact Numeric Fixture ==========


def test_ce_9_1_confidence_gating_daily_normalization_and_missing_start_date():
    period_1 = {
        "meter_alias": "ce91-meter",
        "start": "2027-02-01",
        "end": "2027-03-01",  # 28 days
        "energy_kwh": 280.0,
        "peak_kwh": None,  # missing peak kWh
        "valley_kwh": 80.0,  # low confidence 0.42 < 0.90
        "start_reading": 1020.0,
        "end_reading": 1300.0,
        "field_confidences": {
            "energy_kwh": 0.98,
            "valley_kwh": 0.42,
            "start_reading": 0.55,
            "end_reading": 0.60,
        },
        "ambiguous_fields": ["start_reading", "end_reading"],
    }
    period_2 = {
        "meter_alias": "ce91-meter",
        "start": "2027-03-01",
        "end": "2027-05-02",  # 62 days
        "energy_kwh": 620.0,
        "field_confidences": {"energy_kwh": 0.97},
    }

    # B01 candidate validation with default confidence_threshold=0.90
    val1 = ocr.validate_candidate_bill(period_1, confidence_threshold=0.90)
    assert val1["requires_manual_review"] is True
    assert "valley_kwh" in val1["low_confidence_fields"]
    assert val1["tou_accounting_available"] is False
    assert val1["accounting_fields"]["peak_kwh"] is None
    assert val1["accounting_fields"]["valley_kwh"] is None
    assert val1["accounting_fields"]["start_reading"] is None
    assert val1["accounting_fields"]["end_reading"] is None

    # B02 comparison: 280/28 = 10.0 vs 620/62 = 10.0
    cmp_res = compare_energy_bills(period_1, period_2, confidence_threshold=0.90)
    assert cmp_res["days"] == [28, 62]
    assert cmp_res["daily_avg_kwh"] == [10.0, 10.0]
    assert cmp_res["daily_delta_kwh"] == 0.0
    assert cmp_res["daily_change_rate"] == 0.0
    assert cmp_res["abnormal_fluctuation_alerts"] == 0
    assert cmp_res["abnormal_load_fluctuation"] is False
    assert cmp_res["tou_accounting_available"] is False
    assert cmp_res["previous_accounting"]["peak_kwh"] is None
    assert cmp_res["previous_accounting"]["valley_kwh"] is None
    assert cmp_res["previous_accounting"]["start_reading"] is None
    assert cmp_res["previous_accounting"]["end_reading"] is None

    # Delete Period 2's start date -> no trusted days count -> daily_change_rate MUST be None,
    # NO zero-filling, NO back-solving, NO alert on raw total jump (280 -> 620).
    period_2_missing_start = dict(period_2)
    period_2_missing_start["start"] = None
    cmp_missing = compare_energy_bills(period_1, period_2_missing_start, confidence_threshold=0.90)
    assert cmp_missing["comparison_status"] == "period_unknown"
    assert cmp_missing["daily_delta_kwh"] is None
    assert cmp_missing["daily_change_rate"] is None
    assert cmp_missing["abnormal_load_fluctuation"] is False
    assert cmp_missing["abnormal_fluctuation_alerts"] == 0


# ========== Router: POST /api/bill-ocr/compare-preview ==========


def test_compare_preview_route_auth_manual_correction_and_no_persistence():
    preview_handler = _get_route("POST", "/api/bill-ocr/compare-preview")

    with pytest.raises(APIError) as exc:
        preview_handler(SimpleNamespace(current_user={"user_id": "anonymous"}), {})
    assert exc.value.status == 401

    sender = Mock()
    req_handler = SimpleNamespace(current_user={"user_id": "user-m1"}, send_json=sender)
    preview_handler(
        req_handler,
        {
            "previous": {
                "meter_alias": "demo-A",
                "start": "2027-01-01",
                "end": "2027-02-01",
                "energy_kwh": 310,
                "read_type": "actual",
            },
            "current": {
                "meter_alias": "demo-A",
                "start": None,  # missing before manual correction
                "end": "2027-03-01",
                "energy_kwh": 280,
                "read_type": "actual",
            },
            "manual_corrections": {
                "current": {"start": "2027-02-01"},
            },
        },
    )
    sender.assert_called_once()
    payload = sender.call_args.args[0]
    assert payload["preview_only"] is True
    assert payload["persisted"] is False
    assert payload["overlap_detected"] is False
    assert payload["comparison"]["daily_delta_kwh"] == 0.0
    assert payload["comparison"]["comparison_status"] == "descriptive_only"
    assert payload["comparison"]["saving_estimate"] is None
