"""Synthetic regression atoms derived from travel failures; no external calls."""
from concurrent.futures import ThreadPoolExecutor
import threading
import urllib.parse

import pytest

from agent.intent import IntentRecognizer
from agent.routing import Router
from agent.tools.extended import TravelPlanningTool
from agent.travel.request import parse_travel_request


@pytest.mark.parametrize("text,city,days", [
    ("长沙2日游路线推荐", "长沙", 2),
    ("从北京南站坐高铁到长沙南站，到达后推荐2日游路线", "长沙", 2),
    ("我人在北京，打算去长沙南站，到达长沙后推荐两日游", "长沙", 2),
])
def test_remote_itinerary_does_not_require_navigation(text, city, days, monkeypatch):
    monkeypatch.setenv("UNDERSTANDING_MODE", "rules")
    monkeypatch.setenv("JEV_ROUTING_MODE", "off")
    request = parse_travel_request(text)
    assert (request.kind, request.city, request.days) == ("itinerary", city, days)
    assert request.origin_kind != "current"
    demand = Router(IntentRecognizer()).understand(text)
    assert (demand.domain, demand.act, demand.intent) == ("travel", "plan", "travel_planning")


@pytest.mark.parametrize("text,origin,destination,city", [
    ("人在北京，规划从长沙南站到橘子洲的绿色出行路线", "长沙南站", "橘子洲", None),
    ("从北京南站坐高铁到长沙南站怎么走", "北京南站", "长沙南站", None),
    ("在长沙，从火车站到橘子洲怎么走", "火车站", "橘子洲", "长沙"),
    ("帮我规划从长沙南站到酒店的旅行路线", "长沙南站", "酒店", None),
])
def test_exact_endpoints_stay_route(text, origin, destination, city):
    request = parse_travel_request(text)
    assert (request.kind, request.origin, request.destination, request.city) == ("route", origin, destination, city)


def geocode(location, city, code):
    return {"location": location, "city": city, "citycode": code}


def make_provider(monkeypatch, geocodes):
    """Each returned geometry belongs only to this local synthetic provider."""
    tool = TravelPlanningTool()
    requests = []
    monkeypatch.setenv("GAODE_API_KEY", "synthetic-key")
    monkeypatch.setattr(tool, "_fetch_weather_at", lambda *a: None)

    def read(url):
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
        requests.append((url, query))
        if "geocode/geo" in url:
            address = query["address"][0]
            city = query.get("city", [None])[0]
            place = geocodes.get((address, city))
            return {"status": "1", "geocodes": [place] if place else []}
        if "transit/integrated" in url:
            return {"status": "1", "route": {"transits": [{
                "duration": "1800", "distance": "10000", "cost": "4", "segments": [],
            }]}}
        if "bicycling" in url:
            return {"errcode": 1, "data": {}}
        return {"status": "1", "route": {"paths": []}}

    monkeypatch.setattr(tool, "_read_json", read)
    return tool, requests


def transit_request(requests):
    return next(q for url, q in requests if "transit/integrated" in url)


def test_beijing_user_can_plan_remote_city_without_gps_relocation(monkeypatch):
    places = {
        ("长沙南站", None): geocode("113.07,28.15", "长沙市", "0731"),
        ("橘子洲", None): geocode("112.96,28.19", "长沙市", "0731"),
        # A shorter, unrelated local match must never replace a named remote city.
        ("长沙南站", "北京"): geocode("116.39,39.90", "北京市", "010"),
        ("橘子洲", "北京"): geocode("116.40,39.91", "北京市", "010"),
    }
    tool, requests = make_provider(monkeypatch, places)
    result = tool.execute(origin="长沙南站", destination="橘子洲", city="北京",
                          location={"lng": 116.39, "lat": 39.90}, mode="transit")
    assert result.success, result.error
    assert result.data["origin_coord"] == {"lng": 113.07, "lat": 28.15}
    assert result.data["destination_coord"] == {"lng": 112.96, "lat": 28.19}
    assert transit_request(requests)["city"] == ["0731"]
    assert ("橘子洲", "北京") not in [(q["address"][0], q.get("city", [None])[0])
                                          for u, q in requests if "geocode/geo" in u]
    assert result.data["origin_city"] == "长沙市"
    assert result.data["destination_city"] == "长沙市"


def test_explicit_cross_city_preserves_endpoints_and_supplies_cityd(monkeypatch):
    places = {
        ("北京南站", None): geocode("116.38,39.86", "北京市", "010"),
        ("长沙南站", None): geocode("113.07,28.15", "长沙市", "0731"),
        ("长沙南站", "北京"): geocode("116.40,39.90", "北京市", "010"),
    }
    tool, requests = make_provider(monkeypatch, places)
    result = tool.execute(origin="北京南站", destination="长沙南站", city="北京", mode="transit")
    assert result.success, result.error
    query = transit_request(requests)
    assert query["destination"] == ["113.07,28.15"]
    assert (query["city"], query["cityd"]) == (["010"], ["0731"])


