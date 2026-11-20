"""Browser GPS normalization and AMap services; no persistent precise location."""
from __future__ import annotations

import json
import math
import os
import re
import urllib.parse
import urllib.request
import urllib.error
import time


def _js_credentials():
    return (os.environ.get("AMAP_JS_KEY") or os.environ.get("GAODE_JS_API_KEY") or "").strip(), (
        os.environ.get("AMAP_JS_SECURITY") or os.environ.get("GAODE_JS_SECURITY_CODE") or "").strip()


def map_config(handler):
    key, security = _js_credentials()
    configured = bool(key and security and not key.startswith("__SET_ME__") and not security.startswith("__SET_ME__"))
    enabled = configured and os.environ.get("AMAP_JS_ENABLED", "true").strip().lower() not in ("0", "false", "no", "off")
    # A JS API key is a public browser credential; the security code remains on
    # the server and is injected only into the fixed AMap upstream proxy.
    handler.send_json({"ok": True, "interactive": enabled, "js_key": key if enabled else "",
                       "version": "2.0", "service_host": "/_AMapService", "init_relay": enabled,
                       "js_configured": configured,
                       "static_map_available": bool(os.environ.get("GAODE_API_KEY")),
                       "code": "OK" if enabled else "MAP_JS_DISABLED" if configured else "MAP_JS_NOT_CONFIGURED"})


def sdk_init_proxy(handler):
    """One fixed public SDK metadata resource, without client credentials/data."""
    key, security = _js_credentials()
    if not key or not security:
        handler.send_json({'ok': False, 'code': 'MAP_JS_NOT_CONFIGURED'}, status=503)
        return

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

    try:
        request = urllib.request.Request(
            'https://jsapi.amap.com/web/init?' + urllib.parse.urlencode({'key': key}),
            headers={'User-Agent': 'green-agent/2.0', 'Referer': 'https://greenagent.top/'})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        with opener.open(request, timeout=8) as response:
            data = response.read(65537)
        if len(data) > 65536:
            raise ValueError('SDK metadata too large')
        payload = json.loads(data)
        if not isinstance(payload, dict) or not all(k in payload for k in ('icon', 'tile', 'style')):
            raise ValueError('SDK metadata unavailable')
        _send_bytes(handler, json.dumps({k: payload[k] for k in ('icon','tile','style')},ensure_ascii=False).encode('utf-8'), 'application/json; charset=utf-8')
    except Exception:
        handler.send_json({'ok': False, 'code': 'MAP_INIT_UPSTREAM_UNAVAILABLE'}, status=502)


def resolve_location(handler, data):
    from utils.geolocate import normalize_browser_location
    try:
        location = normalize_browser_location(data, enrich=True).to_dict()
    except ValueError as exc:
        handler.send_json({"ok": False, "code": str(exc), "error": "位置无效或已过期，请重新获取当前位置。"}, status=400)
        return
    handler._browser_location = location
    error_code = location.get("error_code", "")
    if error_code == "COORDINATE_CONVERSION_FAILED" and location.get("city"):
        warning = "已获得坐标，地址来自免费反查（地图坐标转换暂不可用），可能略有偏差。"
    elif error_code == "REVERSE_GEOCODE_UNAVAILABLE":
        warning = "地址反查暂不可用，已保留坐标。"
    elif error_code:
        warning = "坐标转换暂不可用，请填写具体出发地点。"
    else:
        warning = ""
    handler.send_json({"ok": True, "location": location, "stored": False, "warning": warning})


def _send_bytes(handler, data, ctype):
    handler.send_response(200)
    handler.send_header("Content-Type", ctype)
    handler.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
    handler.send_header("Pragma", "no-cache")
    handler.end_headers()
    handler.wfile.write(data)


def _provider_code(data):
    try:
        code = str(json.loads(data.decode("utf-8")).get("infocode", "UPSTREAM_ERROR"))
        return code if re.fullmatch(r"[A-Z_0-9]{1,60}", code) else "UPSTREAM_ERROR"
    except (ValueError, TypeError, UnicodeError):
        return "UPSTREAM_ERROR"


def js_service_proxy(handler):
    key, security = _js_credentials()
    if not key or not security:
        handler.send_json({"ok": False, "code": "MAP_JS_NOT_CONFIGURED"}, status=503)
        return
    parsed = urllib.parse.urlsplit(handler.path)
    suffix = parsed.path.removeprefix("/_AMapService")
    if not re.fullmatch(r"/v[345]/[A-Za-z0-9/_-]{1,150}", suffix):
        handler.send_json({"ok": False, "code": "INVALID_MAP_PATH"}, status=400)
        return
    query = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    query = [(name, value) for name, value in query if name.lower() not in ("key", "jscode")]
    if any(name.lower() == "callback" and not re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$.]{0,120}", value) for name, value in query):
        handler.send_json({"ok": False, "code": "INVALID_MAP_CALLBACK"}, status=400)
        return
    query.extend([("key", key), ("jscode", security)])
    host = "https://webapi.amap.com" if suffix.startswith("/v4/map/styles") else "https://restapi.amap.com"
    # Preserve the first-party Referer for JS key domain restrictions. Never
    # forward arbitrary credentials/cookies or caller-supplied upstream hosts.
    headers = {"User-Agent": "green-agent/2.0"}
    incoming = getattr(handler, "headers", {})
    referer = incoming.get("Referer", "")
    if referer:
        ref = urllib.parse.urlsplit(referer)
        public_host = incoming.get("Host", "").split(":")[0]
        if ref.scheme in ("http", "https") and ref.hostname == public_host and not ref.username and not ref.password:
            headers["Referer"] = urllib.parse.urlunsplit((ref.scheme, ref.netloc, "/", "", ""))
    try:
        request = urllib.request.Request(host + suffix + "?" + urllib.parse.urlencode(query),
                                         headers=headers)
        from utils.amap_http import urlopen as amap_urlopen
        with amap_urlopen(request, timeout=5) as response:
            data = response.read(8 * 1024 * 1024 + 1)
            ctype = response.headers.get("Content-Type", "application/octet-stream")
        if len(data) > 8 * 1024 * 1024:
            raise ValueError("response too large")
        _send_bytes(handler, data, ctype)
    except Exception:
        handler.send_json({"ok": False, "code": "MAP_UPSTREAM_UNAVAILABLE"}, status=502)


