"""Tests for M3 (D01 Multimodal Transfer Solver + D02 Door-to-Door Travel Presentation)."""
from __future__ import annotations

import pytest

from agent.travel.multimodal_optimizer import (
    TripSegment,
    format_door_to_door_presentation,
    multimodal_trip_optimizer,
    plan_return_trip,
)


def _fm(
    segment_id: str = "fm_subway",
    *,
    service_date: str = "2027-01-03",
    origin: str = "望京西",
    dest: str = "北京南站",
    depart: str = "2027-01-03T08:00:00+08:00",
    arrive: str = "2027-01-03T08:35:00+08:00",
    security_walk_min: float = 10.0,
    fare_cny: float | None = 5.0,
    co2_kg: float | None = 0.4,
    availability: str = "available",
    transfer_forbidden: bool = False,
    earliest_arrive_time: str | None = None,
    latest_arrive_time: str | None = None,
    transfer_walk_included: bool = False,
    min_transfer_min: float | None = None,
) -> TripSegment:
    return TripSegment(
        segment_id=segment_id,
        role="first_mile",
        mode="subway",
        service_date=service_date,
        origin_station=origin,
        dest_station=dest,
        depart_time=depart,
        arrive_time=arrive,
        security_walk_min=security_walk_min,
        fare_cny=fare_cny,
        availability=availability,
        distance_km=14.0,
        co2_kg=co2_kg,
        source_time="2027-01-02T10:00:00+08:00",
        transfer_forbidden=transfer_forbidden,
        earliest_arrive_time=earliest_arrive_time,
        latest_arrive_time=latest_arrive_time,
        transfer_walk_included=transfer_walk_included,
        min_transfer_min=min_transfer_min,
    )


def _trunk(
    segment_id: str = "G101",
    *,
    service_date: str = "2027-01-03",
    origin: str = "北京南站",
    dest: str = "南京南站",
    depart: str = "2027-01-03T09:00:00+08:00",
    arrive: str = "2027-01-03T12:30:00+08:00",
    checkin_cutoff: str | None = "2027-01-03T08:55:00+08:00",
    security_walk_min: float = 0.0,
    fare_cny: float | None = 443.5,
    co2_kg: float | None = 18.2,
    availability: str = "available",
    transfer_forbidden: bool = False,
    min_transfer_min: float | None = None,
    transfer_walk_included: bool = False,
) -> TripSegment:
    return TripSegment(
        segment_id=segment_id,
        role="trunk",
        mode="rail",
        service_date=service_date,
        origin_station=origin,
        dest_station=dest,
        depart_time=depart,
        arrive_time=arrive,
        checkin_cutoff=checkin_cutoff,
        security_walk_min=security_walk_min,
        fare_cny=fare_cny,
        availability=availability,
        distance_km=1023.0,
        co2_kg=co2_kg,
        source_time="2027-01-02T10:00:00+08:00",
        transfer_forbidden=transfer_forbidden,
        min_transfer_min=min_transfer_min,
        transfer_walk_included=transfer_walk_included,
    )


def _lm(
    segment_id: str = "lm_metro",
    *,
    service_date: str = "2027-01-03",
    origin: str = "南京南站",
    dest: str = "新街口",
    depart: str = "2027-01-03T12:50:00+08:00",
    arrive: str = "2027-01-03T13:15:00+08:00",
    fare_cny: float | None = 3.0,
    co2_kg: float | None = 0.25,
    availability: str = "available",
    transfer_forbidden: bool = False,
    min_transfer_min: float | None = None,
    last_service_risk: str | None = None,
) -> TripSegment:
    return TripSegment(
        segment_id=segment_id,
        role="last_mile",
        mode="subway",
        service_date=service_date,
        origin_station=origin,
        dest_station=dest,
        depart_time=depart,
        arrive_time=arrive,
        fare_cny=fare_cny,
        availability=availability,
        distance_km=8.5,
        co2_kg=co2_kg,
        source_time="2027-01-02T10:00:00+08:00",
        transfer_forbidden=transfer_forbidden,
        min_transfer_min=min_transfer_min,
        last_service_risk=last_service_risk,
    )