def test_unqualified_destination_uses_remote_origin_city(monkeypatch):
    places = {
        ("长沙南站", None): geocode("113.07,28.15", "长沙市", "0731"),
        ("国贸", None): geocode("116.46,39.91", "北京市", "010"),
        ("国贸", "长沙市"): geocode("112.98,28.18", "长沙市", "0731"),
    }
    tool, requests = make_provider(monkeypatch, places)
    result = tool.execute(origin="长沙南站", destination="国贸", city="北京", mode="transit")
    assert result.success, result.error
    assert transit_request(requests)["destination"] == ["112.98,28.18"]
    assert transit_request(requests)["city"] == ["0731"]


def test_remote_destination_does_not_move_local_departure_to_that_city(monkeypatch):
    places = {
        ("国贸", None): geocode("116.46,39.91", "北京市", "010"),
        ("国贸", "长沙市"): geocode("112.98,28.18", "长沙市", "0731"),
        ("长沙南站", None): geocode("113.07,28.15", "长沙市", "0731"),
    }
    tool, requests = make_provider(monkeypatch, places)
    result = tool.execute(origin="国贸", destination="长沙南站", city="北京", mode="transit")
    assert result.success, result.error
    query = transit_request(requests)
    assert (query["origin"], query["city"], query["cityd"]) == (["116.46,39.91"], ["010"], ["0731"])


def test_local_ambiguous_destination_is_scoped_without_distance_heuristic(monkeypatch):
    places = {
        ("北京西站", None): geocode("116.32,39.89", "北京市", "010"),
        ("国贸", None): geocode("87.62,43.83", "乌鲁木齐市", "0991"),
        ("国贸", "北京市"): geocode("116.46,39.91", "北京市", "010"),
    }
    tool, requests = make_provider(monkeypatch, places)
    result = tool.execute(origin="北京西站", destination="国贸", city="北京", mode="transit")
    assert result.success, result.error
    assert transit_request(requests)["destination"] == ["116.46,39.91"]


@pytest.mark.parametrize("invalid", ["nan,28", "181,28", "113,91", "113", None])
def test_bad_geocode_never_reaches_route_api(monkeypatch, invalid):
    tool, requests = make_provider(monkeypatch, {
        ("长沙南站", None): geocode(invalid, "长沙市", "0731"),
        ("橘子洲", None): geocode("112.96,28.19", "长沙市", "0731"),
    })
    result = tool.execute(origin="长沙南站", destination="橘子洲", city="北京")
    assert not result.success and result.data["routes"] == []
    assert not any("direction/" in u for u, _ in requests)


def test_shared_tool_provider_error_state_is_request_local(monkeypatch):
    monkeypatch.setenv("GAODE_API_KEY", "synthetic-key")
    tool = TravelPlanningTool()
    entered = threading.Event()
    overwritten = threading.Event()

    def read(url):
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
        address = query["address"][0]
        if address == "限流起点":
            if "city" not in query:
                return {"status": "0", "info": "CUQPS_HAS_EXCEEDED_THE_LIMIT"}
            entered.set()
            assert overwritten.wait(5)
        elif address == "无结果起点":
            assert entered.wait(5)
            overwritten.set()
        return {"status": "1", "geocodes": []}

    monkeypatch.setattr(tool, "_read_json", read)
    def run(origin):
        return tool.execute(origin=origin, destination="无结果终点", city="北京")
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(run, ["限流起点", "无结果起点"]))
    assert [r.data["code"] for r in results] == ["ROUTE_PROVIDER_RATE_LIMITED", "ROUTE_UNAVAILABLE"]


@pytest.mark.parametrize("kwargs", [
    {"origin": " ", "destination": "长沙南站"},
    {"origin": 12, "destination": "长沙南站"},
    {"origin": "北京南站", "destination": {"name": "长沙南站"}},
    {"origin": "北京南站", "destination": "长沙南站", "mode": "aircraft"},
])
def test_invalid_tool_inputs_are_explained_without_external_calls(monkeypatch, kwargs):
    tool = TravelPlanningTool()
    monkeypatch.setattr(tool, "_gaode_route", lambda *a, **k: pytest.fail("bad input must not query provider"))
    result = tool.execute(**kwargs)
    assert not result.success and result.error and result.data["routes"] == []
    assert result.data["code"] == "INVALID_TRAVEL_REQUEST"


def test_railway_segment_keeps_provider_steps_without_fabricating_carbon(monkeypatch):
    tool, _ = make_provider(monkeypatch, {})
    monkeypatch.setattr(tool, "_gaode_geocode", lambda address, *a, **k:
        geocode("116.38,39.86", "北京市", "010") if address == "北京南站" else
        geocode("113.07,28.15", "长沙市", "0731"))
    monkeypatch.setattr(tool, "_read_json", lambda url:
        {"status": "1", "route": {"transits": [{"distance": "1500000", "duration": "21600", "cost": [],
          "segments": [{"railway": {"name": "提供方测试铁路段", "trip": "合成车次", "departure_stop": {"name": "北京南站"},
                      "arrival_stop": {"name": "长沙南站"}}}]}]}} if "transit/" in url else
        {"status": "1", "route": {"paths": []}})
    result = tool.execute(origin="北京南站", destination="长沙南站", city="北京", mode="transit")
    assert result.success, result.error
    route = result.data["routes"][0]
    assert route["includes_railway"] is True
    assert "提供方测试铁路段" in route["line"]
    assert any("北京南站" in step and "长沙南站" in step for step in route["steps"])
    assert route["carbon_kg"] is None and route["cost_yuan"] is None


