"""Exercise public MCP calls and recommendation quantities without external APIs."""

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.parse import parse_qs, urlsplit

import pytest

from carbon.accounting import quantify_behavior
from user_profile.personalized_recommender import (
    PersonalizedRecommendationEngine,
    Recommendation,
    UNQUANTIFIED_CARBON_NOTE,
)


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "mcp_real_server.py"
_spec = importlib.util.spec_from_file_location("carbon_test_real_mcp", SCRIPT)
mcp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mcp)


def tool_call(name, arguments):
    response = mcp.handle_request({"jsonrpc": "2.0", "id": 7, "method": "tools/call",
                                   "params": {"name": name, "arguments": arguments}})
    return response["result"], json.loads(response["result"]["content"][0]["text"])


@pytest.mark.parametrize("mode", [None, "car", "drive", "bus", "metro"])
def test_mcp_distance_alone_is_not_a_transport_factor(mode):
    result, calculation = tool_call("carbon_calc", {"distance_km": 10, "mode": mode})
    assert result["isError"] is False
    assert calculation["distance_km"] == 10
    assert calculation["factor_kg_per_km"] is None
    assert calculation["carbon_kg"] is None
    assert calculation["actual_emission_kg"] is None
    assert calculation["avoided_emission_kg"] is None
    assert calculation["status"] == "unquantified"
    assert calculation["missing_fields"]


@pytest.mark.parametrize("mode", ["walking", "cycling"])
def test_mcp_walk_and_bike_zero_is_limited_to_direct_operation(mode):
    result, calculation = tool_call("carbon_calc", {"distance_km": 10, "mode": mode})
    assert result["isError"] is False
    assert calculation["carbon_kg"] == 0
    assert calculation["boundary"] == "direct_vehicle_operation_only"
    assert calculation["avoided_emission_kg"] is None
    assert calculation["factor_kg_per_km"] is None


@pytest.mark.parametrize("amount", [None, True, -1, float("nan"), float("inf"), "10"])
def test_mcp_invalid_activity_is_an_error_and_never_fake_zero(amount):
    result, calculation = tool_call("carbon_calc", {"distance_km": amount, "mode": "bus"})
    assert result["isError"] is True
    assert "error" in calculation
    assert "carbon_kg" not in calculation


def test_mcp_electricity_uses_shared_source_boundary_and_baseline():
    details = {"city": "北京"}
    result, calculation = tool_call("carbon_calc", {"amount": 10, "mode": "electricity_consumption",
                                                    "details": details})
    expected = quantify_behavior("electricity_consumption", 10, details)
    assert result["isError"] is False
    assert calculation["actual_emission_kg"] == expected["actual_emission_kg"]
    assert calculation["factor"] == expected["factor"]
    assert calculation["factor"]["source_url"].startswith("https://")
    assert calculation["factor"]["reporting_year"]
    assert calculation["activity_unit"] == "kWh" and calculation["distance_km"] is None
    assert calculation["avoided_emission_kg"] is None

    _, missing = tool_call("carbon_calc", {"amount": 2, "mode": "electricity"})
    assert missing["status"] == "unquantified"
    assert missing["avoided_emission_kg"] is None
    savings = {"saved_kwh": 2, "baseline_description": "same appliance and service level",
               "period": "2026-10-11", "city": "北京"}
    result, calculation = tool_call("carbon_calc", {"amount": 2, "mode": "electricity", "details": savings})
    assert result["isError"] is False
    assert calculation["status"] == "estimated"
    assert calculation["actual_emission_kg"] is None
    assert calculation["avoided_emission_kg"] == quantify_behavior("electricity", 2, savings)["avoided_emission_kg"]


def test_mcp_rejects_conflicting_amount_aliases():
    result, calculation = tool_call("carbon_calc", {"amount": 5, "distance_km": 10, "mode": "car"})
    assert result["isError"] is True
    assert "conflicts" in calculation["error"]


def test_mcp_declares_legacy_distance_new_amount_and_required_city():
    response = mcp.handle_request({"id": 1, "method": "tools/list"})
    schemas = {tool["name"]: tool["inputSchema"] for tool in response["result"]["tools"]}
    assert schemas["carbon_calc"]["anyOf"] == [{"required": ["distance_km"]}, {"required": ["amount"]}]
    assert schemas["carbon_calc"]["properties"]["details"]["type"] == "object"
    assert "city" in schemas["transit_route"]["required"]


