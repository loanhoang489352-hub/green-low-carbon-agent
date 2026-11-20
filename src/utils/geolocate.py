"""
P6.S.22 + 方案A: 地理位置定位 — Server 端 IP 反查(主路径高德 + 双备)

提供 3 层 fallback(上游选择):
  1. 浏览器 navigator.geolocation(前端)
  2. 用户画像 default city(已有,本模块读 profile.region)
  3. Server 端 IP 反查(本模块,多源 fallback)

外部 API(多源 fallback,按优先级):
  1. **主路径**: 高德 IP 定位 `https://restapi.amap.com/v3/ip` — 国内最稳,需 key(已配 GAODE_API_KEY)
  2. **备路径 1**: ipapi.co `https://ipapi.co/{ip}/json/` — HTTPS 备用,海外也能查
  3. **备路径 2**: ip-api.com `http://ip-api.com/json/{ip}` — HTTP,45 req/min,仅兜底
  4. 全部失败 → 默认北京(兜底,让出行规划有 origin)
"""

from __future__ import annotations

import json
import logging
import math
import os
import threading
import time
from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

import urllib.request
import urllib.parse
import urllib.error

_logger = logging.getLogger(__name__)

# 简单进程内缓存(IP -> GeoInfo),避免每次请求都打外部
_CACHE: Dict[str, Tuple[float, "GeoInfo"]] = {}
_CACHE_TTL = 3600  # 1 小时
_LOCK = threading.Lock()


@dataclass
class GeoInfo:
    """P6.S.22: 定位结果"""

    city: str = ""  # 城市
    region: str = ""  # 省份
    country: str = ""  # 国家
    lat: float = 0.0  # 纬度
    lng: float = 0.0  # 经度
    ip: str = ""  # 来源 IP
    source: str = "unknown"  # "ip_api" / "profile" / "browser" / "default"
    detail: str = ""  # 反向地理编码的具体位置(如"海淀区中关村大街"),浏览器定位时最细
    cached: bool = False  # 是否来自缓存
    coordinate_system: str = "gcj02"
    accuracy_m: Optional[float] = None
    acquired_at: Optional[float] = None  # 浏览器时间戳，毫秒
    precision: str = "city"  # exact/approximate/city/unavailable
    error_code: str = ""
    provider_code: str = ""  # Safe diagnostic only; never an upstream URL/key.

    def to_dict(self) -> Dict[str, Any]:
        return {
            "city": self.city,
            "region": self.region,
            "country": self.country,
            "lat": self.lat,
            "lng": self.lng,
            "ip": self.ip,
            "source": self.source,
            "detail": self.detail,
            "cached": self.cached,
            "coordinate_system": self.coordinate_system,
            "accuracy_m": self.accuracy_m,
            "acquired_at": self.acquired_at,
            "precision": self.precision,
            "error_code": self.error_code,
            "provider_code": self.provider_code,
        }


def _valid_coordinate(lat, lng) -> bool:
    try:
        lat, lng = float(lat), float(lng)
        return math.isfinite(lat) and math.isfinite(lng) and abs(lat) <= 90 and abs(lng) <= 180
    except (ValueError, TypeError, OverflowError):
        return False


def _amap_json(endpoint: str, params: Dict[str, Any]) -> Dict[str, Any]:
    """Retry one transient failure within the browser's nine-second deadline.

    Conversion is required before routing. An upstream outage must not turn
    WGS84 into a claimed GCJ02 point. Address enrichment is optional and has a
    shorter budget so a retry does not leave the location button waiting.
    """
    from utils.amap_http import urlopen as amap_urlopen
    key = os.environ.get("GAODE_API_KEY", "").strip()
    if not key or key.startswith("__SET_ME__"):
        return {"status": "0", "infocode": "PROVIDER_NOT_CONFIGURED"}
    query = urllib.parse.urlencode({**params, "key": key, "output": "json"})
    req = urllib.request.Request("https://restapi.amap.com" + endpoint + "?" + query,
                                 headers={"User-Agent": "green-agent/2.0"})
    attempts = 2 if endpoint.endswith("/coordinate/convert") else 1
    timeout = 3 if attempts == 2 else 2
    result = {"status": "0", "infocode": "PROVIDER_UNAVAILABLE"}
    for attempt in range(attempts):
        try:
            with amap_urlopen(req, timeout=timeout) as response:
                result = json.loads(response.read(1024 * 1024).decode("utf-8"))
            if not isinstance(result, dict):
                result = {"status": "0", "infocode": "PROVIDER_INVALID_RESPONSE"}
            # Authentication, platform/domain restrictions and daily quotas
            # are not transient. Repeating them wastes both time and quota.
            if str(result.get("status")) == "1" or str(result.get("infocode")) not in ("10004", "10015", "10016"):
                return result
        except urllib.error.HTTPError as exc:
            result = {"status": "0", "infocode": "PROVIDER_HTTP_ERROR"}
            if exc.code not in (429, 500, 502, 503, 504):
                return result
        except (TimeoutError, urllib.error.URLError, ConnectionError, OSError):
            result = {"status": "0", "infocode": "PROVIDER_UNAVAILABLE"}
        except (ValueError, UnicodeError):
            result = {"status": "0", "infocode": "PROVIDER_INVALID_RESPONSE"}
        if attempt + 1 < attempts:
            time.sleep(0.1)
    return result