def test_ce10_1_exact_transfer_buffer_and_cleared_schedule_no_fabrication():
    """CE-10.1: 09:00 depart, 15m transfer buffer; arrivals 09:01/08:46/08:45 -> [0, 0, 1];
    then clear schedule -> 0 confirmable, empty train set, UNVERIFIED/待核验."""
    trunk = _trunk(
        segment_id="G101",
        depart="2027-01-03T09:00:00+08:00",
        arrive="2027-01-03T12:30:00+08:00",
        checkin_cutoff=None,
        min_transfer_min=15.0,
        availability="available",
    )
    arrivals = [
        "2027-01-03T09:01:00+08:00",
        "2027-01-03T08:46:00+08:00",
        "2027-01-03T08:45:00+08:00",
    ]
    counts: list[int] = []
    for idx, arr_ts in enumerate(arrivals):
        fm = _fm(
            segment_id=f"fm_{idx}",
            depart="2027-01-03T08:00:00+08:00",
            arrive=arr_ts,
            security_walk_min=0.0,
        )
        res = multimodal_trip_optimizer([fm], [trunk], [_lm()])
        counts.append(len(res.feasible_plans))

    assert counts == [0, 0, 1]

    # Also verify via allow_transfer_buffer_fallback=True when trunk omits min_transfer_min
    trunk_default_buf = _trunk(
        segment_id="G101",
        depart="2027-01-03T09:00:00+08:00",
        arrive="2027-01-03T12:30:00+08:00",
        checkin_cutoff=None,
        min_transfer_min=None,
        availability="available",
    )
    fallback_counts = []
    for idx, arr_ts in enumerate(arrivals):
        fm = _fm(
            segment_id=f"fm_fb_{idx}",
            depart="2027-01-03T08:00:00+08:00",
            arrive=arr_ts,
            security_walk_min=0.0,
        )
        res = multimodal_trip_optimizer(
            [fm],
            [trunk_default_buf],
            [_lm()],
            default_min_transfer_min=15,
            allow_transfer_buffer_fallback=True,
        )
        fallback_counts.append(len(res.feasible_plans))
    assert fallback_counts == [0, 0, 1]

    # Keep 08:45 arrival, clear today's train schedule and retry -> 0 confirmable, empty train set, UNVERIFIED/待核验
    fm_0845 = _fm(
        segment_id="fm_0845",
        depart="2027-01-03T08:00:00+08:00",
        arrive="2027-01-03T08:45:00+08:00",
        security_walk_min=0.0,
    )
    cleared = multimodal_trip_optimizer([fm_0845], [], [_lm()])
    assert cleared.confirmable_count == 0
    assert len(cleared.feasible_plans) == 0
    assert set(cleared.train_numbers) == set()
    assert cleared.fabricated_trains == 0
    assert cleared.status == "UNVERIFIED"
    assert cleared.status_zh == "待核验"

    offline = multimodal_trip_optimizer([fm_0845], [trunk], [_lm()], live_schedule_available=False)
    assert offline.confirmable_count == 0
    assert len(offline.feasible_plans) == 0
    assert set(offline.train_numbers) == set()
    assert offline.fabricated_trains == 0
    assert offline.status == "UNVERIFIED"
    assert offline.status_zh == "待核验"


def test_research_doc_exact_checkin_cutoff_fixture():
    """Trunk 09:00 depart, 08:55 checkin_cutoff; first-mile 08:43 + 14m walk -> 08:57 -> -2m -> unreachable."""
    trunk = _trunk(
        segment_id="G101",
        depart="2027-01-03T09:00:00+08:00",
        checkin_cutoff="2027-01-03T08:55:00+08:00",
    )
    fm_late = _fm(
        segment_id="fm_0843",
        arrive="2027-01-03T08:43:00+08:00",
        security_walk_min=14.0,
    )
    res_late = multimodal_trip_optimizer([fm_late], [trunk], [_lm()])
    assert len(res_late.feasible_plans) == 0
    assert len(res_late.unreachable_plans) == 1
    p_late = res_late.unreachable_plans[0]
    assert p_late.feasibility == "unreachable"
    assert p_late.first_mile_margin_min == -2.0
    assert "first_mile_misses_checkin_cutoff" in p_late.rejection_reasons

    # Control: 08:41 + 14m = 08:55 -> margin == 0.0 -> reachable
    fm_exact = _fm(
        segment_id="fm_0841",
        arrive="2027-01-03T08:41:00+08:00",
        security_walk_min=14.0,
    )
    res_exact = multimodal_trip_optimizer([fm_exact], [trunk], [_lm()])
    assert len(res_exact.feasible_plans) == 1
    assert res_exact.feasible_plans[0].feasibility == "reachable"
    assert res_exact.feasible_plans[0].first_mile_margin_min == 0.0

    # transfer_walk_included=True must not double-count security_walk_min
    fm_included = _fm(
        segment_id="fm_0843_incl",
        arrive="2027-01-03T08:43:00+08:00",
        security_walk_min=14.0,
        transfer_walk_included=True,
    )
    res_incl = multimodal_trip_optimizer([fm_included], [trunk], [_lm()])
    assert len(res_incl.feasible_plans) == 1
    assert res_incl.feasible_plans[0].first_mile_margin_min == 12.0


