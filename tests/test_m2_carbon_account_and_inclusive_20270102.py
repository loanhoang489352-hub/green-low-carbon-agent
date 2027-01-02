"""M2 tests: C02 Ledger Evidence & Versioning, C03 Personal Carbon Account, C04 Local Inclusive Voucher Reconciliation."""

from concurrent.futures import ThreadPoolExecutor
import pytest

from agent.tools.carbon_inclusive_ledger import (
    CarbonInclusiveLedgerTool,
    reconcile_local_voucher,
)
from carbon.personal_account import (
    IdempotencyConflictError,
    PersonalCarbonAccountService,
)


@pytest.fixture
def account_service(tmp_path):
    svc = PersonalCarbonAccountService(tmp_path / "personal_carbon.db")
    yield svc
    svc.close()


# ---------- C02 + CE-9.2: Strong Idempotency, 32-Thread Concurrency & Verified/Self-Reported Separation ----------


def test_ce92_32_concurrent_submissions_and_conflict_guard(account_service):
    """CE-9.2: 32 concurrent retries + timeout replay produce 1 record; modified payload conflicts without overwrite."""

    def submit_once(_):
        return account_service.record_activity(
            user_id="alice",
            idempotency_key="ce92-self-report-001",
            activity_type="checkin",
            quantity=1,
            unit="action",
            evidence_type="self_reported",
            channel="checkin",
            co2e_kg=2.0,
        )

    with ThreadPoolExecutor(max_workers=32) as pool:
        results = list(pool.map(submit_once, range(32)))

    # Timeout replay with identical payload after concurrent wave
    replay = submit_once("timeout-replay")

    created_count = sum(1 for r in results if r["created"])
    unique_ids = {r["record_id"] for r in results} | {replay["record_id"]}
    assert created_count == 1
    assert replay["created"] is False
    assert len(unique_ids) == 1

    summary = account_service.get_account_summary("alice")
    assert summary["active_record_count"] == 1
    assert summary["self_reported_co2e_kg"] == 2.0
    assert summary["verified_co2e_kg"] == 0.0

    # Same idempotency_key with modified payload (3 kgCO2e) MUST raise conflict and NEVER overwrite!
    with pytest.raises(IdempotencyConflictError):
        account_service.record_activity(
            user_id="alice",
            idempotency_key="ce92-self-report-001",
            activity_type="checkin",
            quantity=1,
            unit="action",
            evidence_type="self_reported",
            channel="checkin",
            co2e_kg=3.0,
        )

    after_conflict = account_service.get_account_summary("alice")
    assert after_conflict["active_record_count"] == 1
    assert after_conflict["self_reported_co2e_kg"] == 2.0
    assert after_conflict["verified_co2e_kg"] == 0.0


def test_verified_vs_self_reported_physical_separation(account_service):
    """Self-reported/checkin/estimated records must NEVER be added to verified_co2e_kg."""
    account_service.record_activity(
        user_id="alice",
        idempotency_key="bill-1",
        activity_type="electricity",
        quantity=100,
        unit="kWh",
        evidence_type="bill_verified",
        channel="master_meter",
        period_key="2026-10",
        factor_version="2024_v1",
    )
    account_service.record_activity(
        user_id="alice",
        idempotency_key="checkin-1",
        activity_type="checkin",
        quantity=1,
        unit="action",
        evidence_type="checkin",
        channel="checkin",
        co2e_kg=12.5,
    )
    account_service.record_activity(
        user_id="alice",
        idempotency_key="est-1",
        activity_type="electricity",
        quantity=50,
        unit="kWh",
        evidence_type="estimated",
        channel="self_report",
        factor_version="2024_v1",
    )

    summary = account_service.get_account_summary("alice")
    assert summary["verified_co2e_kg"] == pytest.approx(50.89)
    assert summary["self_reported_co2e_kg"] == pytest.approx(12.5 + 50 * 0.5089)
    assert summary["verified_record_count"] == 1
    assert summary["self_reported_record_count"] == 2