def _reverse_geocode_wgs84(lat: float, lng: float) -> Optional[Dict[str, str]]:
    """免费逆地理兜底（不依赖高德）：坐标 → 城市/地址。

    高德 REST 不可用（超时 / 10009 / 无 key）时，用免 key 的 HTTPS 服务反查，
    至少落一个可用城市/地址，避免「使用当前位置」只剩原始经纬度。
    只返回文本字段，永不改写坐标系统（坐标仍保持 wgs84，不冒充 gcj02）。
    """
    if not _valid_coordinate(lat, lng):
        return None
    # 1) BigDataCloud：免 key、HTTPS、国内可达、CORS 友好
    try:
        url = (f"https://api.bigdatacloud.net/data/reverse-geocode-client"
               f"?latitude={lat:.6f}&longitude={lng:.6f}&localityLanguage=zh")
        req = urllib.request.Request(url, headers={"User-Agent": "green-agent/2.0"})
        with urllib.request.urlopen(req, timeout=4) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
        if isinstance(data, dict) and (data.get("city") or data.get("locality") or data.get("principalSubdivision")):
            return {
                "city": str(data.get("city") or data.get("locality") or "")[:100],
                "region": str(data.get("principalSubdivision") or "")[:100],
                "country": str(data.get("countryName") or "中国")[:100],
                "detail": str(data.get("locality") or "")[:300],
            }
    except Exception:
        pass
    # 2) Nominatim（OpenStreetMap，免 key）
    try:
        url = (f"https://nominatim.openstreetmap.org/reverse"
               f"?lat={lat:.6f}&lon={lng:.6f}&format=json&accept-language=zh")
        req = urllib.request.Request(url, headers={"User-Agent": "green-agent/2.0"})
        with urllib.request.urlopen(req, timeout=4) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
        address = (data or {}).get("address") or {}
        if isinstance(address, dict) and (address.get("city") or address.get("town") or address.get("province")):
            return {
                "city": str(address.get("city") or address.get("town") or address.get("county") or "")[:100],
                "region": str(address.get("province") or address.get("state") or "")[:100],
                "country": str(address.get("country") or "中国")[:100],
                "detail": str(data.get("display_name") or "")[:300],
            }
    except Exception:
        pass
    return None


