"""Tests for M0 A02 (policy validity), C01 (versioned factors + CE-8.2), and M1/M2 schemas."""
from __future__ import annotations

import json
import math
import pytest

from agent.energy.policies import (
    POLICY_STATE_LABELS,
    REQUIRED_ELIGIBILITY_MATERIALS,
    clear_policy_validity_cache,
    policy_validity_checker,
)
from agent.energy.baseline_contracts import (
    ADHERENCE_FORMULA_NOTE,
    ADHERENCE_THREE_STATE_LABELS,
    ActivityEvidence,
    BillPeriod,
    Claim,
    PlannedOpportunity,
    compare_bill_periods,
    compute_adherence_metrics,
)
from carbon.accounting import (
    ELECTRICITY_CO2_BOUNDARY,
    ELECTRICITY_LIFECYCLE_BOUNDARY,
    FACTOR_VERSION_HISTORY_NOTE,
    VersionedEmissionLedger,
    compare_factor_versions,
    resolve_factor,
)


ALL_VERIFIED_MATERIALS = {k: True for k in REQUIRED_ELIGIBILITY_MATERIALS}


# ========== Track 2: A02 Policy Validity & CE-8.2 Boundary ==========

def test_a02_ce82_2026_hit_cached_then_expired_at_2027_boundary():
    """CE-8.2: 2026-12-31T23:59:59+08:00 hit must NEVER carry over to 2027-01-01T00:00:00+08:00 or 2027-01-02."""
    clear_policy_validity_cache()

    hit_2026 = policy_validity_checker(
        purchase_date="2026-12-31T23:59:59+08:00",
        jurisdiction="北京",
        category="空调",
        grade="1级",
        price=5000.0,
        rule_version="2026",
        eligibility_materials=ALL_VERIFIED_MATERIALS,
    )
    assert hit_2026["status"] == "active"
    assert hit_2026["eligible"] is True
    assert hit_2026["rule_estimate_cny"] == 750.0
    assert hit_2026["certain_subsidy_cny"] == 750.0
    assert hit_2026["policy_state_label"] == "需满足地区条件"
    assert hit_2026["source"] and hit_2026["updated_at"]

    # Same params at 2027-01-01T00:00:00+08:00 and 2027-01-02 (explicit 2026 or auto-inferred)
    for dt_str in ("2027-01-01T00:00:00+08:00", "2027-01-02"):
        for rv in ("2026", None):
            res = policy_validity_checker(
                purchase_date=dt_str,
                jurisdiction="北京",
                category="空调",
                grade="1级",
                price=5000.0,
                rule_version=rv,
                eligibility_materials=ALL_VERIFIED_MATERIALS,
            )
            assert res["rule_status"] == "EXPIRED"
            assert res["status"] == "expired"
            assert res["policy_state_code"] == "expired"
            assert res["policy_state_label"] == "已过期"
            assert res["eligible"] is False
            assert res["excluded_from_eligible_list"] is True
            assert res["certain_subsidy_cny"] == 0.0
            assert res["new_policy_eligibility"] == "UNKNOWN"
            assert res["missing_reasons"]
            assert "必得" not in (res.get("note") or "")
            assert "必领" not in (res.get("note") or "")


def test_a02_2027_gas_water_heater_cap_and_eligibility_gate():
    """2027 燃气热水器 1级能效 @ 4000 CNY -> 15% capped at 500 CNY; unverified materials -> certain=0."""
    unverified = policy_validity_checker(
        purchase_date="2027-01-02",
        jurisdiction="上海",
        category="燃气热水器",
        grade="1级",
        price=4000.0,
    )
    assert unverified["rule_version"] == "2027"
    assert unverified["status"] == "needs_eligibility_check"
    assert unverified["policy_state_code"] == "pending_verification"
    assert unverified["policy_state_label"] == "待核验"
    assert unverified["rule_estimate_cny"] == 500.0
    assert unverified["certain_subsidy_cny"] == 0.0
    assert set(REQUIRED_ELIGIBILITY_MATERIALS).issubset(set(unverified["missing_reasons"]))
    assert unverified["actual_claim_status"] == "not_submitted"
    assert "必得" not in unverified["note"] and "必领" not in unverified["note"]

    verified = policy_validity_checker(
        purchase_date="2027-01-02",
        jurisdiction="上海",
        category="燃气热水器",
        grade="1级",
        price=4000.0,
        eligibility_materials=ALL_VERIFIED_MATERIALS,
    )
    assert verified["status"] == "active"
    assert verified["policy_state_code"] == "regional_conditions_required"
    assert verified["policy_state_label"] == "需满足地区条件"
    assert verified["rule_estimate_cny"] == 500.0
    assert verified["certain_subsidy_cny"] == 500.0
    assert verified["missing_reasons"] == []
    assert verified["source"] and verified["updated_at"]
    assert "必得" not in verified["note"] and "必领" not in verified["note"]