def build_staticmap_parameters(query):
    """Return validated provider params; JS and image use the same center/zoom."""
    def one(name, default=""):
        value = query.get(name, [default])
        return value[0] if isinstance(value, list) else value
    bbox = [float(part) for part in str(one("bbox")).split(",")]
    if len(bbox) != 4 or not all(math.isfinite(part) for part in bbox):
        raise ValueError("invalid bbox")
    if not (-180 <= bbox[0] <= bbox[2] <= 180 and -85 <= bbox[1] <= bbox[3] <= 85):
        raise ValueError("invalid bbox")
    size = str(one("size", "800*500"))
    width, height = [int(part) for part in size.replace("x", "*").split("*")]
    zoom, scale = int(one("zoom", "11")), int(one("scale", "1"))
    if not (1 <= width <= 1024 and 1 <= height <= 1024 and 1 <= zoom <= 17 and scale in (1, 2)):
        raise ValueError("invalid size/zoom/scale")
    location = one("location")
    if location:
        lng, lat = map(float, str(location).split(","))
        if not (math.isfinite(lng) and math.isfinite(lat) and -180 <= lng <= 180 and -85 <= lat <= 85):
            raise ValueError("invalid center")
    else:
        lng = (bbox[0] + bbox[2]) / 2
        # AMap static images use Mercator. Use the midpoint in projected space.
        ys = [math.log(math.tan(math.pi / 4 + math.radians(v) / 2)) for v in (bbox[1], bbox[3])]
        lat = math.degrees(2 * math.atan(math.exp(sum(ys) / 2)) - math.pi / 2)
    params = {"location": f"{lng:.6f},{lat:.6f}", "size": f"{width}*{height}", "zoom": str(zoom), "scale": str(scale)}
    for field in ("markers", "paths"):
        value = str(one(field))
        if value:
            if len(value) > 18000 or not re.fullmatch(r"[0-9A-Za-z.,;:|_\-]*", value):
                raise ValueError("invalid overlays")
            if field == "markers":
                # Accept the legacy semicolon separating different marker styles.
                value = re.sub(r";(?=(?:small|mid|large),)", "|", value)
            params[field] = value
    return params


def staticmap(handler):
    """Proxy restapi.amap.com/v3/staticmap using server-only GAODE_API_KEY."""
    from utils.amap_http import urlopen as amap_urlopen
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(handler.path).query)
    try:
        params = build_staticmap_parameters(query)
    except (ValueError, TypeError, OverflowError):
        handler.send_json({"ok": False, "code": "INVALID_MAP_PARAMETERS", "error": "地图范围或尺寸无效。"}, status=400)
        return
    key = os.environ.get("GAODE_API_KEY", "").strip()
    if not key or key.startswith("__SET_ME__"):
        handler.send_json({"ok": False, "code": "MAP_REST_NOT_CONFIGURED", "error": "地图服务未配置。"}, status=503)
        return
    request = urllib.request.Request("https://restapi.amap.com/v3/staticmap?" +
                                     urllib.parse.urlencode({**params, "key": key}),
                                     headers={"User-Agent": "green-agent/2.0"})
    try:
        for attempt in range(2):
            try:
                with amap_urlopen(request, timeout=4) as response:
                    data = response.read(8 * 1024 * 1024 + 1)
                    ctype = response.headers.get("Content-Type", "").lower()
                break
            except urllib.error.HTTPError as exc:
                if attempt or exc.code not in (429, 500, 502, 503, 504):
                    raise
            except (TimeoutError, urllib.error.URLError, ConnectionError, OSError):
                if attempt:
                    raise
            time.sleep(0.1)
        if not ctype.startswith("image/") or len(data) > 8 * 1024 * 1024:
            handler.send_json({"ok": False, "code": "MAP_PROVIDER_ERROR", "provider_code": _provider_code(data),
                               "error": "地图底图暂不可用，已保留路线示意图。"}, status=502)
            return
        _send_bytes(handler, data, ctype)
    except Exception:
        handler.send_json({"ok": False, "code": "MAP_UPSTREAM_UNAVAILABLE",
                           "error": "地图底图暂不可用，已保留路线示意图。"}, status=502)


def register_map_routes(registry):
    registry.add_route("GET", "/api/map/config", map_config, auth_required=False, description="地图浏览器配置")
    registry.add_route("GET", "/api/map/sdk-init", sdk_init_proxy, auth_required=False, description="固定高德SDK初始化配置中转")
    registry.add_route("POST", "/api/location/resolve", resolve_location, auth_required=False, description="用户主动GPS坐标转换及地址反查")
    registry.add_route("GET", "^/_AMapService/", js_service_proxy, auth_required=False, description="高德JS安全密钥服务端代理")