def normalize_browser_location(data: Dict[str, Any], enrich: bool = False) -> GeoInfo:
    """Validate GPS, convert WGS84 to AMap GCJ02 once and optionally resolve address.

    Coordinates stay in the current request/browser cache; this never writes a
    precise location to the persistent user profile. A failed conversion keeps
    WGS84 with an explicit error, so routing cannot silently use a shifted point.
    """
    if not isinstance(data, dict) or not _valid_coordinate(data.get("lat"), data.get("lng")):
        raise ValueError("INVALID_LOCATION")
    lat, lng = float(data["lat"]), float(data["lng"])
    timestamp = data.get("acquired_at")
    if timestamp is not None:
        try:
            timestamp = float(timestamp)
        except (TypeError, ValueError):
            raise ValueError("INVALID_LOCATION_TIMESTAMP") from None
        now_ms = time.time() * 1000
        if not math.isfinite(timestamp) or timestamp > now_ms + 10000 or now_ms - timestamp > 600000:
            raise ValueError("LOCATION_EXPIRED")
    accuracy = data.get("accuracy_m", data.get("accuracy"))
    if accuracy is not None:
        try:
            accuracy = float(accuracy)
        except (TypeError, ValueError):
            raise ValueError("INVALID_LOCATION_ACCURACY") from None
        if not math.isfinite(accuracy) or accuracy < 0:
            raise ValueError("INVALID_LOCATION_ACCURACY")
    coordsys = str(data.get("coordinate_system", data.get("coordsys", "wgs84"))).lower().replace("-", "")
    if coordsys in ("gps", "wgs84"):
        coordsys = "wgs84"
    elif coordsys in ("autonavi", "gcj02"):
        coordsys = "gcj02"
    else:
        raise ValueError("UNSUPPORTED_COORDINATE_SYSTEM")
    geo = GeoInfo(city=str(data.get("city") or "")[:100], region=str(data.get("region") or "")[:100],
                  country=str(data.get("country") or "中国")[:100], lat=lat, lng=lng,
                  source="browser", ip="", detail=str(data.get("detail") or "")[:300],
                  accuracy_m=accuracy, acquired_at=timestamp, coordinate_system=coordsys,
                  precision="exact" if accuracy is not None and accuracy <= 100 else "approximate")
    if coordsys == "wgs84":
        converted = _amap_json("/v3/assistant/coordinate/convert",
                               {"locations": f"{lng:.6f},{lat:.6f}", "coordsys": "gps"})
        try:
            c_lng, c_lat = map(float, str(converted.get("locations", "")).split(","))
            if str(converted.get("status")) != "1" or not _valid_coordinate(c_lat, c_lng):
                raise ValueError("conversion failed")
            geo.lng, geo.lat, geo.coordinate_system = c_lng, c_lat, "gcj02"
        except (ValueError, TypeError):
            geo.error_code = "COORDINATE_CONVERSION_FAILED"
            code = str(converted.get("infocode", "PROVIDER_INVALID_RESPONSE"))
            geo.provider_code = code if code.isascii() and code.replace("_", "").isalnum() and len(code) <= 60 else "PROVIDER_INVALID_RESPONSE"
    if enrich:
        if geo.coordinate_system == "gcj02":
            address = _amap_json("/v3/geocode/regeo", {"location": f"{geo.lng:.6f},{geo.lat:.6f}",
                                                       "radius": 200, "extensions": "base"})
            regeo = address.get("regeocode") or {}
            component = regeo.get("addressComponent") or {}
            if str(address.get("status")) == "1" and isinstance(component, dict):
                city = component.get("city") or component.get("province") or ""
                geo.city = str(city)[:100] if isinstance(city, str) else geo.city
                geo.region = str(component.get("province") or geo.region)[:100]
                geo.country = str(component.get("country") or geo.country)[:100]
                geo.detail = str(regeo.get("formatted_address") or geo.detail)[:300]
            elif not geo.error_code:
                geo.error_code = "REVERSE_GEOCODE_UNAVAILABLE"
        else:
            # 转换失败仍是 wgs84：用免费逆地理兜底，避免「使用当前位置」只剩原始坐标。
            # 保留 COORDINATE_CONVERSION_FAILED 以标示坐标系统仍是 wgs84（不冒充 gcj02）。
            fallback = _reverse_geocode_wgs84(geo.lat, geo.lng)
            if fallback:
                geo.city = fallback.get("city") or geo.city
                geo.region = fallback.get("region") or geo.region
                geo.country = fallback.get("country") or geo.country
                geo.detail = fallback.get("detail") or geo.detail
                geo.precision = "approximate"
    return geo


def can_route_current_location(data: Dict[str, Any]) -> bool:
    """A city centroid (IP/profile/default) is never a current departure point."""
    if not isinstance(data, dict) or data.get("source") not in ("browser", "gps", "user_selected"):
        return False
    if data.get("coordinate_system") != "gcj02" or not _valid_coordinate(data.get("lat"), data.get("lng")):
        return False
    try:
        accuracy = data.get("accuracy_m")
        if accuracy is not None and (not math.isfinite(float(accuracy)) or not 0 <= float(accuracy) <= 1000):
            return False
        timestamp = data.get("acquired_at")
        if timestamp is not None and (not math.isfinite(float(timestamp)) or
                time.time() * 1000 - float(timestamp) > 600000 or float(timestamp) > time.time() * 1000 + 10000):
            return False
    except (TypeError, ValueError, OverflowError):
        return False
    return True


