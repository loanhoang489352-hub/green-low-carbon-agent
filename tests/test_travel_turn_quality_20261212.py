"""Cross-city planning and rail carbon stay evidence bounded."""

from agent.travel.request import parse_travel_request
from agent.travel.intake import is_trip_request
from agent.travel.carbon import assess_route_carbon


def test_cross_city_green_plan_defaults_to_transport():
    text = "从北京到贵阳做绿色低碳出行规划"
    request = parse_travel_request(text)
    assert request.kind == "route"
    assert not is_trip_request(vars(request), text)
    mixed = "从北京到贵阳绿色低碳出行怎么走"
    assert not is_trip_request(vars(parse_travel_request(mixed)), mixed)
    navigation = "从北京到贵阳导航怎么走"
    assert not is_trip_request(vars(parse_travel_request(navigation)), navigation)
    only_navigation = "从北京到贵阳只看导航"
    assert not is_trip_request(vars(parse_travel_request(only_navigation)), only_navigation)


def test_rail_uses_its_own_factor_with_one_inferred_residual():
    parts = [
        {"mode": "walk", "distance_km": 1.0},
        {"mode": "metro", "distance_km": 4.0},
        {"mode": "high_speed_rail", "distance_km": None},
    ]
    result = assess_route_carbon("公共交通（含铁路）", 100.0, "北京", parts)
    assert result["carbon_status"] == "estimated_scenario"
    terms = result["carbon_calculation"]["terms"]
    assert [term["mode"] for term in terms] == ["walk", "metro", "high_speed_rail"]
    assert terms[-1]["distance_km"] == 95.0
    assert abs(sum(term["emission_kg"] for term in terms) - result["carbon_kg"]) < 0.0001
    assert "推算铁路距离" in " ".join(result["carbon_assumptions"])


def test_unknown_multiple_rail_lengths_do_not_become_fake_single_value():
    result = assess_route_carbon("公共交通（含铁路）", 100.0, "北京", [
        {"mode": "high_speed_rail", "distance_km": None},
        {"mode": "rail_conventional", "distance_km": None},
    ])
    assert result["carbon_kg"] is None
    assert result["carbon_status"] == "estimated_range"
    assert result["carbon_kg_range"]["high"] > result["carbon_kg_range"]["low"]
