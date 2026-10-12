"""GPS contracts and AMap failures are exercised without user GPS or live DBs."""
import io
import json
import time
import threading
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

import pytest

from agent.tools.extended import TravelPlanningTool
from server.router import RouterRegistry
from server.routers import maps
from utils import geolocate


def gps(**changes):
    return {"lat": 39.9, "lng": 116.4, "source": "browser", "coordinate_system": "gcj02",
            "accuracy_m": 15, "acquired_at": time.time() * 1000, **changes}


def test_gps_converts_once_and_resolves_district(monkeypatch):
    calls = []
    def provider(endpoint, params):
        calls.append((endpoint, params))
        if "convert" in endpoint:
            assert params["coordsys"] == "gps"
            return {"status": "1", "locations": "116.4062,39.9014"}
        assert params["location"] == "116.406200,39.901400"
        return {"status": "1", "regeocode": {"formatted_address": "北京市东城区某街道",
                  "addressComponent": {"city": [], "province": "北京市", "country": "中国"}}}
    monkeypatch.setattr(geolocate, "_amap_json", provider)
    result = geolocate.normalize_browser_location(gps(coordinate_system="wgs84"), enrich=True).to_dict()
    assert result["coordinate_system"] == "gcj02"
    assert result["city"] == "北京市" and result["detail"].endswith("某街道")
    assert result["accuracy_m"] == 15 and result["precision"] == "exact"
    assert geolocate.can_route_current_location(result)
    assert len(calls) == 2
    geolocate.normalize_browser_location(result)
    assert len(calls) == 2, "Normalized GCJ02 must never be shifted a second time"


def test_conversion_failure_never_claims_amap_ready(monkeypatch):
    monkeypatch.setattr(geolocate, "_amap_json", lambda *args: {"status": "0", "infocode": "10001"})
    result = geolocate.normalize_browser_location(gps(coordinate_system="wgs84"), enrich=True).to_dict()
    assert result["coordinate_system"] == "wgs84"
    assert result["error_code"] == "COORDINATE_CONVERSION_FAILED"
    assert not geolocate.can_route_current_location(result)


@pytest.mark.parametrize("changes", [{"lat": float("nan")}, {"lng": 190}, {"accuracy_m": -1},
    {"accuracy_m": float("inf")}, {"acquired_at": time.time() * 1000 - 660000}, {"coordinate_system": "unknown"}])
def test_invalid_or_stale_gps_rejected(changes):
    with pytest.raises(ValueError):
        geolocate.normalize_browser_location(gps(**changes))


@pytest.mark.parametrize("source", ["default", "profile", "amap_ip", "ip_api", "ipapi_co"])
def test_city_centroid_never_becomes_current_origin(monkeypatch, source):
    tool = TravelPlanningTool()
    monkeypatch.setattr(tool, "_gaode_route", lambda *a, **k: pytest.fail("must not query route for city centroid"))
    result = tool.execute(origin="当前位置", destination="国贸", location=gps(source=source))
    assert not result.success
    assert result.data["code"] == "PRECISE_LOCATION_REQUIRED" and result.data["routes"] == []


def test_home_is_not_synonym_for_current_gps():
    result = TravelPlanningTool().execute(origin="我家", destination="国贸", location=gps())
    assert not result.success and result.data["code"] == "HOME_ADDRESS_REQUIRED"


def test_shared_travel_tool_keeps_concurrent_user_locations_separate(monkeypatch):
    monkeypatch.setenv("GAODE_API_KEY", "test-provider-key")
    tool = TravelPlanningTool()
    gate = threading.Barrier(2)
    route = tool._gaode_route
    def concurrent_route(*args, **kwargs):
        # Both execute() calls reach the route API before either one can read
        # its origin, reproducing the old singleton _user_location overwrite.
        gate.wait(timeout=5)
        return route(*args, **kwargs)
    monkeypatch.setattr(tool, "_gaode_route", concurrent_route)
    monkeypatch.setattr(tool, "_gaode_geocode", lambda *a, **kw: "116.45,39.92")
    monkeypatch.setattr(tool, "_fetch_weather_at", lambda *a: None)
    def provider(url):
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
        if "transit" in url: return {"status": "1", "route": {"transits": []}}
        origin, destination = query["origin"][0], query["destination"][0]
        path = {"distance": "200", "duration": "180", "steps": [
            {"instruction": "测试真实提供方路径", "polyline": origin + ";" + destination}]}
        if "bicycling" in url: return {"errcode": 0, "data": {"paths": [path]}}
        return {"status": "1", "route": {"paths": [path]}}
    monkeypatch.setattr(tool, "_read_json", provider)
    places = [gps(lng=116.40), gps(lng=116.41)]
    def request(place):
        return tool.execute(origin="当前位置", destination="国贸", location=place, mode="walking", city="北京")
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(request, places))
    assert all(result.success for result in results)
    assert [result.data["origin_coord"]["lng"] for result in results] == [116.40, 116.41]
    assert not hasattr(tool, "_user_location"), "Precise GPS must not linger on the shared tool instance"