# ---------- C03: Multi-Source Deduplication, Mismatch Guard & Cross-Account Isolation ----------


def test_multi_source_deduplication_exact_research_doc_example(account_service):
    """Master 300 kWh + sub-daily summing to 300 kWh + home EV 40 kWh (included) => strictly 300 kWh."""
    account_service.record_activity(
        user_id="alice",
        idempotency_key="master-2026-10",
        activity_type="electricity",
        quantity=300,
        unit="kWh",
        evidence_type="bill_verified",
        channel="master_meter",
        household_id="hh-1",
        period_key="2026-10",
        factor_version="2024_v1",
    )
    for idx, daily_kwh in enumerate([100, 100, 100], start=1):
        account_service.record_activity(
            user_id="alice",
            idempotency_key=f"sub-daily-{idx}",
            activity_type="electricity",
            quantity=daily_kwh,
            unit="kWh",
            evidence_type="metered",
            channel="sub_daily",
            household_id="hh-1",
            period_key="2026-10",
            factor_version="2024_v1",
        )
    account_service.record_activity(
        user_id="alice",
        idempotency_key="ev-home-2026-10",
        activity_type="ev_charging",
        quantity=40,
        unit="kWh",
        evidence_type="metered",
        channel="ev_home_charger",
        household_id="hh-1",
        period_key="2026-10",
        included_in_master_meter=True,
        factor_version="2024_v1",
    )

    summary = account_service.get_account_summary("alice")
    assert summary["reconciliation_status"] == "reconciled"
    assert summary["discrepancy_kwh"] == 0.0
    assert summary["reconciled_electricity_kwh"] == 300.0
    assert summary["verified_co2e_kg"] == pytest.approx(300 * 0.5089)
    assert summary["breakdown"]["household_remainder_kwh"] == 260.0
    assert summary["breakdown"]["ev_kwh"] == 40.0


def test_sub_daily_mismatch_flags_needs_reconciliation_without_summing_or_averaging(account_service):
    """Master 300 kWh vs sub-daily 290 kWh => needs_reconciliation with discrepancy_kwh=10.0."""
    account_service.record_activity(
        user_id="alice",
        idempotency_key="master-mismatch",
        activity_type="electricity",
        quantity=300,
        unit="kWh",
        evidence_type="bill_verified",
        channel="master_meter",
        household_id="hh-1",
        period_key="2026-11",
        factor_version="2024_v1",
    )
    account_service.record_activity(
        user_id="alice",
        idempotency_key="sub-1",
        activity_type="electricity",
        quantity=150,
        unit="kWh",
        evidence_type="metered",
        channel="sub_daily",
        household_id="hh-1",
        period_key="2026-11",
        factor_version="2024_v1",
    )
    account_service.record_activity(
        user_id="alice",
        idempotency_key="sub-2",
        activity_type="electricity",
        quantity=140,
        unit="kWh",
        evidence_type="metered",
        channel="sub_daily",
        household_id="hh-1",
        period_key="2026-11",
        factor_version="2024_v1",
    )

    summary = account_service.get_account_summary("alice")
    assert summary["reconciliation_status"] == "needs_reconciliation"
    assert summary["discrepancy_kwh"] == 10.0
    # Must NEVER sum (590) or auto-average (295)
    assert summary["reconciled_electricity_kwh"] is None
    bucket = summary["periods"]["hh-1|2026-11"]
    assert bucket["master_meter_kwh"] == 300.0
    assert bucket["sub_daily_kwh"] == 290.0
    assert "sub_daily_master_meter_mismatch" in bucket["reasons"]