def test_a02_mcp_server_exposes_policy_validity_checker_and_guards_subsidy_matcher():
    import importlib.util
    from pathlib import Path

    server_path = Path(__file__).resolve().parents[1] / "scripts" / "mcp_green_domain_server.py"
    if not server_path.is_file():
        fallback = Path("D:/green-agent/scripts/mcp_green_domain_server.py")
        if fallback.is_file():
            server_path = fallback
        else:
            pytest.skip("scripts/mcp_green_domain_server.py not present in isolated sandbox")
    spec = importlib.util.spec_from_file_location("mcp_green_domain_server_test", server_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    tools_resp = mod.handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    tool_names = {t["name"] for t in tools_resp["result"]["tools"]}
    assert "policy_validity_checker" in tool_names
    assert "subsidy_matcher" in tool_names

    # Direct MCP call to policy_validity_checker for 2027 air conditioner -> expired, not 2026 reuse
    call_resp = mod.handle_request({
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {
            "name": "policy_validity_checker",
            "arguments": {
                "purchase_date": "2027-01-02",
                "jurisdiction": "北京",
                "category": "空调",
                "grade": "1级",
                "price": 5000.0,
            },
        },
    })
    payload = json.loads(call_resp["result"]["content"][0]["text"])
    assert payload["rule_status"] == "EXPIRED"
    assert payload["certain_subsidy_cny"] == 0.0
    assert payload["policy_state_label"] == POLICY_STATE_LABELS["expired"]

    # subsidy_matcher with purchase_date="2027-01-02" delegates to policy_validity_checker
    sm_2027 = mod.handle_request({
        "jsonrpc": "2.0",
        "id": 3,
        "method": "tools/call",
        "params": {
            "name": "subsidy_matcher",
            "arguments": {
                "category": "空调",
                "price_cny": 5000.0,
                "energy_grade": "1级",
                "purchase_date": "2027-01-02",
            },
        },
    })
    sm_payload = json.loads(sm_2027["result"]["content"][0]["text"])
    assert sm_payload["eligible"] is False
    assert sm_payload["certain_subsidy_cny"] == 0.0


# ========== Track 2: C01 Immutable Versioned Factors & CE-8.2 ==========

def test_c01_resolve_all_three_national_versions_and_receipt_fields():
    v1 = resolve_factor("electricity", "全国", 2023, ELECTRICITY_CO2_BOUNDARY, pinned_version="2023_v1_orig")
    v2 = resolve_factor("electricity", "全国", 2023, ELECTRICITY_CO2_BOUNDARY, pinned_version="2023_v2_revised")
    v2024 = resolve_factor("electricity", "全国", 2024, ELECTRICITY_CO2_BOUNDARY, pinned_version="2024_v1")

    assert v1["value"] == 0.5306
    assert v2["value"] == 0.5302
    assert v2024["value"] == 0.5089

    for item in (v1, v2, v2024):
        assert item["gas"] == "CO2"
        assert item["unit"] == "kg_co2_per_kwh"
        assert item["source"] == "生态环境部"
        assert item["version_history_note"] == FACTOR_VERSION_HISTORY_NOTE == "0.5306 -> 0.5302 -> 0.5089"
        assert item["factor_version"] == item["version"]
        assert item["factor_value"] == item["value"]
        assert item["source_url"].startswith("https://www.mee.gov.cn/")

    # as_of resolution respects published_at
    as_of_mid_2026 = resolve_factor("electricity", "全国", 2023, ELECTRICITY_CO2_BOUNDARY, as_of="2026-06-01")
    assert as_of_mid_2026["version"] == "2023_v1_orig" and as_of_mid_2026["value"] == 0.5306
    as_of_2027 = resolve_factor("electricity", "全国", 2023, ELECTRICITY_CO2_BOUNDARY, as_of="2027-01-02")
    assert as_of_2027["version"] == "2023_v2_revised" and as_of_2027["value"] == 0.5302

    # Region gap in 2023_v2_revised must NOT silently fall back to 全国
    missing_prov = resolve_factor("electricity", "北京", 2023, ELECTRICITY_CO2_BOUNDARY, pinned_version="2023_v2_revised")
    assert missing_prov["value"] is None
    assert missing_prov["selection_reason"] == "region_not_available_in_pinned_version"


def test_c01_compare_factor_versions_100kwh_and_co2_co2e_separation():
    diff = compare_factor_versions(100, "2023_v1_orig", "2023_v2_revised")
    assert diff["comparable"] is True
    assert diff["gas"] == "CO2"
    assert diff["emission_a_kg"] == 53.06
    assert diff["emission_b_kg"] == 53.02
    assert diff["delta_kg"] == -0.04
    assert diff["abs_delta_kg"] == 0.04
    assert diff["co2_kg"] == {"2023_v1_orig": 53.06, "2023_v2_revised": 53.02}
    assert diff["co2e_kg"] is None

    # CO2 vs CO2e must remain strictly separate
    cross_gas = compare_factor_versions(100, "2024_v1", "2024_lifecycle_v1")
    assert cross_gas["comparable"] is False
    assert cross_gas["delta_kg"] is None
    assert cross_gas["co2_kg"] == {"2024_v1": 50.89}
    assert cross_gas["co2e_kg"] == {"2024_lifecycle_v1": 57.77}


def test_c01_ce82_immutable_original_receipt_and_idempotent_recalculation():
    """CE-8.2: 1000 kWh 2023 original stays 530.6; idempotent recalc adds 1 record (530.2); 2024 comparison isolated."""
    ledger = VersionedEmissionLedger()

    orig = ledger.record_original(
        bill_id="bill-2023-1000kwh",
        kwh=1000.0,
        pinned_version="2023_v1_orig",
        region="全国",
    )
    assert orig.emission_kg == 530.6
    assert orig.factor_version == "2023_v1_orig"
    assert orig.factor_value == 0.5306
    assert orig.source == "生态环境部"
    assert orig.version_history_note == "0.5306 -> 0.5302 -> 0.5089"
    original_digest = orig.digest

    # Explicit recalculation retried twice with same idempotency key -> ONLY 1 linked record (530.2)
    r1 = ledger.recalculate(orig.receipt_id, target_version="2023_v2_revised", idempotency_key="recalc-2023-v2-key")
    r2 = ledger.recalculate(orig.receipt_id, target_version="2023_v2_revised", idempotency_key="recalc-2023-v2-key")
    assert r1.receipt_id == r2.receipt_id
    assert r1.emission_kg == 530.2
    assert r1.supersedes_receipt_id == orig.receipt_id
    assert len(ledger.linked_records(orig.receipt_id)) == 1

    # Conflicting parameters with same idempotency key must fail
    with pytest.raises(ValueError, match="conflict"):
        ledger.recalculate(orig.receipt_id, target_version="2024_v1", idempotency_key="recalc-2023-v2-key")

    # 2024 comparison (508.9) is read-only and does NOT cross-contaminate 2023 original
    cmp_2024 = ledger.compare_with_version(orig.receipt_id, target_version="2024_v1")
    assert cmp_2024["emission_a_kg"] == 530.6
    assert cmp_2024["emission_b_kg"] == 508.9
    assert len(ledger.linked_records(orig.receipt_id)) == 1

    # Original bill digest and replayed value stay strictly 530.6 kg CO2
    replayed = ledger.replay_receipt(orig.receipt_id)
    assert replayed.emission_kg == 530.6
    assert replayed.digest == original_digest
    assert ledger.get_receipt(orig.receipt_id).emission_kg == 530.6


# ========== Track 4: M1/M2 Schemas (BillPeriod, PlannedOpportunity, ActivityEvidence, Claim) ==========

def test_track4_bill_period_and_two_period_comparison_example():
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
    res = compare_bill_periods(prev, curr)
    assert res["comparison_status"] == "descriptive_only"
    assert res["days"] == [31, 28]
    assert res["total_delta_kwh"] == -30
    assert res["daily_delta_kwh"] == 0
    assert res["cost_delta_cny"] is None
    assert res["saving_estimate"] is None
    assert "billed_amount" in res["missing"]
    assert "baseline_history" in res["missing"]
    assert "different_period_lengths" in res["reasons"]
    assert "insufficient_history_for_attribution" in res["reasons"]

    # Zero baseline -> pct_change is None
    zero_prev = BillPeriod(
        meter_alias="demo-A", start="2027-01-01", end="2027-02-01", timezone="Asia/Shanghai",
        measurement_scope="grid_import", read_type="actual", energy_kwh=0, source="manual", revision=1,
    )
    assert compare_bill_periods(zero_prev, curr)["pct_change"] is None

    # Peak + valley > total rejected
    with pytest.raises(ValueError, match="peak_kwh"):
        BillPeriod(
            meter_alias="demo-A", start="2027-01-01", end="2027-02-01", timezone="Asia/Shanghai",
            measurement_scope="grid_import", read_type="actual", energy_kwh=100, source="manual",
            peak_kwh=70, valley_kwh=40,
        )

    # Overlapping or different meters -> not_comparable
    other_meter = BillPeriod(
        meter_alias="demo-B", start="2027-02-01", end="2027-03-01", timezone="Asia/Shanghai",
        measurement_scope="grid_import", read_type="actual", energy_kwh=280, source="manual",
    )
    assert compare_bill_periods(prev, other_meter)["comparison_status"] == "not_comparable"


def test_track4_planned_opportunity_7_sample_adherence_and_no_cross_action_backfill():
    outcomes = [
        "full_execution",
        "full_execution",
        "partial_execution",
        "explicit_not_done",
        "no_opportunity",
        "no_reply",
        "no_reply",
    ]
    opps = [
        PlannedOpportunity(
            household_alias="hh-001",
            action_id="ac_temp_up_1c",
            plan_version="p1",
            scheduled_at=f"2027-01-0{idx + 1}T20:00:00+08:00",
            opportunity_id=f"opp-{idx + 1}",
            decision_id=f"dec-{idx + 1}",
            outcome=outcome,
            event_time=None if outcome == "no_reply" else f"2027-01-0{idx + 1}T21:00:00+08:00",
            revision=1,
        )
        for idx, outcome in enumerate(outcomes)
    ]

    metrics = compute_adherence_metrics(opps, action_id="ac_temp_up_1c")
    assert metrics["total_planned"] == 7
    assert metrics["full_adherence_rate"] == pytest.approx(2 / 7)
    assert metrics["legacy_encouragement_rate"] == pytest.approx(3 / 4)
    assert metrics["no_reply_count"] == 2
    assert metrics["three_state_summary"] == {
        "完整执行 ✓": 2,
        "部分执行 ◐": 1,
        "未回复 ○": 2,
    }
    assert metrics["display_labels"] == ADHERENCE_THREE_STATE_LABELS
    assert metrics["formula_note"] == ADHERENCE_FORMULA_NOTE == "坚持率 = 完整执行 / 应执行项；未回复单列，不计入成功或失败"

    # Cross-action isolation: adding completed opportunities for another action must NOT backfill ac_temp_up_1c
    other_action_opp = PlannedOpportunity(
        household_alias="hh-001",
        action_id="unplug_standby",
        plan_version="p1",
        scheduled_at="2027-01-06T20:00:00+08:00",
        opportunity_id="opp-other-1",
        decision_id="dec-other-1",
        outcome="full_execution",
        event_time="2027-01-06T20:10:00+08:00",
        revision=1,
    )
    mixed = compute_adherence_metrics(opps + [other_action_opp])
    assert mixed["cross_action_backfill"] is False
    assert mixed["by_action"]["ac_temp_up_1c"]["full_adherence_rate"] == pytest.approx(2 / 7)
    assert mixed["by_action"]["unplug_standby"]["full_adherence_rate"] == pytest.approx(1.0)


def test_track4_activity_evidence_and_claim_schemas():
    ev = ActivityEvidence(
        event_id="evt-001",
        occurred_from="2027-01-01T00:00:00+08:00",
        occurred_until="2027-02-01T00:00:00+08:00",
        recorded_at="2027-02-02T10:00:00+08:00",
        scope="grid_import",
        channel="manual_bill",
        source_ref="bill:demo-A:2027-01",
        revision=2,
        supersedes="evt-000",
        withdrawn_at=None,
    )
    assert ev.is_withdrawn is False
    assert ev.to_dict()["supersedes"] == "evt-000"

    claim = Claim(
        event_id="evt-001",
        record_kind="actual_emission",
        evidence_type="metered",
        boundary=ELECTRICITY_CO2_BOUNDARY,
        gas="CO2",
        factor_version="2023_v1_orig",
        amount=530.6,
        uncertainty={"low": 525.0, "high": 536.2},
        calculation_version="v1",
    )
    assert claim.to_dict()["gas"] == "CO2"

    with pytest.raises(ValueError, match="gas"):
        Claim(
            event_id="evt-001",
            record_kind="actual_emission",
            evidence_type="metered",
            boundary=ELECTRICITY_CO2_BOUNDARY,
            gas="CH4",
            factor_version="2023_v1_orig",
            amount=10.0,
        )

    with pytest.raises(ValueError, match="finite"):
        Claim(
            event_id="evt-001",
            record_kind="actual_emission",
            evidence_type="metered",
            boundary=ELECTRICITY_CO2_BOUNDARY,
            gas="CO2",
            factor_version="2023_v1_orig",
            amount=math.nan,
        )
