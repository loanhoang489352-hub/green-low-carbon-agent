"""Regression tests for Wave 12 Freezing Weather Cycling Guard, Transit Scoring & Exclusion Sanitization."""
from __future__ import annotations


def test_wave12_freezing_minus_5_7c_blocks_cycling_and_picks_transit_over_driving():
    """Direct replay of sr_A--ifQD (2026-12-27 10:42): -5.7°C sunny Beijing, 14.4-18.2 km."""
    from agent.decision.scorer import score_travel_routes
    from agent.travel.plan_check import _bad_weather, evaluate_cycling_weather

    weather = {"city": "北京市", "temp_c": -5.7, "wind_kmh": 3.8, "weathercode": 0, "description": "晴"}
    ok, note = evaluate_cycling_weather(weather, distance_km=14.4)
    assert ok is False
    assert "严寒" in note and "-5.7°C" in note
    assert _bad_weather({"weather": weather}, {"type": "骑行", "distance_km": 14.4}) is True
    assert _bad_weather({"weather": weather}, {"type": "公交+地铁", "distance_km": 16.5}) is False

    routes = [
        {"type": "公交+地铁", "distance_km": 16.5, "duration_min": 71.6, "cost_yuan": 5.0, "carbon_kg": 0.5759},
        {"type": "公交+地铁", "distance_km": 18.2, "duration_min": 71.8, "cost_yuan": 5.0, "carbon_kg": 0.359},
        {"type": "骑行", "distance_km": 14.4, "duration_min": 57.4, "cost_yuan": 0.0, "carbon_kg": 0.0},
        {"type": "自驾", "distance_km": 16.1, "duration_min": 31.4, "cost_yuan": None, "carbon_kg": 4.016},
    ]
    ranked, _, _ = score_travel_routes(routes, priority="balanced", weather=weather)
    # In -5.7°C weather, sheltered low-carbon 公交+地铁 MUST beat high-carbon unpriced 自驾 (4.016 kg)!
    assert ranked[0]["type"] == "公交+地铁"
    assert ranked[0]["personalized_score"] > [r for r in ranked if r["type"] == "自驾"][0]["personalized_score"]


def test_wave12_route_handler_localizes_freezing_weather_and_filters_internal_exclusion_tokens():
    from agent.travel.route_handler import _render_routes

    data = {
        "origin": "当前位置",
        "destination": "万家灯火大厦",
        "weather": {"city": "北京市", "temp_c": -5.7, "wind_kmh": 3.8, "weathercode": 0, "description": "晴"},
        "routes": [
            {"type": "公交+地铁", "distance_km": 18.2, "duration_min": 71.8, "cost_yuan": 5.0, "carbon_kg": 0.359},
        ],
        "recommended": {"type": "公交+地铁", "distance_km": 18.2, "duration_min": 71.8, "cost_yuan": 5.0, "carbon_kg": 0.359},
    }
    msg = _render_routes(data, "当前位置", "万家灯火大厦", excluded_modes={"travel_mode_choice"})
    assert "travel_mode_choice" not in msg
    assert "骑行适宜度 ⚠️ 不建议" in msg
    assert "-5.7°C" in msg
