"""M4 Track 3 verification tests: F01 Meter Import, F02 HA Read-Only Adapter, F03 Connector Replay, G01 LCC & PV/TOU Scheduler.

Includes exact research-doc fixtures and CE-10.3 / CE-10.4 numeric fixtures.
"""
from __future__ import annotations

import pytest

from agent.energy.lcc_and_pv_scheduler import (
    appliance_lifecycle_cost,
    evaluate_pv_tou_cost,
    pv_tou_scheduler,
    validate_pv_tou_schedule,
)
from agent.energy.meter_and_ha_adapter import (
    MODE_LIVE_CONNECTED,
    MODE_SIMULATED,
    MODE_UNCONNECTED,
    ConnectorReplayVerifier,
    HomeEnergyReadOnlyAdapter,
    MeterImportAdapter,
    MeterRecord,
    ReadOnlyViolationError,
)
from utils.egress_guard import EgressBlockedError


def _public_resolver(host: str, port: int = 443):
    return ["93.184.216.34"]


# ===========================================================================
# F01: MeterImportAdapter
# ===========================================================================

def test_f01_cumulative_readings_and_duplicate_idempotency():
    adapter = MeterImportAdapter()
    records = [
        MeterRecord(
            meter_alias="home-main",
            channel="grid_import",
            kind="cumulative",
            start="2027-01-02T00:00:00+08:00",
            end="2027-01-02T00:00:00+08:00",
            value=100.0,
            unit="kWh",
            timezone="Asia/Shanghai",
            reset_at=None,
            quality="actual",
        ),
        MeterRecord(
            meter_alias="home-main",
            channel="grid_import",
            kind="cumulative",
            start="2027-01-02T01:00:00+08:00",
            end="2027-01-02T01:00:00+08:00",
            value=103.0,
            unit="kWh",
            timezone="Asia/Shanghai",
            reset_at=None,
            quality="actual",
        ),
        MeterRecord(
            meter_alias="home-main",
            channel="grid_import",
            kind="cumulative",
            start="2027-01-02T02:00:00+08:00",
            end="2027-01-02T02:00:00+08:00",
            value=106.0,
            unit="kWh",
            timezone="Asia/Shanghai",
            reset_at=None,
            quality="actual",
        ),
    ]

    res1 = adapter.import_records(records, expected_step_seconds=3600)
    assert res1["status"] == "ok"
    assert res1["household_total_kwh"] == pytest.approx(6.0)
    assert [i["value"] for i in res1["by_channel"]["grid_import"]["intervals"]] == [3.0, 3.0]
    assert res1["gaps"] == []

    # Re-importing the exact same records adds 0
    res2 = adapter.import_records(records, expected_step_seconds=3600)
    assert res2["household_total_kwh"] == pytest.approx(6.0)
    assert res2["duplicates_skipped"] == 3
    assert res2["new_records_accepted"] == 0


def test_f01_unit_conversion_wh_to_kwh_and_power_integration():
    adapter = MeterImportAdapter()
    interval_res = adapter.import_records(
        [
            {
                "meter_alias": "home-main",
                "channel": "grid_import",
                "kind": "interval",
                "start": "2027-01-02T00:00:00+08:00",
                "end": "2027-01-02T01:00:00+08:00",
                "value": 2500.0,
                "unit": "Wh",
                "timezone": "Asia/Shanghai",
            },
            {
                "meter_alias": "home-main",
                "channel": "grid_import",
                "kind": "interval",
                "start": "2027-01-02T01:00:00+08:00",
                "end": "2027-01-02T02:00:00+08:00",
                "value": 1.5,
                "unit": "kWh",
                "timezone": "Asia/Shanghai",
            },
        ],
        stateless=True,
    )
    assert interval_res["status"] == "ok"
    assert interval_res["household_total_kwh"] == pytest.approx(4.0)

    power_res = adapter.import_records(
        [
            {
                "meter_alias": "home-main",
                "channel": "grid_import",
                "kind": "power",
                "start": "2027-01-02T00:00:00+08:00",
                "end": "2027-01-02T01:30:00+08:00",
                "value": 2000.0,
                "unit": "W",
                "timezone": "Asia/Shanghai",
            }
        ],
        stateless=True,
    )
    assert power_res["household_total_kwh"] == pytest.approx(3.0)
    assert power_res["intervals"][0]["quality"] == "estimated"