def test_stdio_launch_from_other_directory_uses_same_quantification(tmp_path):
    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize"},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
         "params": {"name": "carbon_calc", "arguments": {"distance_km": 10, "mode": "bus"}}},
    ]
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1", DATA_DIR=str(tmp_path / "data"))
    run = subprocess.run([sys.executable, str(SCRIPT)], input="\n".join(json.dumps(r) for r in requests) + "\n",
                         capture_output=True, text=True, encoding="utf-8", cwd=tmp_path, env=env, timeout=20)
    assert run.returncode == 0, run.stderr
    responses = [json.loads(line) for line in run.stdout.splitlines()]
    assert [response["id"] for response in responses] == [1, 2]
    assert responses[0]["result"]["serverInfo"]["name"] == "real-data-mcp-server"
    calculation = json.loads(responses[1]["result"]["content"][0]["text"])
    assert calculation["status"] == "unquantified" and calculation["carbon_kg"] is None


def mock_route(monkeypatch, transits):
    monkeypatch.setenv("GAODE_API_KEY", "isolated-test-key")
    monkeypatch.setattr(mcp, "_geocode", lambda address, city: {"lng": 116.1 if address == "origin" else 116.2,
                                                              "lat": 39.9, "city": city})
    urls = []

    def get(url):
        urls.append(url)
        return {"status": "1", "route": {"transits": transits}}

    monkeypatch.setattr(mcp, "_get", get)
    return urls


def test_mcp_retains_api_routes_without_inventing_route_carbon(monkeypatch):
    urls = mock_route(monkeypatch, [
        {"distance": "4321", "duration": "1800", "segments": [{"bus": {"buslines": [{"name": "8路"}]}}]},
        {"distance": "7890", "duration": "2400", "segments": [{"metro": {"name": "2号线"}}]},
    ])
    result, routes = tool_call("transit_route", {"origin": "origin", "destination": "destination", "city": "北京"})
    assert result["isError"] is False
    assert routes["source"] == "amap"
    assert [route["distance_km"] for route in routes["routes"]] == [4.3, 7.9]
    assert [route["duration_min"] for route in routes["routes"]] == [30, 40]
    assert [route["line"] for route in routes["routes"]] == ["公交8路", "地铁2号线"]
    assert all(route["carbon_kg"] is None and route["avoided_emission_kg"] is None and
               route["status"] == "unquantified" and route["missing_fields"] for route in routes["routes"])
    params = parse_qs(urlsplit(urls[0]).query)
    assert params["origin"] == ["116.1,39.9"] and params["destination"] == ["116.2,39.9"]
    assert params["city"] == ["北京"]


def test_mcp_empty_and_incomplete_api_routes_preserve_missing_values(monkeypatch):
    mock_route(monkeypatch, [])
    assert mcp._transit_route("origin", "destination", "北京")["routes"] == []
    mock_route(monkeypatch, [{"segments": []}])
    route = mcp._transit_route("origin", "destination", "北京")["routes"][0]
    assert route["distance_km"] is None and route["duration_min"] is None
    assert route["carbon_kg"] is None


def test_mcp_missing_city_does_not_lookup_or_fabricate_default_route(monkeypatch):
    monkeypatch.setattr(mcp, "_geocode", lambda *_: pytest.fail("city is required before geocoding"))
    result, data = tool_call("transit_route", {"origin": "origin", "destination": "destination"})
    assert result["isError"] is True and "city" in data["error"]
    assert "routes" not in data


def test_recommendations_keep_actions_without_fixed_carbon_savings():
    engine = PersonalizedRecommendationEngine()
    actions = [action for category in engine.ACTION_LIBRARY.values() for difficulty in category.values() for action in difficulty]
    assert len(actions) == 28
    assert all(action["carbon_saving"] == UNQUANTIFIED_CARBON_NOTE for action in actions)
    recommendations = engine.generate_recommendations({"user_id": "isolated-user"}, count=3)
    assert len(recommendations) == 3
    assert all(rec.estimated_carbon_saving == UNQUANTIFIED_CARBON_NOTE for rec in recommendations)
    assert all(rec.action in {action["action"] for action in actions} for rec in recommendations)
    assert all(rec.examples and rec.reason for rec in recommendations)


def test_recommendation_priority_score_is_explicitly_not_kg():
    recommendations = [Recommendation("low action", "test", "reason", "context", "easy", "low", "", []),
                       Recommendation("high action", "test", "reason", "context", "easy", "high", "", [])]
    result = PersonalizedRecommendationEngine().calculate_carbon_impact(recommendations)
    assert result["total_impact_score"] == 6
    assert result["score_unit"] == "heuristic_priority_score"
    assert result["carbon_status"] == "unquantified"
    assert result["avoided_emission_kg"] is None
    assert result["carbon_note"] == UNQUANTIFIED_CARBON_NOTE
