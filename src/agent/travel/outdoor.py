"""Current ambient evidence. Shared by the route provider and the stdio MCP."""
from datetime import datetime, timezone
import json
import math
import os
import re

import gzip
from http.client import HTTPSConnection, HTTPException
from urllib.parse import urlsplit, urlencode


def coordinate(value, limit):
    if type(value) not in (float, int) or not -limit <= value <= limit:
        raise ValueError("invalid coordinate")
    return round(value, 2)


def setting(key):
    value = os.getenv(key, "").strip()
    return "" if value.startswith("\x24{") else value


def fetch_json(url, *, timeout, params=None, headers=None):
    # Fixed hosts only. Do not forward keys through a redirect or include the URL in errors.
    target = urlsplit(url)
    connection = HTTPSConnection(target.hostname, timeout=timeout)
    try:
        path = target.path + ("?" + urlencode(params) if params else "")
        connection.request("GET", path, headers=headers or {})
        r = connection.getresponse()
        if r.status != 200:
            raise OSError("provider unavailable")
        if r.getheader("Content-Encoding") == "gzip":
            with gzip.GzipFile(fileobj=r) as stream:
                payload = stream.read(524289)
        else:
            payload = r.read(524289)
        if len(payload) > 524288:
            raise ValueError()
        return json.loads(payload)
    finally:
        connection.close()


def _time(value):
    t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise ValueError()
    return t


def active_alerts(data, now):
    rows = data["alerts"]
    if not isinstance(rows, list):
        raise ValueError()
    superseded = {key for row in rows for key in row.get("messageType", {}).get("supersedes", [])}
    active = []
    for row in rows:
        if row.get("id") in superseded or row.get("messageType", {}).get("code") in ("cancel", "test"):
            continue
        if row.get("expireTime") and _time(row["expireTime"]) <= now:
            continue
        start = row.get("effectiveTime") or row.get("issuedTime")
        if start and _time(start) > now:
            continue
        kind = str(row["eventType"]["name"])[:36]
        active.append({"event": kind, "severity": row.get("severity"),
                       "color": (row.get("color") or {}).get("code"),
                       "expires": row.get("expireTime"), "sender": str(row.get("senderName") or "")[:64]})
    return active


def conditions(latitude, longitude, *, now=None, attempt=None):
    """Disclose data gaps separately. PM2.5 is a concentration, US AQI is an index."""
    from contextlib import nullcontext
    now = now or datetime.now(timezone.utc)
    lat, lon = coordinate(latitude, 90), coordinate(longitude, 180)
    out = {"checked_at": now.isoformat(timespec="seconds"), "air_status": "unavailable",
           "alert_status": "not_configured", "air_source": "Open-Meteo / CAMS",
           "alert_source": "QWeather", "alerts": []}
    admit = attempt or nullcontext
    try:
        with admit(2.5) as timeout:
            data = fetch_json("https://air-quality-api.open-meteo.com/v1/air-quality", timeout=timeout,
                              params={"latitude": lat, "longitude": lon, "current": "pm2_5,us_aqi",
                                      "timezone": "GMT", "timeformat": "unixtime"})
        current = data["current"]
        if not -300 <= now.timestamp() - current["time"] <= 5400:
            out["air_status"] = "stale"
        else:
            for k in ("pm2_5", "us_aqi"):
                val = current.get(k)
                if type(val) in (int, float) and math.isfinite(val) and val >= 0:
                    out[k] = val
            if "pm2_5" in out or "us_aqi" in out:
                out.update(air_status="available", air_time=current["time"])
    except (HTTPException, EOFError, ValueError, TypeError, OSError, LookupError, AttributeError):
        pass
    key, host = setting("QWEATHER_API_KEY"), setting("QWEATHER_API_HOST")
    if key and re.fullmatch(r"[a-zA-Z0-9-]+\.qweatherapi\.com", host):
        out["alert_status"] = "unavailable"
        try:
            with admit(2.5) as timeout:
                data = fetch_json(f"https://{host}/weatheralert/v1/current/{lat:.2f}/{lon:.2f}",
                                  headers={"X-QW-Api-Key": key}, timeout=timeout)
            out["alerts"] = active_alerts(data, now)
            out["alert_status"] = "available"
            out["attributions"] = data.get("metadata", {}).get("attributions", [])
        except (HTTPException, EOFError, ValueError, TypeError, OSError, LookupError, AttributeError):
            pass
    out["restriction"] = restriction(out)
    return out


def restriction(evidence):
    if not isinstance(evidence, dict):
        return ""
    reasons = []
    if evidence.get("air_status") == "available":
        for key, label in (("us_aqi", "美标 AQI"), ("pm2_5", "PM2.5 浓度（μg/m³）")):
            n = evidence.get(key)
            if type(n) in (int, float) and n > 150:
                reasons.append(f"{label} {n:g}")
    if evidence.get("alert_status") == "available":
        for alert in evidence.get("alerts", []):
            name = alert["event"]
            if (alert.get("severity") in ("severe", "extreme") or alert.get("color") in ("orange", "red")
                    or re.search(r"高温|台风|暴雨|雷电|雷暴|冰雹|暴雪|沙尘暴|龙卷|洪水|大风", name)):
                reasons.append(name + "预警")
    if reasons:
        return "、".join(reasons[:4]) + "，暂不推荐步行或骑行，请核实当地预警并优先考虑室内交通"
    return ""


def summary(evidence):
    if not evidence:
        return ""
    parts = []
    if "us_aqi" in evidence:
        parts.append(f"美标 AQI {evidence['us_aqi']:g}")
    if "pm2_5" in evidence:
        parts.append(f"PM2.5 {evidence['pm2_5']:g} μg/m³")
    air = " · ".join(parts) + "（Open-Meteo / CAMS 模型）" if parts else "空气质量暂缺"
    if evidence["alert_status"] != "available":
        alerts = "气象预警未核实"
    else:
        alerts = "和风天气预警 " + ("、".join(a["event"] for a in evidence["alerts"][:4]) or "未返回生效预警")
    return air + " · " + alerts
