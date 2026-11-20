"""Travel request parsing uses synthetic places; no geolocation or map API."""
import pytest

from agent.travel.request import parse_travel_request
from agent.intent import IntentRecognizer
from agent.routing import Router


@pytest.mark.parametrize("text,city,days", [
    ("长沙三日游路线推荐", "长沙", 3),
    ("从武汉，坐高铁到长沙南站，到达长沙后，推荐三日游路线。", "长沙", 3),
    ("帮我安排在成都玩3天的行程", "成都", 3),
    ("去杭州旅行，安排两天", "杭州", 2),
    ("到达南京后，安排周末游览", "南京", None),
])
def test_itinerary_is_distinct_from_navigation(text, city, days, monkeypatch):
    request = parse_travel_request(text)
    assert (request.kind, request.city, request.days) == ("itinerary", city, days)
    assert request.origin_kind != "current"
    monkeypatch.setenv("UNDERSTANDING_MODE", "rules")
    monkeypatch.setenv("JEV_ROUTING_MODE", "off")
    demand = Router(IntentRecognizer()).understand(text)
    assert (demand.domain, demand.intent) == ("travel", "travel_planning")


@pytest.mark.parametrize("text,origin,destination,kind", [
    ("从武汉站到长沙南站怎么走", "武汉站", "长沙南站", "place"),
    ("从武汉站，坐高铁到长沙南站，怎么走", "武汉站", "长沙南站", "place"),
    ("从北京交通大学南门到西单大悦城，坐公交怎么走？", "北京交通大学南门", "西单大悦城", "place"),
    ("从家到公司怎么走", "家", "公司", "home"),
    ("从我家到公司坐地铁", "我家", "公司", "home"),
    ("从当前位置到国贸怎么走", "当前位置", "国贸", "current"),
    ("从这里到机场导航", "这里", "机场", "current"),
    ("北京西站到首都机场怎么走", "北京西站", "首都机场", "place"),
    ("明天去国贸怎么走", None, "国贸", "missing"),
    ("到北京南站怎么走", None, "北京南站", "missing"),
])
def test_route_preserves_places_and_does_not_guess_current(text, origin, destination, kind):
    request = parse_travel_request(text)
    assert request.kind == "route"
    assert (request.origin, request.destination, request.origin_kind) == (origin, destination, kind)


@pytest.mark.parametrize("text", ["今天好累", "请解释什么是绿色低碳", "明天再说", "到时候再问我"])
def test_ordinary_text_is_not_navigation(text):
    assert parse_travel_request(text).kind == "unknown"


def test_itinerary_without_city_stays_advice_and_does_not_invent_origin():
    request = parse_travel_request("请安排三日游路线，先给个行程骨架")
    assert request.kind == "itinerary" and request.days == 3
    assert request.city is None and request.origin_kind == "missing"