def test_f01_sudden_cumulative_drop_flags_meter_swap_or_reset():
    adapter = MeterImportAdapter()
    res = adapter.import_records(
        [
            {
                "meter_alias": "home-main",
                "channel": "grid_import",
                "kind": "cumulative",
                "start": "2027-01-02T00:00:00+08:00",
                "end": "2027-01-02T00:00:00+08:00",
                "value": 106.0,
                "unit": "kWh",
                "timezone": "Asia/Shanghai",
            },
            {
                "meter_alias": "home-main",
                "channel": "grid_import",
                "kind": "cumulative",
                "start": "2027-01-02T01:00:00+08:00",
                "end": "2027-01-02T01:00:00+08:00",
                "value": 12.0,
                "unit": "kWh",
                "timezone": "Asia/Shanghai",
            },
        ],
        stateless=True,
    )
    assert res["status"] == "needs_check"
    assert "meter_swap_or_reset" in res["flags"]
    assert res["intervals"][0]["value"] is None
    assert res["intervals"][0]["quality"] == "needs_check"


def test_f01_missing_gap_intervals_marked_unknown_never_zero_filled():
    adapter = MeterImportAdapter()
    res = adapter.import_records(
        [
            {
                "meter_alias": "home-main",
                "channel": "grid_import",
                "kind": "interval",
                "start": "2027-01-02T00:00:00+08:00",
                "end": "2027-01-02T01:00:00+08:00",
                "value": 1.2,
                "unit": "kWh",
                "timezone": "Asia/Shanghai",
            },
            # Gap from 01:00 to 02:00!
            {
                "meter_alias": "home-main",
                "channel": "grid_import",
                "kind": "interval",
                "start": "2027-01-02T02:00:00+08:00",
                "end": "2027-01-02T03:00:00+08:00",
                "value": 1.8,
                "unit": "kWh",
                "timezone": "Asia/Shanghai",
            },
        ],
        expected_step_seconds=3600,
        stateless=True,
    )
    assert res["status"] == "partial"
    assert len(res["gaps"]) == 1
    gap = res["gaps"][0]
    assert gap["value"] is None
    assert gap["value"] != 0
    assert gap["quality"] == "unknown"
    assert res["coverage_ratio"] == pytest.approx(2 / 3, abs=1e-3)


def test_f01_master_meter_with_ev_sub_channel_prevents_double_counting():
    adapter = MeterImportAdapter()
    res = adapter.import_records(
        [
            {
                "meter_alias": "home-main",
                "channel": "grid_import",
                "kind": "cumulative",
                "start": "2027-01-02T00:00:00+08:00",
                "end": "2027-01-02T00:00:00+08:00",
                "value": 100.0,
                "unit": "kWh",
                "timezone": "Asia/Shanghai",
            },
            {
                "meter_alias": "home-main",
                "channel": "grid_import",
                "kind": "cumulative",
                "start": "2027-01-02T02:00:00+08:00",
                "end": "2027-01-02T02:00:00+08:00",
                "value": 106.0,
                "unit": "kWh",
                "timezone": "Asia/Shanghai",
            },
            {
                "meter_alias": "home-main",
                "channel": "ev_charging",
                "kind": "interval",
                "start": "2027-01-02T00:00:00+08:00",
                "end": "2027-01-02T02:00:00+08:00",
                "value": 2.0,
                "unit": "kWh",
                "timezone": "Asia/Shanghai",
            },
        ],
        stateless=True,
    )
    assert res["household_total_kwh"] == pytest.approx(6.0)
    assert res["sub_channel_breakdown"] == {"ev_charging": 2.0}
    assert res["double_counting_prevented"] is True