@pytest.mark.parametrize("order", ["meter_first", "commute_first"])
def test_ce92_ev_home_charging_commute_double_counting_order_invariant(tmp_path, order):
    """CE-9.2: Meter 300 kWh includes EV 60 kWh + linked commute trip @ 0.5 kg/kWh => 150.0 kg (120 + 30)."""
    svc = PersonalCarbonAccountService(tmp_path / f"ce92_{order}.db")
    try:
        def insert_meter():
            svc.record_activity(
                user_id="alice",
                idempotency_key="meter-300",
                activity_type="electricity",
                quantity=300,
                unit="kWh",
                evidence_type="bill_verified",
                channel="master_meter",
                household_id="hh-ev",
                period_key="2026-12",
                custom_factor_value=0.5,
                factor_version="fixed_0.5",
            )

        def insert_home_charger():
            svc.record_activity(
                user_id="alice",
                idempotency_key="charger-60",
                activity_type="ev_charging",
                quantity=60,
                unit="kWh",
                evidence_type="metered",
                channel="ev_home_charger",
                household_id="hh-ev",
                period_key="2026-12",
                included_in_master_meter=True,
                linked_charging_ref="voucher-ev-60",
                custom_factor_value=0.5,
                factor_version="fixed_0.5",
            )

        def insert_commute():
            svc.record_activity(
                user_id="alice",
                idempotency_key="commute-ev-60",
                activity_type="ev_commute",
                quantity=60,
                unit="kWh",
                evidence_type="external_verified",
                channel="ev_commute_trip",
                household_id="hh-ev",
                period_key="2026-12",
                charging_energy_kwh=60,
                linked_charging_ref="voucher-ev-60",
                custom_factor_value=0.5,
                factor_version="fixed_0.5",
            )

        if order == "meter_first":
            insert_meter()
            insert_home_charger()
            insert_commute()
        else:
            insert_commute()
            insert_home_charger()
            insert_meter()

        summary = svc.get_account_summary("alice")
        assert summary["reconciliation_status"] == "reconciled"
        assert summary["reconciled_electricity_kwh"] == 300.0
        assert summary["verified_co2e_kg"] == pytest.approx(150.0)
        assert summary["verified_co2e_kg"] != pytest.approx(180.0)
        assert summary["breakdown"]["household_remainder_kwh"] == pytest.approx(240.0)
        assert summary["breakdown"]["household_remainder_co2_kg"] == pytest.approx(120.0)
        assert summary["breakdown"]["ev_kwh"] == pytest.approx(60.0)
        assert summary["breakdown"]["ev_co2_kg"] == pytest.approx(30.0)
        flag_types = {f["type"] for f in summary["double_counting_flags"]}
        assert "ev_home_charging_commute_overlap" in flag_types
    finally:
        svc.close()


def test_cross_account_records_never_merge(account_service):
    """Records from different users with identical household_id, period, and kWh never merge."""
    for user in ("alice", "bob"):
        account_service.record_activity(
            user_id=user,
            idempotency_key="same-key",
            activity_type="electricity",
            quantity=300,
            unit="kWh",
            evidence_type="bill_verified",
            channel="master_meter",
            household_id="shared-alias",
            period_key="2026-10",
            factor_version="2024_v1",
        )

    alice_summary = account_service.get_account_summary("alice")
    bob_summary = account_service.get_account_summary("bob")
    assert alice_summary["reconciled_electricity_kwh"] == 300.0
    assert bob_summary["reconciled_electricity_kwh"] == 300.0
    assert alice_summary["active_record_count"] == 1
    assert bob_summary["active_record_count"] == 1


# ---------- C02: Immutable Factor Version Locking, Recalculation & Withdrawal ----------