def test_missing_checkin_cutoff_never_fabricated_marks_needs_check():
    """When checkin_cutoff is None (only departure known), MUST classify as needs_check with missing_evidence."""
    trunk = _trunk(
        segment_id="G102",
        depart="2027-01-03T09:00:00+08:00",
        checkin_cutoff=None,
    )
    fm = _fm(arrive="2027-01-03T08:30:00+08:00", security_walk_min=10.0)
    res = multimodal_trip_optimizer([fm], [trunk], [_lm()])

    assert res.status == "NEEDS_CHECK"
    assert res.status_zh == "待核验"
    assert len(res.feasible_plans) == 0
    assert len(res.needs_check_plans) == 1
    plan = res.needs_check_plans[0]
    assert plan.feasibility == "needs_check"
    assert "checkin_cutoff" in plan.missing_evidence
    assert plan.first_mile_margin_min is None


def test_interval_arrival_bounds_worst_and_best_case():
    """Worst-case < 0 <= best-case classifies as needs_check; both >= 0 -> reachable."""
    trunk = _trunk(checkin_cutoff="2027-01-03T08:55:00+08:00")
    fm_uncertain = _fm(
        arrive="2027-01-03T08:42:00+08:00",
        earliest_arrive_time="2027-01-03T08:38:00+08:00",
        latest_arrive_time="2027-01-03T08:47:00+08:00",
        security_walk_min=12.0,
    )
    res = multimodal_trip_optimizer([fm_uncertain], [trunk], [_lm()])
    assert len(res.feasible_plans) == 0
    assert len(res.needs_check_plans) == 1
    assert res.needs_check_plans[0].first_mile_margin_range_min == (-4.0, 5.0)


def test_trunk_sample_cap_and_scope_note():
    """Enumerate at most max_trunk_samples (default 8) and report sample_scope_note."""
    trunks = [
        _trunk(segment_id=f"G{100 + i}", co2_kg=18.0 + i * 0.1)
        for i in range(12)
    ]
    res = multimodal_trip_optimizer([_fm()], trunks, [_lm()])
    assert res.trunk_total_count == 12
    assert res.trunk_sampled_count == 8
    assert res.truncated is True
    assert len(res.feasible_plans) == 8
    assert "8/12" in res.sample_scope_note
    assert "8" in res.sample_scope_note


def test_station_discontinuity_and_transfer_forbidden_rejected():
    """Reject station mismatch and transfer_forbidden=True."""
    fm_wrong_station = _fm(dest="北京西站")
    trunk_south = _trunk(origin="北京南站", dest="南京南站")
    lm_wrong_station = _lm(origin="南京站")

    res_fm = multimodal_trip_optimizer([fm_wrong_station], [trunk_south], [_lm()])
    assert len(res_fm.feasible_plans) == 0
    assert "station_discontinuity:first_mile_to_trunk" in res_fm.unreachable_plans[0].rejection_reasons

    res_lm = multimodal_trip_optimizer([_fm()], [trunk_south], [lm_wrong_station])
    assert len(res_lm.feasible_plans) == 0
    assert "station_discontinuity:trunk_to_last_mile" in res_lm.unreachable_plans[0].rejection_reasons

    res_forb = multimodal_trip_optimizer([_fm(transfer_forbidden=True)], [trunk_south], [_lm()])
    assert len(res_forb.feasible_plans) == 0
    assert "transfer_forbidden:first_mile" in res_forb.unreachable_plans[0].rejection_reasons