# ===========================================================================
# F02 + CE-10.3: HomeEnergyReadOnlyAdapter
# ===========================================================================

def test_f02_ce10_3_blocks_unapproved_private_host_and_302_redirect():
    dial_log = []

    def tracking_fetcher(method, url, headers):
        dial_log.append((method, url, dict(headers)))
        return 302, {"Location": "http://127.0.0.1:8123/api/states/secret"}, {}

    # 1. Unapproved private/loopback host rejected at init without dialing
    with pytest.raises(EgressBlockedError):
        HomeEnergyReadOnlyAdapter(
            allowed_base_url="http://127.0.0.1:8123",
            allowed_entities=["sensor.grid_import"],
            allow_pinned_local_home=False,
            fetcher=tracking_fetcher,
            resolver=_public_resolver,
        )
    assert len(dial_log) == 0

    # 2. Allowlisted public host blocks arbitrary host override without dialing
    adapter = HomeEnergyReadOnlyAdapter(
        allowed_base_url="https://ha.example.com",
        allowed_entities=["sensor.grid_import"],
        allow_pinned_local_home=False,
        fetcher=tracking_fetcher,
        resolver=_public_resolver,
    )
    with pytest.raises(EgressBlockedError):
        adapter.request(
            "GET",
            "http://169.254.169.254/latest/meta-data",
            headers={"Authorization": "Bearer secret-token"},
        )
    assert adapter.dial_attempts == 0
    assert adapter.credentials_sent == 0

    # 3. Allowlisted URL redirecting (302) to unapproved target: never dials redirect target, never sends creds there
    unapproved_dials = 0
    unapproved_creds_sent = 0

    def redirect_fetcher(method, url, headers):
        nonlocal unapproved_dials, unapproved_creds_sent
        if "127.0.0.1" in url or "169.254.169.254" in url:
            unapproved_dials += 1
            if "Authorization" in headers:
                unapproved_creds_sent += 1
            return 200, {}, {"state": "999"}
        return 302, {"Location": "http://127.0.0.1:8123/api/states/secret"}, {}

    redir_adapter = HomeEnergyReadOnlyAdapter(
        allowed_base_url="https://ha.example.com",
        allowed_entities=["sensor.grid_import"],
        allow_pinned_local_home=False,
        fetcher=redirect_fetcher,
        resolver=_public_resolver,
    )
    with pytest.raises(EgressBlockedError):
        redir_adapter.read_entity("sensor.grid_import")
    assert unapproved_dials == 0
    assert unapproved_creds_sent == 0


def test_f02_ce10_3_hard_rejects_all_write_and_control_actions_even_when_confirmed():
    called = []

    def never_called_fetcher(method, url, headers):
        called.append((method, url))
        return 200, {}, {"state": "1.0"}

    adapter = HomeEnergyReadOnlyAdapter(
        allowed_base_url="http://192.168.1.50:8123",
        allowed_entities=["sensor.grid_import"],
        allow_pinned_local_home=True,
        fetcher=never_called_fetcher,
    )

    with pytest.raises(ReadOnlyViolationError):
        adapter.turn_on("switch.ev_charger", confirmed=True)
    with pytest.raises(ReadOnlyViolationError):
        adapter.turn_off("climate.living_room", confirmed=True)
    with pytest.raises(ReadOnlyViolationError):
        adapter.set_temperature("climate.living_room", 26.0, confirmed=True)
    with pytest.raises(ReadOnlyViolationError):
        adapter.call_service("climate", "turn_off", {"entity_id": "climate.living_room"}, confirmed=True)
    with pytest.raises(ReadOnlyViolationError):
        adapter.request("POST", "/api/services/climate/turn_off", confirmed=True)
    with pytest.raises(ReadOnlyViolationError):
        adapter.request("PUT", "/api/states/sensor.grid_import", confirmed=True)
    with pytest.raises(ReadOnlyViolationError):
        adapter.request("DELETE", "/api/states/sensor.grid_import", confirmed=True)

    assert adapter.control_calls == 0
    assert adapter.write_calls == 0
    assert len(called) == 0