def test_immutable_factor_locking_and_linked_recalculation(account_service):
    orig = account_service.record_activity(
        user_id="alice",
        idempotency_key="bill-2023-100",
        activity_type="electricity",
        quantity=100,
        unit="kWh",
        evidence_type="bill_verified",
        channel="master_meter",
        period_key="2023-08",
        factor_version="2023_v1_orig",
    )
    assert orig["factor_version"] == "2023_v1_orig"
    assert orig["factor_value"] == 0.5306
    assert orig["emission_kg"] == pytest.approx(53.06)
    assert orig["source"] == "生态环境部"
    assert orig["version_history_note"] == "0.5306 -> 0.5302 -> 0.5089"

    recalc = account_service.recalculate_record(
        user_id="alice",
        record_id=orig["record_id"],
        target_factor_version="2023_v2_revised",
        idempotency_key="recalc-2023-v2",
    )
    assert recalc["created"] is True
    assert recalc["record_kind"] == "recalculation"
    assert recalc["supersedes"] == orig["record_id"]
    assert recalc["factor_version"] == "2023_v2_revised"
    assert recalc["factor_value"] == 0.5302
    assert recalc["emission_kg"] == pytest.approx(53.02)
    assert recalc["delta_kg"] == pytest.approx(-0.04)

    # Original record MUST remain completely immutable in SQLite!
    stored_orig = account_service.get_record("alice", orig["record_id"])
    assert stored_orig["receipt_digest"] == orig["receipt_digest"]
    assert stored_orig["emission_kg"] == pytest.approx(53.06)
    assert stored_orig["factor_version"] == "2023_v1_orig"

    # Idempotent replay of recalculation returns original recalc record
    recalc_replay = account_service.recalculate_record(
        user_id="alice",
        record_id=orig["record_id"],
        target_factor_version="2023_v2_revised",
        idempotency_key="recalc-2023-v2",
    )
    assert recalc_replay["created"] is False
    assert recalc_replay["record_id"] == recalc["record_id"]

    # Active summary uses recalculated record (53.02), not double-counted (106.08)
    summary = account_service.get_account_summary("alice")
    assert summary["verified_co2e_kg"] == pytest.approx(53.02)
    assert summary["superseded_record_count"] == 1
    assert summary["active_record_count"] == 1


def test_withdraw_record_excludes_from_totals_and_preserves_audit(tmp_path):
    db_file = tmp_path / "persist.db"
    svc = PersonalCarbonAccountService(db_file)
    rec = svc.record_activity(
        user_id="alice",
        idempotency_key="withdraw-me",
        activity_type="electricity",
        quantity=100,
        unit="kWh",
        evidence_type="bill_verified",
        channel="master_meter",
        period_key="2026-09",
        factor_version="2024_v1",
    )
    withdrawn = svc.withdraw_record("alice", rec["record_id"], reason="duplicate utility upload")
    assert withdrawn["withdrawn_at"] is not None
    assert withdrawn["withdraw_reason"] == "duplicate utility upload"
    svc.close()

    # Re-open from SQLite to confirm persistence
    svc2 = PersonalCarbonAccountService(db_file)
    try:
        summary = svc2.get_account_summary("alice")
        assert summary["verified_co2e_kg"] == 0.0
        assert summary["active_record_count"] == 0
        assert summary["withdrawn_record_count"] == 1
        audit = svc2.list_records("alice", include_withdrawn=True)
        assert len(audit) == 1
        assert audit[0]["withdrawn_at"] is not None
        # Cross-user cannot withdraw or read alice's record
        assert svc2.get_record("bob", rec["record_id"]) is None
        with pytest.raises(KeyError):
            svc2.withdraw_record("bob", rec["record_id"], reason="unauthorized")
    finally:
        svc2.close()


# ---------- C04: Local Inclusive Voucher Reconciliation ----------


