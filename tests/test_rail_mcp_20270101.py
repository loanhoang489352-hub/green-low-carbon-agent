"""Synthetic, offline tests. Only the optional manual smoke test contacts 12306."""
from copy import deepcopy
from datetime import datetime, timedelta
import hashlib
import json
import sys
from types import SimpleNamespace as NS

import pytest

from agent.domain_execution import DomainInvocation
from agent.run_context import RunContext, activate_run
from agent.travel.handler import ItineraryHandler, ItineraryWork
from agent.travel.rail_tickets import (BEIJING, RAIL_TOOL, normalize_result, render_quote,
                                       requested_ticket_args, ticket_arguments)
from agent.travel.request import parse_travel_request
from agent.turn_runtime import invoke, runtime
from mcp import MCPClient, MCPClientConfig
from scripts import mcp_rail_server as rail


DAY = (datetime.now(BEIJING).date() + timedelta(days=3)).isoformat()
ARGS = dict(origin="北京南站", destination="南京", travel_date=DAY)
ROW = dict(start_train_code="G9999", from_station="北京南", to_station="南京南",
           start_date=DAY, arrive_date=DAY, start_time="09:00", arrive_time="13:30",
           lishi="04:30", prices=[dict(seat_name="二等座", seat_type_code="O", price=321.5, num="3")])
ROUTES = [{"distance_km": 1250, "journey_legs": [
    dict(mode="rail", line="G9999次", boarding_stop="北京南站", arrival_stop="南京南站", distance_km=1000),
    dict(mode="taxi", distance_km=250),
]}]


def test_minimal_stdio_discovery_without_site_packages():
    assert hashlib.sha256(rail.BUNDLE.read_bytes()).hexdigest() == rail.BUNDLE_SHA256
    client = MCPClient(MCPClientConfig(name="rail_server", command=sys.executable,
                                       args=["-S", rail.__file__], request_timeout_s=3))
    try:
        assert client.connect()
        assert [t.name for t in client.list_tools()] == ["rail_tickets"]
        assert not client.call_tool("buy", ARGS)["success"]
        assert not client.call_tool("rail_tickets", dict(ARGS, api_key="forbidden"))["success"]
        result = client.call_tool("rail_tickets", dict(ARGS, travel_date="2000-01-01"))
        assert json.loads(result["content"]["content"][0]["text"])["status"] == "invalid_input"
    finally:
        client.disconnect()


@pytest.mark.parametrize("bad", [
    {"origin": "当前位置"}, {"origin": "北京市某小区"}, {"destination": "10,20"},
    {"origin": "南京站"}, {"origin": None}, {"travel_date": "2026-02-29"},
    {"travel_date": "昨天"}, {"user_id": "fake"}, {"url": "http://localhost/"},
])
def test_invalid_or_private_input_never_calls_network(monkeypatch, bad):
    monkeypatch.setattr(rail, "fetch", lambda _: pytest.fail("must not call upstream"))
    assert rail.query({**ARGS, **bad})["status"] == "invalid_input"


def test_exact_stations_and_sensitive_errors(monkeypatch):
    sent = []

    def fetch(params):
        sent.append(params)
        raise ConnectionError("cookie session ID")
    monkeypatch.setattr(rail, "fetch", fetch)
    result = rail.query(ARGS)
    assert result["status"] == "unavailable" and "cookie" not in str(result)
    assert sent[0]["fromScope"] == "exact" and sent[0]["fromStation"] == "北京南"
    assert sent[0]["toScope"] == "auto" and sent[0]["toStation"] == "南京"
    assert sent[0]["format"] == "json" and sent[0]["trainFilterFlags"] == "GD"


def test_ticket_boundary_and_same_train_carbon(monkeypatch):
    args = ticket_arguments(ARGS)
    rows = [dict(ROW, start_train_code="G111", from_station="北京西"),
            dict(ROW, arrive_time="12:00"), dict(ROW, start_train_code="K9123"), ROW]
    result = normalize_result(rows, args)
    assert len(result["trains"]) == 1
    train = result["trains"][0]
    assert train["duration_min"] == 270
    assert train["second_class_cny"] == 321.5 and train["second_class_availability"] == "余3张"
    assert result["reference_only"]["version"] == "ccg2022-f1-r2"
    reply = NS(success=True, data={"text": json.dumps(result)})
    text = render_quote(reply, ARGS, ROUTES)
    assert "26 kg CO₂e/人" in text and "32.5 kg" not in text
    for delta in ({"line": "G999"}, {"arrival_stop": "南京站"}, {"distance_km": float("nan")}):
        routes = deepcopy(ROUTES)
        routes[0]["journey_legs"][0].update(delta)
        assert "里程待核对" in render_quote(reply, ARGS, routes)
    conflict = deepcopy(ROUTES)
    conflict[0]["journey_legs"][0]["distance_km"] = 1111
    assert "里程待核对" in render_quote(reply, ARGS, ROUTES + conflict)


@pytest.mark.parametrize("prices", [
    [dict(seat_name="一等座", seat_type_code="M", price=391, num="有")],
    [dict(seat_name="二等卧", seat_type_code="J", price=412, num="有")],
    [dict(seat_name="二等座", seat_type_code="O", price=None, num="--")],
    [dict(seat_name="二等座", seat_type_code="O", price=float("nan"), num="--")],
    [],
])
def test_missing_fares_are_not_free(prices):
    data = normalize_result([dict(ROW, prices=prices)], ticket_arguments(ARGS))
    assert data["trains"][0]["second_class_cny"] is None
    assert data["trains"][0]["second_class_availability"] == "未核实"


@pytest.mark.parametrize("message", ["从北京出发去南京旅游", "不要查12306", "不用查高铁票",
                                      "只讨论高铁票价", "别联网查12306", "不要看余票"])
def test_no_implicit_requests(message):
    assert requested_ticket_args(message, "北京", "南京", DAY) is None


def test_explicit_itinerary_quote_goes_through_budgeted_mcp(monkeypatch):
    calls = []
    message = "从北京南站到南京旅游两天，请查12306余票"
    request = parse_travel_request(message)
    work = ItineraryWork(DomainInvocation("test", "demo", message), request,
                         model={"trip_date": DAY}, journey={"arrival_plan": {"routes": deepcopy(ROUTES)}})
    handler = ItineraryHandler(NS(), request)

    def execute(**kwargs):
        calls.append(kwargs)
        data = normalize_result([ROW], ticket_arguments(kwargs))
        return NS(success=True, data={"text": json.dumps(data)})

    monkeypatch.setattr("agent.tools.registry.get_tool",
                        lambda name: NS(execute=execute) if name == RAIL_TOOL else None)
    with activate_run(RunContext("test", "demo")):
        text = invoke("domain.execute", handler._requested_rail_quote, work)
        assert runtime().events[-1]["action"] == "travel.arrival"
    assert calls == [ARGS] and "G9999" in text and "321.5 元" in text
    assert work.journey == {"arrival_plan": {"routes": ROUTES}}
    work.journey["arrival_plan"]["origin_kind"] = "current"
    assert handler._requested_rail_quote(work) == "" and calls == [ARGS]