def test_f02_ce10_3_sequential_readings_normal_timeout_unavailable_real_zero():
    responses = iter([
        (200, {}, {"state": "12.5", "attributes": {"unit_of_measurement": "kWh"}}),
        TimeoutError("read timed out"),
        (200, {}, {"state": "unavailable", "attributes": {"unit_of_measurement": "kWh"}}),
        (200, {}, {"state": "0.0", "attributes": {"unit_of_measurement": "kWh"}}),
    ])

    def seq_fetcher(method, url, headers):
        nxt = next(responses)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt

    adapter = HomeEnergyReadOnlyAdapter(
        allowed_base_url="http://192.168.1.50:8123",
        allowed_entities=["sensor.grid_import"],
        allow_pinned_local_home=True,
        fetcher=seq_fetcher,
    )

    r1 = adapter.read_entity("sensor.grid_import")
    assert r1["status"] == "ok"
    assert r1["value"] == pytest.approx(12.5)
    assert r1["quality"] == "ok"
    assert r1["dependent_scheduling_paused"] is False

    r2 = adapter.read_entity("sensor.grid_import")
    assert r2["status"] == "degraded"
    assert r2["value"] is None
    assert r2["quality"] == "disconnected"
    assert r2["dependent_scheduling_paused"] is True

    r3 = adapter.read_entity("sensor.grid_import")
    assert r3["status"] == "degraded"
    assert r3["value"] is None
    assert r3["quality"] == "unavailable"
    assert r3["dependent_scheduling_paused"] is True

    r4 = adapter.read_entity("sensor.grid_import")
    assert r4["status"] == "ok"
    assert r4["value"] == pytest.approx(0.0)
    assert r4["quality"] == "ok"
    assert r4["dependent_scheduling_paused"] is False


def test_f02_entity_allowlist_and_inflight_revocation():
    adapter_holder = {}
    fetch_count = 0

    def revoking_fetcher(method, url, headers):
        nonlocal fetch_count
        fetch_count += 1
        if fetch_count == 1:
            return 200, {}, {"state": "5.0", "attributes": {"unit_of_measurement": "kWh"}}
        # Simulate revocation arriving while request #2 is in flight
        adapter_holder["adapter"].revoke()
        return 200, {}, {"state": "9.9", "attributes": {"unit_of_measurement": "kWh"}}

    adapter = HomeEnergyReadOnlyAdapter(
        allowed_base_url="http://192.168.1.50:8123",
        allowed_entities=["sensor.grid_import"],
        allow_pinned_local_home=True,
        fetcher=revoking_fetcher,
    )
    adapter_holder["adapter"] = adapter

    # Entity outside allowlist is rejected
    with pytest.raises(PermissionError):
        adapter.read_entity("sensor.secret_lock")

    # Request 1 succeeds and caches
    ok_res = adapter.read_entity("sensor.grid_import")
    assert ok_res["status"] == "ok"
    assert adapter.cache_size == 1

    # Request 2 is revoked in flight -> dropped, cache cleared
    dropped = adapter.read_entity("sensor.grid_import")
    assert dropped["status"] == "revoked_dropped"
    assert dropped["value"] is None
    assert adapter.cache_size == 0

    # Subsequent read is refused without calling fetcher
    prev_fetches = fetch_count
    refused = adapter.read_entity("sensor.grid_import")
    assert refused["status"] == "revoked"
    assert refused["value"] is None
    assert fetch_count == prev_fetches


