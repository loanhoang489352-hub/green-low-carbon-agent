"""Wave 22 tests: Nationwide province disambiguation, autonomous prefectures, long-haul driving guard, and polyline trim."""
from __future__ import annotations

from types import SimpleNamespace


def test_t1_province_lookup_and_autonomous_prefecture_normalization():
    from agent.travel.request import lookup_province, normalize_city

    prov, cities = lookup_province("云南")
    assert prov == "云南"
    assert "昆明" in cities and "大理" in cities and "丽江" in cities and "香格里拉" in cities

    prov2, _ = lookup_province("四川省")
    assert prov2 == "四川"

    # Autonomous prefectures & famous county-level tourist destinations
    for place in ("大理", "丽江", "西双版纳", "迪庆", "香格里拉", "九寨沟", "阿坝", "伊犁", "恩施", "阳朔", "敦煌"):
        city, code = normalize_city(place)
        assert city is not None and code is not None, f"failed to normalize {place}"


def test_t1_scenic_province_disambiguation_message():
    from agent.travel.scenic import render, resolve_destination

    found = resolve_destination("云南", None, None, None)
    assert found["status"] == "province_disambiguation"
    assert found["province"] == "云南"
    assert "昆明" in found["suggested_cities"]

    journey = {"days": [{"places": [], "unresolved_places": []}], "destination_status": "province_disambiguation", "duration_days": 2}
    msg = render(journey, "云南")
    assert "省级行政区" in msg
    assert "昆明" in msg and "大理" in msg
    assert "名称尚未匹配" not in msg


def test_t3_long_haul_solo_driving_does_not_beat_intercity_rail():
    from agent.decision.scorer import score_travel_routes

    routes = [
        {"type": "自驾", "distance_km": 2700.0, "duration_min": 1712.0, "cost_yuan": None, "carbon_kg": 641.97},
        {"type": "公共交通（含铁路）", "distance_km": 2650.0, "duration_min": 1900.0, "cost_yuan": 450.0, "carbon_kg": 82.0},
    ]
    # Even under heavy comfort-biased standing weights, 28.5h solo driving must NOT beat railway
    eligible, _, _ = score_travel_routes(
        routes,
        weights={"cost": 0.10, "carbon": 0.05, "time": 0.20, "comfort": 0.65},
    )
    assert eligible[0]["type"] == "公共交通（含铁路）"


def test_t3_stable_command_payload_trims_oversized_cross_province_polylines():
    from agent.commands import MAX_RESULT_BYTES, _stable_command_payload, canonical

    huge_polyline = ";".join(["116.397128,39.916527"] * 40000)
    fake_result = SimpleNamespace(
        message="北京到云南路线",
        conversation_id="conv-yn",
        intent="travel_planning",
        suggestions=[],
        knowledge_refs=[],
        memory_hints=[],
        profile_updates={},
        timestamp="2026-12-29T09:00:00",
        rag_context="",
        personalization_info={"travel_stage": "choosing"},
        recommendations=[],
        tool_result={
            "request_kind": "route",
            "routes": [
                {"type": "自驾", "distance_km": 2700.0, "polyline": huge_polyline},
                {"type": "公共交通（含铁路）", "distance_km": 2650.0, "polyline": huge_polyline},
            ],
            "recommended": {"type": "公共交通（含铁路）", "polyline": huge_polyline},
        },
        trace={},
    )
    payload = _stable_command_payload(fake_result)
    encoded = canonical(payload).encode("utf-8")
    assert len(encoded) < MAX_RESULT_BYTES
    assert "polyline" not in payload["tool_result"]["routes"][0]
    assert payload["tool_result"]["routes"][0]["distance_km"] == 2700.0


def test_t1_itinerary_handler_prepare_province_and_city_promotion():
    from agent.domain_execution import DomainInvocation
    from agent.travel.handler import ItineraryHandler, ItineraryServices
    from agent.travel.request import TravelRequest

    services = ItineraryServices(
        carbon_block=lambda city: "",
        load_state=lambda u, c: {},
        load_profile=lambda u: {},
        load_history=lambda c: [],
        generate_candidate=None,
        response_factory=lambda **kw: kw,
        logger=SimpleNamespace(debug=lambda *a, **k: None, exception=lambda *a, **k: None),
    )

    # 1) Province request enters scenic disambiguation cleanly without NameError
    req_prov = TravelRequest(kind="itinerary", destination="云南", days=2)
    h_prov = ItineraryHandler(services, req_prov)
    inv_prov = DomainInvocation(
        user_id="u1", conversation_id="c1", message="我要去云南两日游", trace=None
    )
    work_prov = h_prov.prepare(inv_prov)
    assert work_prov.scenic is True
    assert work_prov.request.destination == "云南"

    # 2) Follow-up supplying a real city promotes out of scenic deadlock
    h_promote = ItineraryHandler(services, req_prov)
    inv_promote = DomainInvocation(
        user_id="u1", conversation_id="c1", message="第1天第1站改为：香格里拉", trace=None
    )
    work_promote = h_promote.prepare(inv_promote)
    assert work_promote.scenic is False
    assert work_promote.request.city == "迪庆"
    assert work_promote.request.destination == "迪庆"


def test_t1_scenic_finalize_emits_province_city_suggestions():
    from agent.domain_execution import DomainInvocation, DomainValidation
    from agent.travel.handler import ItineraryHandler, ItineraryServices
    from agent.travel.request import TravelRequest

    captured = {}

    def _factory(**kw):
        captured.update(kw)
        return SimpleNamespace(**kw)

    services = ItineraryServices(
        carbon_block=lambda city: "",
        load_state=lambda u, c: {},
        load_profile=lambda u: {},
        load_history=lambda c: [],
        generate_candidate=None,
        response_factory=_factory,
        logger=SimpleNamespace(debug=lambda *a, **k: None, exception=lambda *a, **k: None),
    )
    req_prov = TravelRequest(kind="itinerary", destination="云南", days=2)
    handler = ItineraryHandler(services, req_prov)
    inv = DomainInvocation(user_id="u1", conversation_id="c1", message="我要去云南两日游", trace=None)
    work = handler.prepare(inv)
    work.journey = {
        "schema_version": 1,
        "days": [{"day": 1, "city": "", "places": [], "legs": [], "requested_places": ["云南"], "unresolved_places": [{"name": "云南", "place_index": 1, "status": "province_disambiguation", "candidate_alternatives": []}]}],
        "destination_status": "province_disambiguation",
        "duration_days": 2,
        "arrival_plan": {"status": "not_requested", "routes": []},
        "trip_scope": "unspecified",
        "schedule": [],
    }
    handler.finalize(work, DomainValidation(status="partial", scope="scenic"))
    assert captured["suggestions"] == ["昆明2日游", "大理2日游", "丽江2日游", "香格里拉2日游"]
