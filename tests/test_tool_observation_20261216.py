"""Offline tool-scope and map-free ReAct observation contracts."""
from copy import deepcopy
import json
from types import SimpleNamespace

import pytest

from agent import tool_dispatcher as dispatcher
from agent.reflector import Reflector
from agent.travel.carbon import assess_route_carbon
from agent.travel.observation import route_observation
from llm.client import registry_tools_to_openai_format


def sample_routes(long_geometry=False):
    """Same synthetic options and real factor calculation, different geometry sizes."""
    point = "101.1234,31.1234"
    geometry = ";".join([point] * (650 if long_geometry else 4))
    routes = [
        {"type": "骑行", "distance_km": 4, "duration_min": 23, "cost_yuan": 0,
         "polyline": geometry, "geometry_segments": [geometry], "navigation_url": "private-link",
         "journey_legs": [{"origin_coord": point}], "score": 0.4, "weather_note": "大雨",
         **assess_route_carbon("骑行")},
        {"type": "地铁", "line": "合成线", "distance_km": 6, "duration_min": 18,
         "cost_yuan": None, "score": 0.8, "route_source": "模拟路线",
         "polyline": geometry, "geometry_segments": [geometry],
         **assess_route_carbon("地铁", 6, "合成城市")},
    ]
    return {"origin": "起点", "destination": "终点", "origin_coord": point,
            "routes": routes, "weather": {"weathercode": 65, "description": "大雨"},
            "recommended": routes[1], "source": "合成地图", "route_scope": "local",
            "data_quality": {"weather": "合成天气", "fare": "provider_observed_or_unknown"}}


@pytest.mark.parametrize("long_geometry", [False, True])
def test_route_projection_preserves_boundary_and_excludes_geometry(long_geometry):
    output = sample_routes(long_geometry)
    before = deepcopy(output)
    text = route_observation(output)
    assert len(text) <= 4000
    assert all(fragment not in text for fragment in (
        "101.1234", "private-link", "polyline", "geometry_segments", "origin_coord"))
    data = json.loads(text)
    assert data["omitted_routes"] == 0 and data["recommended_index"] == 1
    assert data["source"] == output["source"] and data["weather"] == output["weather"]
    bike, metro = data["routes"]
    assert not bike["eligible"] and bike["carbon_kg"] == 0 and bike["weather_note"] == "大雨"
    assert metro["eligible"] and metro["cost_yuan"] is None
    for row, raw in zip(data["routes"], before["routes"]):
        for key in ("carbon_kg", "carbon_boundary", "carbon_status", "carbon_assumptions",
                    "carbon_factor_source", "carbon_note", "carbon_formula", "carbon_reference_scope"):
            assert row.get(key) == raw.get(key)
    assert output == before and output["recommended"] is output["routes"][1]
    assert text == route_observation(sample_routes(not long_geometry))
    summary = Reflector._summarize_tools([{"name": "travel_planning", "success": True,
                                          "output": output}])
    assert summary.endswith(text)


def test_overflow_omits_whole_routes_and_keeps_late_selection():
    output = sample_routes()
    routes = output["routes"]
    routes[0]["carbon_assumptions"] = ["超长说明" * 2000]
    routes[:0] = [dict(routes[1], score=0.2) for _ in range(20)]
    text = route_observation(output)
    data = json.loads(text)
    assert len(text) <= 4000 and "超长说明" not in text
    assert data["omitted_routes"] == len(routes) - len(data["routes"]) > 0
    assert data["routes"][-1]["index"] == data["recommended_index"] == len(routes) - 1
    assert all(row["carbon_assumptions"] == routes[-1]["carbon_assumptions"]
               for row in data["routes"])


def test_oversized_selected_route_cannot_leave_dangling_index():
    output = sample_routes()
    output["recommended"]["carbon_assumptions"] = ["说明" * 3000]
    data = json.loads(route_observation(output))
    assert data["recommended_index"] is None and data["plan_status"] == "partial"
    assert data["omitted_routes"] == 1 and "recommendation_omitted" in data["problems"]
    assert not data["routes"][0]["eligible"]


def test_combination_stays_partial_and_unknowns_are_not_zero():
    output = sample_routes()
    output["routes"][0] = {
        "type": "骑行接驳＋公共交通", "duration_min": None, "distance_km": None,
        "cost_yuan": None, "known_duration_min": 30, "known_distance_km": 8,
        "known_carbon_kg": 0.4, "carbon_kg": None, "carbon_status": "partial",
        "recommendation_eligible": False, "recommendation_note": "共享单车可用性待确认",
        "composition": {"status": "derived_from_provider", "bike_availability": "unknown",
                        "total_status": "partial_known_legs_only"}}
    row = json.loads(route_observation(output))["routes"][0]
    assert not row["eligible"]
    assert all(row[key] == value for key, value in output["routes"][0].items())


@pytest.mark.parametrize("output", [None, {}, {"routes": []}, {"routes": [None]},
                                    {"routes": [{"carbon_kg": float("nan")}] }])
def test_invalid_observation_does_not_replay_raw_payload(output):
    assert json.loads(route_observation(output))["projection_omitted"] == "invalid_observation"


def test_empty_list_means_no_tools_even_with_registered_tools(monkeypatch):
    import agent.tools
    registry = SimpleNamespace(list_all=lambda: ["registered"],
                               get=lambda name: SimpleNamespace(description="stub", parameters=[]),
                               get_metadata=lambda name: None)
    monkeypatch.setattr(agent.tools, "get_registry", lambda: registry)
    assert registry_tools_to_openai_format([]) == []
    assert registry_tools_to_openai_format()[0]["function"]["name"] == "registered"
    calls = []

    def chat(messages, **kwargs):
        calls.append(kwargs)
        return SimpleNamespace(content="完成", tool_calls=[], error=None)

    result = dispatcher.run_react_loop([], SimpleNamespace(chat=chat), tool_names=[])
    assert result["success"] and len(calls) == 1 and "tools" not in calls[0]


def test_dispatch_and_prompt_share_intersection_and_log_is_unabridged(monkeypatch):
    output = sample_routes(True)
    sent, executions = [], []
    declarations = [{"type": "function", "function": {"name": name}}
                    for name in ("forbidden", "travel_planning")]
    monkeypatch.setattr(dispatcher, "registry_tools_to_openai_format", lambda names: declarations)

    def dispatch(name, args, **kwargs):
        executions.append(name)
        return {"success": True, "output": output}

    def chat(messages, **kwargs):
        sent.append(kwargs["tools"])
        calls = [{"id": name, "name": name, "arguments": "{}"} for name in
                 ("forbidden", "undeclared", "travel_planning")] if len(sent) == 1 else []
        return SimpleNamespace(content="" if calls else "完成", tool_calls=calls, error=None)

    monkeypatch.setattr(dispatcher, "dispatch_tool_call", dispatch)
    result = dispatcher.run_react_loop([{"role": "user", "content": "合成请求"}],
        SimpleNamespace(chat=chat), tool_names=["travel_planning", "undeclared"])
    assert sent == [[declarations[1]]] * 2 and executions == ["travel_planning"]
    assert all(tc["code"] == "TOOL_NOT_EXPOSED" for tc in result["tool_calls"][:2])
    assert result["tool_calls"][-1]["output"] == output
    assert result["messages"][-1]["content"] == route_observation(output)