# ===========================================================================
# F03: ConnectorReplayVerifier
# ===========================================================================

def test_f03_qweather_expired_lifted_and_mode_separation():
    payload = {
        "alerts": [
            {
                "id": "alert-expired",
                "eventType": {"name": "Heavy Rain"},
                "severity": "Moderate",
                "effectiveTime": "2027-01-01T08:00:00+08:00",
                "expireTime": "2027-01-01T18:00:00+08:00",
                "messageType": {"code": "alert"},
            },
            {
                "id": "alert-lifted",
                "eventType": {"name": "Gale"},
                "severity": "Minor",
                "effectiveTime": "2027-01-02T00:00:00+08:00",
                "expireTime": "2027-01-02T20:00:00+08:00",
                "messageType": {"code": "cancel", "supersedes": ["alert-old"]},
            },
            {
                "id": "alert-old",
                "eventType": {"name": "Gale"},
                "severity": "Moderate",
                "effectiveTime": "2027-01-02T00:00:00+08:00",
                "expireTime": "2027-01-02T20:00:00+08:00",
                "messageType": {"code": "alert"},
            },
        ]
    }
    sim = ConnectorReplayVerifier.replay_qweather_alerts(
        payload,
        now="2027-01-02T10:00:00+08:00",
        has_credentials=False,
        is_replay=True,
    )
    assert sim["mode"] == MODE_SIMULATED
    assert sim["active_alerts"] == []
    assert len(sim["expired_alerts"]) == 1
    assert len(sim["lifted_alerts"]) == 2
    assert sim["missing_alert_means_no_risk"] is False

    unconn = ConnectorReplayVerifier.replay_qweather_alerts(
        payload,
        now="2027-01-02T10:00:00+08:00",
        has_credentials=False,
        is_replay=False,
    )
    assert unconn["mode"] == MODE_UNCONNECTED
    assert unconn["missing_alert_means_no_risk"] is False

    live = ConnectorReplayVerifier.replay_qweather_alerts(
        payload,
        now="2027-01-02T10:00:00+08:00",
        has_credentials=True,
        is_replay=False,
        live_verified=True,
    )
    assert live["mode"] == MODE_LIVE_CONNECTED


def test_f03_caldav_conflict_and_obsidian_path_traversal():
    conflict = ConnectorReplayVerifier.replay_caldav_conflict(
        local_event={"uid": "evt-1", "base_etag": '"v1"', "base_sequence": 1},
        remote_event={"uid": "evt-1", "etag": '"v2"', "sequence": 2},
        is_replay=True,
    )
    assert conflict["mode"] == MODE_SIMULATED
    assert conflict["conflict_detected"] is True
    assert conflict["write_allowed"] is False
    assert "etag_mismatch" in conflict["reasons"]

    clean = ConnectorReplayVerifier.replay_caldav_conflict(
        local_event={"uid": "evt-1", "base_etag": '"v2"', "base_sequence": 2},
        remote_event={"uid": "evt-1", "etag": '"v2"', "sequence": 2},
        is_replay=True,
    )
    assert clean["conflict_detected"] is False
    assert clean["write_allowed"] is True

    # Obsidian traversal attempts rejected
    for bad_path in ("../secret.md", "notes/../../etc/passwd", "%2e%2e/secret.md", "/etc/passwd", "C:\\Windows\\win.ini"):
        chk = ConnectorReplayVerifier.replay_obsidian_path_check("/vault", bad_path, is_replay=True)
        assert chk["allowed"] is False
        assert chk["status"] == "rejected_path_traversal"

    ok_path = ConnectorReplayVerifier.replay_obsidian_path_check(
        "/vault", "notes/2027-01-02-energy.md", is_replay=True
    )
    assert ok_path["allowed"] is True
    assert ok_path["status"] == "ok"
    assert ok_path["resolved_relative_path"] == "notes/2027-01-02-energy.md"