@pytest.mark.parametrize("bad_transit", [
    {"duration": "nan", "distance": "1000", "segments": []},
    {"duration": "-1", "distance": "1000", "segments": []},
    {"duration": [], "distance": "1000", "segments": []},
    {"duration": "600", "distance": "1000", "segments": [None]},
    {"duration": "600", "distance": "1000", "segments": [{"metro": {"type": "地铁"}}]},
    {"duration": "600", "distance": "1000", "segments": [{"walking": {"steps": [{"distance": "bad"}]}}]},
])
def test_bad_transit_does_not_drop_available_driving_route(monkeypatch, bad_transit):
    tool, _ = make_provider(monkeypatch, {})
    monkeypatch.setattr(tool, "_gaode_geocode", lambda *a, **k: geocode("116.38,39.86", "北京市", "010"))
    def read(url):
        if "transit/" in url:
            return {"status": "1", "route": {"transits": [bad_transit]}}
        if "direction/driving" in url:
            return {"status": "1", "route": {"paths": [{"distance": "1000", "duration": "600", "steps": []}]}}
        return {"status": "1", "route": {"paths": []}}
    monkeypatch.setattr(tool, "_read_json", read)
    result = tool.execute(origin="北京南站", destination="北京西站", city="北京")
    assert result.success, result.error
    assert [r["type"] for r in result.data["routes"]] == ["自驾"]


@pytest.mark.parametrize("text,mode", [
    ("从西单到国贸，只坐公交", "transit"),
    ("从西单到国贸，仅限步行", "walking"),
    ("从西单到国贸，只骑车", "cycling"),
    ("从西单到国贸，仅考虑自驾", "driving"),
    ("只乘坐公交和地铁，从西单到国贸怎么走", "transit"),
    ("从西单到国贸，只能步行", "walking"),
    ("从西单到国贸，只想骑自行车", "cycling"),
    ("从西单到国贸，我只坐公交，不开车", "transit"),
    ("从西单到国贸，不开车只骑行", "cycling"),
    ("从西单到国贸，只坐公交或者自驾比较", "all"),
    ("从西单到国贸，仅步行或骑行", "all"),
    ("从西单到国贸，只坐公交，看看骑行如何", "all"),
    ("从西单到国贸，不只坐公交", "all"),
    ("从西单到国贸，不仅坐公交", "all"),
    ("从西单到国贸，不要只坐公交", "all"),
    ("从西单到国贸，不一定只坐公交", "all"),
    ("从西单到国贸，只要坐公交就能到", "all"),
    ("从西单到国贸，不坐公交", "all"),
    ("从西单到国贸，公交和自驾哪个更低碳", "all"),
    ("从西单到国贸怎么走", "all"),
])
def test_explicit_single_mode_request_is_retained(text, mode):
    assert parse_travel_request(text).mode == mode


@pytest.mark.parametrize("text", ["从西单到国贸只坐公交", "从西单到国贸仅限步行怎么走",
    "从西单到国贸不只坐公交", "从西单到国贸不要只坐公交", "从西单到国贸只要坐公交就能到"])
def test_mode_suffix_is_not_part_of_destination(text):
    assert parse_travel_request(text).destination == "国贸"


@pytest.mark.parametrize("mode,driving_available,expected", [
    ("transit", False, "ROUTE_PROVIDER_RATE_LIMITED"),
    ("transit", True, "ROUTE_PROVIDER_RATE_LIMITED"),
    ("all", True, None),
])
def test_empty_routes_preserve_transit_provider_rate_limit(monkeypatch, mode, driving_available, expected):
    monkeypatch.setenv("GAODE_API_KEY", "synthetic-key")
    tool = TravelPlanningTool()
    monkeypatch.setattr(tool, "_gaode_geocode", lambda *a, **k: geocode("116.38,39.86", "北京市", "010"))
    monkeypatch.setattr(tool, "_fetch_weather_at", lambda *a: None)
    def provider(url):
        if "transit/" in url:
            return {"status": "0", "info": "CUQPS_HAS_EXCEEDED_THE_LIMIT"}
        paths = [{"distance": "1000", "duration": "300", "steps": []}] if driving_available and "direction/driving" in url else []
        return {"status": "1", "route": {"paths": paths}}
    monkeypatch.setattr(tool, "_read_json", provider)
    result = tool.execute(origin="北京西站", destination="国贸", city="北京", mode=mode)
    if expected is None:
        assert result.success and [r["type"] for r in result.data["routes"]] == ["自驾"]
    else:
        assert not result.success and result.data["routes"] == []
        assert result.data["code"] == expected
        assert "调用限制" in result.error