def test_coarse_browser_accuracy_and_bad_timestamp_cannot_route():
    assert not geolocate.can_route_current_location(gps(accuracy_m=2000))
    assert not geolocate.can_route_current_location(gps(acquired_at="invalid"))


class Handler:
    def __init__(self, path="/"):
        self.path = path
        self.wfile = io.BytesIO()
        self.headers_sent = {}
    def send_json(self, data, status=200):
        self.payload, self.status = data, status
    def send_response(self, status): self.status = status
    def send_header(self, name, value): self.headers_sent[name] = value
    def end_headers(self): pass


class Response:
    def __init__(self, data, ctype): self.data, self.headers = data, {"Content-Type": ctype}
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def read(self, size): return self.data[:size]


def test_staticmap_json_provider_error_cannot_be_mistaken_for_image(monkeypatch):
    monkeypatch.setenv("GAODE_API_KEY", "server-test-key")
    monkeypatch.setattr(maps.urllib.request, "urlopen", lambda *a, **kw: Response(
        json.dumps({"status": "0", "infocode": "10009", "info": "USERKEY_PLAT_NOMATCH"}).encode(), "application/json"))
    handler = Handler("/api/staticmap?bbox=116.3,39.8,116.6,40.1&zoom=11")
    maps.staticmap(handler)
    assert handler.status == 502
    assert handler.payload["provider_code"] == "10009"
    assert "server-test-key" not in json.dumps(handler.payload)


def test_staticmap_image_no_store_and_matching_center(monkeypatch):
    monkeypatch.setenv("GAODE_API_KEY", "server-test-key")
    seen = []
    def provider(request, **kwargs):
        seen.append(urllib.parse.parse_qs(urllib.parse.urlsplit(request.full_url).query))
        return Response(b"image fixture", "image/png")
    monkeypatch.setattr(maps.urllib.request, "urlopen", provider)
    handler = Handler("/api/staticmap?bbox=116.3,39.8,116.6,40.1&location=116.4,39.95&zoom=11&size=800*500")
    maps.staticmap(handler)
    assert handler.status == 200 and handler.wfile.getvalue() == b"image fixture"
    assert seen[0]["location"] == ["116.400000,39.950000"]
    assert "no-store" in handler.headers_sent["Cache-Control"]


@pytest.mark.parametrize("query", ["bbox=nan,0,1,1", "bbox=2,2,1,1", "bbox=0,0,1,1&zoom=18",
                                   "bbox=0,0,1,1&size=2000*500", "bbox=0,0,1,1&location=181,5"])
def test_staticmap_invalid_geometry_rejected_before_request(query):
    handler = Handler("/api/staticmap?" + query)
    maps.staticmap(handler)
    assert handler.status == 400


def test_js_security_is_never_returned_in_browser_config(monkeypatch):
    monkeypatch.setenv("AMAP_JS_KEY", "public-js-test-key")
    monkeypatch.setenv("AMAP_JS_SECURITY", "private-js-test-security")
    handler = Handler()
    maps.map_config(handler)
    assert handler.payload["interactive"] is True
    assert handler.payload["service_host"] == "/_AMapService"
    assert "private-js-test-security" not in json.dumps(handler.payload)


def test_map_routes_and_location_response_do_not_promise_persistent_gps(monkeypatch):
    registry = RouterRegistry()
    maps.register_map_routes(registry)
    assert registry.find("GET", "/api/map/config")
    assert registry.find("POST", "/api/location/resolve")
    monkeypatch.setattr(geolocate, "_amap_json", lambda *a: {"status": "0"})
    handler = Handler()
    maps.resolve_location(handler, gps())
    assert handler.payload["ok"] is True and handler.payload["stored"] is False
    assert handler.payload["location"]["accuracy_m"] == 15


def test_js_proxy_forces_configured_credentials_and_keeps_jsonp(monkeypatch):
    monkeypatch.setenv("AMAP_JS_KEY", "configured-key")
    monkeypatch.setenv("AMAP_JS_SECURITY", "configured-security")
    seen = []
    def provider(request, **kwargs):
        seen.append(request.full_url)
        return Response(b"callback({})", "text/javascript")
    monkeypatch.setattr(maps.urllib.request, "urlopen", provider)
    handler = Handler("/_AMapService/v3/geocode/regeo?key=other&jscode=other&callback=AMap.callback")
    maps.js_service_proxy(handler)
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(seen[0]).query)
    assert query["key"] == ["configured-key"] and query["jscode"] == ["configured-security"]
    assert query["callback"] == ["AMap.callback"]
    assert handler.status == 200