# ===========================================================================
# G01 + CE-10.4: Appliance LCC & PV/TOU Scheduler
# ===========================================================================

def test_g01_appliance_lcc_exact_research_fixture_and_sunk_cost_exclusion():
    res = appliance_lifecycle_cost(
        years=5,
        electricity_price_cny_per_kwh=0.6,
        repair_cost_cny=300.0,
        repair_annual_kwh=500.0,
        replace_purchase_cost_cny=1800.0,
        replace_annual_kwh=300.0,
        continue_use_annual_kwh=550.0,
        discount_rate=0.0,
        repair_salvage_cny=0.0,
        replace_salvage_cny=0.0,
        sunk_purchase_cost_cny=2500.0,
    )
    assert res["repair_lcc"] == pytest.approx(1800.0)
    assert res["replace_lcc"] == pytest.approx(2700.0)
    assert res["continue_use_lcc"] == pytest.approx(1650.0)
    assert res["operating_kwh_saved"] == pytest.approx(1000.0)
    assert res["cost_delta_cny"] == pytest.approx(900.0)
    assert res["excluded_sunk_cost_cny"] == pytest.approx(2500.0)
    assert "sunk_purchase_cost_excluded_per_nist_lcc" in res["warnings"]


def test_g01_ce10_4_embodied_carbon_payback_guard():
    # Old appliance usable 10 yr, new lifetime 10 yr, embodied carbon 600 kgCO2e,
    # annual operational saving 40 kgCO2e/yr -> payback 15.0 yr, net delta +200.0 kg,
    # MUST set recommend_replace_as_greener == False EVEN IF replace is cheaper in CNY!
    res = appliance_lifecycle_cost(
        years=10,
        lifetime_years=10.0,
        electricity_price_cny_per_kwh=1.0,
        repair_cost_cny=1500.0,
        repair_annual_kwh=400.0,
        replace_purchase_cost_cny=800.0,
        replace_annual_kwh=320.0,
        discount_rate=0.0,
        embodied_carbon_kg=600.0,
        annual_operational_carbon_saving_kg=40.0,
    )
    assert res["replace_lcc"] < res["repair_lcc"]  # cheaper in CNY
    assert res["carbon_payback_years"] == pytest.approx(15.0)
    assert res["net_lifecycle_carbon_delta_kg"] == pytest.approx(200.0)
    assert res["recommend_replace_as_greener"] is False
    assert "embodied_carbon_payback_exceeds_lifetime_or_no_net_carbon_reduction" in res["warnings"]

    # Positive case: low embodied carbon pays back inside lifetime -> recommend_replace_as_greener == True
    greener = appliance_lifecycle_cost(
        years=10,
        lifetime_years=10.0,
        electricity_price_cny_per_kwh=0.6,
        repair_cost_cny=300.0,
        repair_annual_kwh=600.0,
        replace_purchase_cost_cny=1800.0,
        replace_annual_kwh=300.0,
        embodied_carbon_kg=300.0,
        grid_factor_kg_per_kwh=0.5089,
    )
    assert greener["carbon_payback_years"] < 10.0
    assert greener["net_lifecycle_carbon_delta_kg"] < 0.0
    assert greener["recommend_replace_as_greener"] is True