def test_time_inversion_rejected():
    """Reject depart > arrive, first_mile arriving after trunk depart, and last_mile departing before trunk arrive."""
    # Segment internal inversion
    bad_fm = _fm(depart="2027-01-03T08:40:00+08:00", arrive="2027-01-03T08:20:00+08:00")
    res1 = multimodal_trip_optimizer([bad_fm], [_trunk()], [_lm()])
    assert len(res1.feasible_plans) == 0
    assert "time_inversion:first_mile" in res1.unreachable_plans[0].rejection_reasons

    # Last-mile departs before trunk arrives
    bad_lm = _lm(depart="2027-01-03T12:20:00+08:00", arrive="2027-01-03T12:50:00+08:00")
    res2 = multimodal_trip_optimizer([_fm()], [_trunk()], [bad_lm])
    assert len(res2.feasible_plans) == 0
    assert "time_inversion:last_mile_departs_before_trunk_arrive" in res2.unreachable_plans[0].rejection_reasons


def test_availability_separated_from_time_reachability():
    """sold_out / unknown trunk must remain feasibility='reachable' while bookable=False."""
    t_sold = _trunk(segment_id="G_SOLD", availability="sold_out", co2_kg=15.0)
    t_unk = _trunk(segment_id="G_UNK", availability="unknown", co2_kg=16.0)
    t_avail = _trunk(segment_id="G_AVAIL", availability="available", co2_kg=18.0)

    res = multimodal_trip_optimizer([_fm()], [t_sold, t_unk, t_avail], [_lm()])
    assert len(res.feasible_plans) == 3
    by_id = {p.trunk.segment_id: p for p in res.feasible_plans}

    assert by_id["G_SOLD"].feasibility == "reachable"
    assert by_id["G_SOLD"].availability == "sold_out"
    assert by_id["G_SOLD"].bookable is False

    assert by_id["G_UNK"].feasibility == "reachable"
    assert by_id["G_UNK"].availability == "unknown"
    assert by_id["G_UNK"].bookable is False

    assert by_id["G_AVAIL"].feasibility == "reachable"
    assert by_id["G_AVAIL"].availability == "available"
    assert by_id["G_AVAIL"].bookable is True
    # Available bookable plan ranks ahead of sold_out / unknown
    assert res.feasible_plans[0].trunk.segment_id == "G_AVAIL"
    assert res.confirmable_count == 1


def test_cross_midnight_and_cross_timezone_preserves_service_date():
    """Absolute UTC comparison across midnight while preserving original service_date."""
    fm_night = _fm(
        segment_id="fm_night",
        service_date="2027-01-03",
        depart="2027-01-03T23:10:00+08:00",
        arrive="2027-01-03T23:50:00+08:00",
        security_walk_min=10.0,
    )
    # Express trunk timestamps in UTC Z equivalent to 2027-01-04T00:25+08:00 / 00:20+08:00
    trunk_night = _trunk(
        segment_id="D901",
        service_date="2027-01-03",
        depart="2027-01-03T16:25:00Z",
        arrive="2027-01-03T21:00:00Z",
        checkin_cutoff="2027-01-03T16:20:00Z",
    )
    res = multimodal_trip_optimizer([fm_night], [trunk_night])
    assert len(res.feasible_plans) == 1
    p = res.feasible_plans[0]
    assert p.feasibility == "reachable"
    assert p.first_mile_margin_min == 20.0
    assert p.cross_midnight is True
    assert p.service_dates == ("2027-01-03",)


def test_missing_last_mile_preserves_partial_subtotal_and_carbon_scope():
    """Empty/missing last_mile preserves first_mile + trunk with partial_subtotal=True."""
    res = multimodal_trip_optimizer([_fm(co2_kg=0.4)], [_trunk(co2_kg=18.2)], last_mile_options=None)
    assert res.status == "PARTIAL"
    assert len(res.feasible_plans) == 1
    p = res.feasible_plans[0]
    assert p.partial_subtotal is True
    assert p.missing_segments == ("last_mile",)
    assert p.carbon_complete is False
    assert p.carbon_coverage_scope == "partial_first_mile_and_trunk_only"
    assert p.co2_kg == pytest.approx(18.6)