def _get_client_ip(handler) -> str:
    """P6.S.22: 从 handler 提取客户端 IP(支持 X-Forwarded-For)"""
    # 优先 X-Forwarded-For(反代场景)
    if hasattr(handler, "headers"):
        xff = handler.headers.get("X-Forwarded-For", "")
        if xff:
            # 取第一个 IP
            return xff.split(",")[0].strip()
    # 否则用 client_address
    try:
        if hasattr(handler, "client_address") and handler.client_address:
            return handler.client_address[0] or "127.0.0.1"
    except Exception:
        pass
    return "127.0.0.1"


def _query_amap_ip(ip: str) -> Optional[GeoInfo]:
    """方案A 主路径: 高德 IP 定位 — 国内最稳,需 GAODE_API_KEY

    限制: 5000 次/日(免费),对海外 IP 返空(仅大陆 IP 库)
    """
    if ip.startswith(("127.", "10.", "192.168.", "172.16.", "::1", "localhost")):
        return None
    key = os.environ.get("GAODE_API_KEY", "")
    if not key or key.startswith("__SET_ME__"):
        _logger.debug("[geolocate] GAODE_API_KEY 未配置,跳过主路径")
        return None
    try:
        url = f"https://restapi.amap.com/v3/ip?ip={urllib.parse.quote(ip)}&output=json&key={key}"
        req = urllib.request.Request(url, headers={"User-Agent": "green-agent/2.0"})
        with urllib.request.urlopen(req, timeout=3) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
        if data.get("status") != "1":
            _logger.debug("[geolocate] 高德 IP 定位 status=%s body=%s", data.get("status"), data)
            return None
        province = data.get("province", "") or ""
        city = data.get("city", "") or ""
        adcode = data.get("adcode", "") or ""
        rectangle = data.get("rectangle", "") or ""
        # 海外 IP 会返空(高德 IP 库不含海外)
        if not province and not city:
            return None
        # 解析 rectangle: "lng1,lat1;lng2,lat2" → 取中心点
        lat, lng = 0.0, 0.0
        if rectangle and ";" in rectangle:
            try:
                parts = rectangle.split(";")
                if len(parts) == 2:
                    lng1, lat1 = map(float, parts[0].split(","))
                    lng2, lat2 = map(float, parts[1].split(","))
                    lng = (lng1 + lng2) / 2
                    lat = (lat1 + lat2) / 2
            except Exception:
                pass
        return GeoInfo(
            city=city or province,
            region=province,
            country="中国",
            lat=lat,
            lng=lng,
            ip=ip,
            source="amap_ip",
            cached=False,
        )
    except Exception as e:
        _logger.debug("[geolocate] 高德 IP 查询失败 %s: %s", ip, e)
        return None


def _query_ipapi_co(ip: str) -> Optional[GeoInfo]:
    """方案A 备路径 1: ipapi.co — HTTPS,海外也能查,免费 1000 req/日

    注: 国内访问可能慢
    """
    if ip.startswith(("127.", "10.", "192.168.", "172.16.", "::1", "localhost")):
        return None
    try:
        url = f"https://ipapi.co/{urllib.parse.quote(ip)}/json/"
        req = urllib.request.Request(url, headers={"User-Agent": "green-agent/2.0"})
        with urllib.request.urlopen(req, timeout=3) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
        if data.get("error"):
            return None
        return GeoInfo(
            city=data.get("city", ""),
            region=data.get("region", ""),
            country=data.get("country_name", ""),
            lat=float(data.get("latitude", 0.0) or 0.0),
            lng=float(data.get("longitude", 0.0) or 0.0),
            ip=ip,
            source="ipapi_co",
            cached=False,
        )
    except Exception as e:
        _logger.debug("[geolocate] ipapi.co 查询失败 %s: %s", ip, e)
        return None


def _query_ip_api(ip: str) -> Optional[GeoInfo]:
    """方案A 备路径 2: ip-api.com — HTTP,45 req/min,仅兜底"""
    if ip.startswith(("127.", "10.", "192.168.", "172.16.", "::1", "localhost")):
        return None
    try:
        url = f"http://ip-api.com/json/{urllib.parse.quote(ip)}?lang=zh-CN"
        req = urllib.request.Request(url, headers={"User-Agent": "green-agent/2.0"})
        with urllib.request.urlopen(req, timeout=3) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
        if data.get("status") != "success":
            return None
        return GeoInfo(
            city=data.get("city", ""),
            region=data.get("regionName", ""),
            country=data.get("country", ""),
            lat=float(data.get("lat", 0.0) or 0.0),
            lng=float(data.get("lon", 0.0) or 0.0),
            ip=ip,
            source="ip_api",
            cached=False,
        )
    except Exception as e:
        _logger.debug("[geolocate] ip-api 查询失败 %s: %s", ip, e)
        return None