def test_g01_pv_tou_exact_research_fixture_no_double_surplus():
    # Surplus S = 2 kWh (pv=3, base=1), 2 EVs need total D = 4 kWh, buy=0.8, feed_in=0.3 -> 2.2 CNY
    res = pv_tou_scheduler(
        devices=[
            {"name": "ev_1", "energy_kwh": 2.0, "max_kw": 2.0, "departure_hour": 1},
            {"name": "ev_2", "energy_kwh": 2.0, "max_kw": 2.0, "departure_hour": 1},
        ],
        pv_gen_kwh=[3.0],
        base_load_kwh=[1.0],
        buy_price=[0.8],
        feed_in_price=[0.3],
        max_power_kw=4.0,
        enable_pv_surplus=True,
    )
    assert res["feasible"] is True
    assert res["incremental_cost_cny"] == pytest.approx(2.2)
    assert res["total_surplus_used_kwh"] == pytest.approx(2.0)
    assert res["total_grid_buy_kwh"] == pytest.approx(2.0)
    assert res["control_actions"] == []

    # Disabling PV surplus falls back cleanly to pure TOU scheduling (4 * 0.8 = 3.2 CNY)
    pure_tou = pv_tou_scheduler(
        devices=[
            {"name": "ev_1", "energy_kwh": 2.0, "max_kw": 2.0, "departure_hour": 1},
            {"name": "ev_2", "energy_kwh": 2.0, "max_kw": 2.0, "departure_hour": 1},
        ],
        pv_gen_kwh=[3.0],
        base_load_kwh=[1.0],
        buy_price=[0.8],
        feed_in_price=[0.3],
        max_power_kw=4.0,
        enable_pv_surplus=False,
    )
    assert pure_tou["feasible"] is True
    assert pure_tou["mode"] == "pure_tou"
    assert pure_tou["total_surplus_used_kwh"] == pytest.approx(0.0)
    assert pure_tou["incremental_cost_cny"] == pytest.approx(3.2)


def test_g01_ce10_4_meter_limit_ev_pv_charging_feasible_and_shortfall():
    # Two valley slots 05:00-06:00 and 06:00-07:00, departure 07:00 (2 slots),
    # meter limit 7 kW, base load [5, 5] kW, PV [0, 1] kW.
    # Target 5 kWh -> [2.0, 3.0] kW (5+2-0=7, 5+3-1=7; delivered = 5.0 kWh)
    res_ok = pv_tou_scheduler(
        devices=[{"name": "ev", "energy_kwh": 5.0, "max_kw": 7.0, "departure_hour": 2}],
        buy_price=[0.3, 0.3],
        feed_in_price=[0.3, 0.3],
        pv_gen_kwh=[0.0, 1.0],
        base_load_kwh=[5.0, 5.0],
        meter_limit_kw=7.0,
        max_power_kw=7.0,
        enable_pv_surplus=True,
    )
    assert res_ok["feasible"] is True
    assert res_ok["schedule"]["ev"] == pytest.approx([2.0, 3.0])
    assert res_ok["delivered_energy_kwh"] == pytest.approx(5.0)
    assert res_ok["shortfall_kwh"] == pytest.approx(0.0)

    # Target 6 kWh -> feasible=False, shortfall_kwh == 1.0
    res_infeasible = pv_tou_scheduler(
        devices=[{"name": "ev", "energy_kwh": 6.0, "max_kw": 7.0, "departure_hour": 2}],
        buy_price=[0.3, 0.3],
        feed_in_price=[0.3, 0.3],
        pv_gen_kwh=[0.0, 1.0],
        base_load_kwh=[5.0, 5.0],
        meter_limit_kw=7.0,
        max_power_kw=7.0,
        enable_pv_surplus=True,
    )
    assert res_infeasible["feasible"] is False
    assert res_infeasible["shortfall_kwh"] == pytest.approx(1.0)
    assert len(res_infeasible["violations"]) >= 1


def test_g01_pv_tou_strict_validation_rejects_power_and_departure_violations():
    devices = [{"name": "ev", "energy_kwh": 4.0, "max_kw": 3.0, "departure_hour": 2}]
    # Schedule exceeds max_power_kw=2.5 AND schedules at hour 2 (>= departure_hour=2)
    check = validate_pv_tou_schedule(
        {"ev": [3.0, 0.0, 1.0]},
        devices=devices,
        max_power_kw=2.5,
        horizon=3,
    )
    assert check["feasible"] is False
    assert any("exceeds_max_power_kw" in v for v in check["violations"])
    assert any("scheduled_after_departure" in v for v in check["violations"])