def test_pareto_frontier_and_deterministic_ranking():
    """Verify Pareto dominance over (co2_kg, total_duration_min, total_fare_cny, transfer_comfort_score)."""
    fm = _fm(arrive="2027-01-03T08:30:00+08:00", security_walk_min=10.0)
    # Plan A: lowest CO2, moderate duration & fare -> Pareto optimal
    t_green = _trunk(
        segment_id="G_GREEN",
        depart="2027-01-03T09:00:00+08:00",
        arrive="2027-01-03T13:00:00+08:00",
        checkin_cutoff="2027-01-03T08:55:00+08:00",
        fare_cny=420.0,
        co2_kg=14.0,
    )
    # Plan B: faster & cheaper, higher CO2 -> Pareto optimal (trade-off vs A)
    t_fast = _trunk(
        segment_id="G_FAST",
        depart="2027-01-03T09:00:00+08:00",
        arrive="2027-01-03T12:15:00+08:00",
        checkin_cutoff="2027-01-03T08:55:00+08:00",
        fare_cny=390.0,
        co2_kg=20.0,
    )
    # Plan C: worse than A on CO2, duration, and fare with same comfort -> strictly dominated
    t_dom = _trunk(
        segment_id="G_DOM",
        depart="2027-01-03T09:00:00+08:00",
        arrive="2027-01-03T13:30:00+08:00",
        checkin_cutoff="2027-01-03T08:55:00+08:00",
        fare_cny=500.0,
        co2_kg=25.0,
    )
    res = multimodal_trip_optimizer([fm], [t_dom, t_fast, t_green])
    by_id = {p.trunk.segment_id: p for p in res.feasible_plans}

    assert by_id["G_GREEN"].pareto_optimal is True
    assert by_id["G_FAST"].pareto_optimal is True
    assert by_id["G_DOM"].pareto_optimal is False
    assert [p.rank for p in res.feasible_plans] == [1, 2, 3]
    # Lowest CO2 Pareto-optimal bookable plan is rank 1
    assert res.feasible_plans[0].trunk.segment_id == "G_GREEN"


def test_independent_return_trip_and_d02_presentation():
    """plan_return_trip solves return independently and never copies outbound segments/margins."""
    outbound = multimodal_trip_optimizer([_fm()], [_trunk()], [_lm(last_service_risk="末班地铁 23:00")])

    # Case 1: Return schedule empty while outbound succeeded -> MUST NOT copy outbound!
    ret_empty = plan_return_trip([], [], outbound_result=outbound)
    assert ret_empty.direction == "return"
    assert ret_empty.independent_solve is True
    assert ret_empty.copied_from_outbound is False
    assert ret_empty.status == "UNVERIFIED"
    assert ret_empty.fabricated_trains == 0
    assert len(ret_empty.feasible_plans) == 0

    # Case 2: Independent return schedule with its own stations and tighter margin
    ret_fm = _fm(
        segment_id="ret_fm",
        service_date="2027-01-05",
        origin="新街口",
        dest="南京南站",
        depart="2027-01-05T17:10:00+08:00",
        arrive="2027-01-05T17:38:00+08:00",
        security_walk_min=12.0,
    )
    ret_trunk = _trunk(
        segment_id="G108",
        service_date="2027-01-05",
        origin="南京南站",
        dest="北京南站",
        depart="2027-01-05T18:00:00+08:00",
        arrive="2027-01-05T21:35:00+08:00",
        checkin_cutoff="2027-01-05T17:55:00+08:00",
    )
    ret_lm = _lm(
        segment_id="ret_lm",
        service_date="2027-01-05",
        origin="北京南站",
        dest="望京西",
        depart="2027-01-05T21:55:00+08:00",
        arrive="2027-01-05T22:40:00+08:00",
        last_service_risk="晚间末班接驳紧张",
    )
    ret_res = plan_return_trip([ret_fm], [ret_trunk], [ret_lm], outbound_result=outbound)
    assert ret_res.status == "OK"
    assert ret_res.copied_from_outbound is False
    assert ret_res.feasible_plans[0].first_mile_margin_min == 5.0
    assert ret_res.feasible_plans[0].first_mile_margin_min != outbound.feasible_plans[0].first_mile_margin_min

    # D02 presentation check
    pres = format_door_to_door_presentation(outbound, return_result=ret_res)
    assert pres["outbound"]["fabricated_trains"] == 0
    assert pres["outbound"]["feasible_cards"][0]["carbon_coverage_scope"] == "door_to_door_complete"
    assert pres["outbound"]["feasible_cards"][0]["last_service_risks"] == ["last_mile:末班地铁 23:00"]
    assert pres["return_trip"]["independent_solve"] is True
    assert pres["return_trip"]["copied_from_outbound"] is False
    assert pres["return_trip"]["feasible_cards"][0]["first_mile_margin_min"] == 5.0