def geolocate_by_ip(ip: str) -> GeoInfo:
    """方案A 公开接口 — IP 反查(多源 fallback + 缓存)

    优先级: 高德 IP 定位(主) → ipapi.co → ip-api.com → 默认北京
    """
    if not ip or ip == "127.0.0.1":
        return GeoInfo(
            city="北京", country="中国", lat=39.9042, lng=116.4074, ip=ip, source="default"
        )
    with _LOCK:
        cached = _CACHE.get(ip)
        if cached and (time.time() - cached[0]) < _CACHE_TTL:
            geo = cached[1]
            geo.cached = True
            return geo

    # 方案A: 三源 fallback
    geo = _query_amap_ip(ip)  # 1) 主路径: 高德(国内)
    if geo is None:
        geo = _query_ipapi_co(ip)  # 2) 备路径 1: ipapi.co(海外/兜底)
    if geo is None:
        geo = _query_ip_api(ip)  # 3) 备路径 2: ip-api.com(老方案,HTTP)
    if geo is None:
        # 4) 全部失败兜底北京
        geo = GeoInfo(
            city="北京", country="中国", lat=39.9042, lng=116.4074, ip=ip, source="default"
        )
    with _LOCK:
        _CACHE[ip] = (time.time(), geo)
    return geo


def geolocate_request(handler) -> GeoInfo:
    """P6.S.22: 公开接口 — 从 handler 自动提取 IP + 反查

    给 app.py 的 _dispatch 在每个请求前调,缓存到 handler.geolocate
    """
    if hasattr(handler, "geolocate"):
        return handler.geolocate
    ip = _get_client_ip(handler)
    geo = geolocate_by_ip(ip)
    try:
        handler.geolocate = geo
    except Exception:
        pass
    return geo


def geolocate_from_profile(user_id: str) -> Optional[GeoInfo]:
    """P6.S.22: 从用户画像读 default city"""
    if not user_id or user_id == "anonymous":
        return None
    try:
        from user_profile.user_profile import UserProfileManager

        upm = UserProfileManager()
        profile = upm.get_profile(user_id)
        basic = profile.get("basic_info", {}) or {}
        city = basic.get("region") or basic.get("city")
        if not city or city in ("未知", "其他"):
            return None
        # 默认坐标(主要城市)
        CITY_COORDS = {
            "北京": (39.9042, 116.4074),
            "上海": (31.2304, 121.4737),
            "广州": (23.1291, 113.2644),
            "深圳": (22.5431, 114.0579),
            "杭州": (30.2741, 120.1551),
            "成都": (30.5728, 104.0668),
            "武汉": (30.5928, 114.3055),
            "西安": (34.3416, 108.9398),
        }
        for name, (lat, lng) in CITY_COORDS.items():
            if name in city:
                return GeoInfo(
                    city=name,
                    country="中国",
                    lat=lat,
                    lng=lng,
                    ip="profile",
                    source="profile",
                    cached=False,
                )
        return None
    except Exception as e:
        _logger.debug("[P6.S.22] profile 读 region 失败: %s", e)
        return None


def best_location(handler=None, user_id: str = None) -> GeoInfo:
    """P6.S.22: 公开接口 — 3 层 fallback 选最优定位

    优先级: 浏览器/前端传入 > 用户画像 city > IP 反查
    浏览器传入的 location 暂存 handler.browser_location(handler 设的)
    """
    # 1. 浏览器传入(前端已发,放在 handler 或 data 里)
    if handler is not None and hasattr(handler, "_browser_location"):
        bl = handler._browser_location
        if bl:
            try:
                return normalize_browser_location(bl)
            except ValueError:
                _logger.debug("Browser location rejected: invalid or expired payload")
    # 2. 用户画像 city
    if user_id:
        gp = geolocate_from_profile(user_id)
        if gp:
            return gp
    # 3. IP 反查
    if handler is not None:
        return geolocate_request(handler)
    return GeoInfo(city="北京", country="中国", lat=39.9042, lng=116.4074, source="default")