def test_c04_shanghai_bike_exact_example_and_duplicate_guard():
    """10 km * 0.098 kg/km * 0.95 = 0.931 kg (931 g); voucher 930 g => delta_g = -1."""
    seen_orders = set()
    first = reconcile_local_voucher(
        region="上海",
        kind="shared_bike",
        quantity=10,
        voucher_grams=930,
        platform_code="sh_suishenxing",
        order_alias="ord-20270102-01",
        voucher_status="user_uploaded",
        platform_connected=False,
        seen_orders=seen_orders,
    )
    assert first["precision"] == 0.95
    assert first["precision_defaulted"] is True
    assert first["method_version"] == "SHCER02020032026I"
    assert first["estimated_g"] == 931.0
    assert first["estimated_co2_kg"] == pytest.approx(0.931)
    assert first["voucher_g"] == 930.0
    assert first["delta_g"] == -1.0
    assert first["delta_source"] == "methodology_rounding_or_precision"
    assert first["duplicate"] is False
    assert first["new_credit_g"] == 930.0
    assert first["voucher_status"] == "user_uploaded"

    # Duplicate import with same (platform_code, order_alias) adds 0 new credit!
    dup = reconcile_local_voucher(
        region="上海",
        kind="shared_bike",
        quantity=10,
        voucher_grams=930,
        platform_code="sh_suishenxing",
        order_alias="ord-20270102-01",
        voucher_status="user_uploaded",
        platform_connected=False,
        seen_orders=seen_orders,
    )
    assert dup["duplicate"] is True
    assert dup["new_credit_g"] == 0.0
    assert dup["new_credit_co2_kg"] == 0.0


def test_c04_unconnected_platform_never_returns_official_verified():
    """When platform_connected=False, voucher_status MUST NEVER be 'official_verified'."""
    downgraded = CarbonInclusiveLedgerTool.reconcile_local_voucher(
        region="上海",
        kind="shared_bike",
        quantity=10,
        voucher_grams=930,
        platform_code="sh_green",
        order_alias="ord-02",
        voucher_status="official_verified",
        platform_connected=False,
    )
    assert downgraded["voucher_status"] == "user_uploaded"
    assert downgraded["status_downgraded"] is True
    assert downgraded["reconciliation_mode"] == "local_only"

    # When platform_connected=True, official_verified is permitted.
    connected = CarbonInclusiveLedgerTool.reconcile_local_voucher(
        region="上海",
        kind="shared_bike",
        quantity=10,
        voucher_grams=930,
        platform_code="sh_green",
        order_alias="ord-03",
        voucher_status="official_verified",
        platform_connected=True,
    )
    assert connected["voucher_status"] == "official_verified"
    assert connected["status_downgraded"] is False
    assert connected["reconciliation_mode"] == "platform_authorized"

    # Points status remains points when unconnected.
    pts = reconcile_local_voucher(
        region="上海",
        kind="shared_bike",
        quantity=10,
        voucher_grams=930,
        platform_code="sh_green",
        order_alias="ord-04",
        voucher_status="points",
        platform_connected=False,
        points=930,
    )
    assert pts["voucher_status"] == "points"
    assert pts["status_downgraded"] is False


def test_c04_tool_execute_backward_compatible_and_extended_fields():
    tool = CarbonInclusiveLedgerTool()
    res = tool.execute(
        region="上海",
        activities=[
            {"id": "a1", "kind": "shared_bike", "quantity": 10, "confirmed": True},
            {"id": "a2", "kind": "shared_bike", "quantity": 10, "confirmed": True},
        ],
        receipts=[
            {
                "id": "r1",
                "activity_id": "a1",
                "grams": 930,
                "platform_code": "sh_bike",
                "order_alias": "o1",
                "voucher_status": "official_verified",
                "platform_connected": False,
            },
            {
                "id": "r2",
                "activity_id": "a2",
                "grams": 930,
                "platform_code": "sh_bike",
                "order_alias": "o1",
                "voucher_status": "user_uploaded",
                "platform_connected": False,
            },
        ],
    )
    assert res.success is True
    line1, line2 = res.data["lines"]
    assert line1["estimated_grams"] == 931.0
    assert line1["difference_grams"] == -1.0
    assert line1["delta_source"] == "methodology_rounding_or_precision"
    assert line1["voucher_status"] == "user_uploaded"
    assert line1["duplicate"] is False
    assert line1["new_credit_g"] == 930.0
    assert line2["duplicate"] is True
    assert line2["new_credit_g"] == 0.0
