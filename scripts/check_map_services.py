"""Read-only AMap diagnostics using synthetic Beijing coordinates.

Only booleans, HTTP/content status and provider codes are printed. Keys, security
codes, request URLs, response payloads and user locations are never printed.
"""
import json
import os
import re
import urllib.parse
import urllib.request
from pathlib import Path


def main():
    env_path = Path(__file__).resolve().parents[1] / ".env"
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8-sig").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                name, value = line.split("=", 1)
                os.environ.setdefault(name.strip(), value.strip().strip('"').strip("'"))
    rest = os.environ.get("GAODE_API_KEY", "")
    js = os.environ.get("AMAP_JS_KEY", os.environ.get("GAODE_JS_API_KEY", ""))
    security = os.environ.get("AMAP_JS_SECURITY", os.environ.get("GAODE_JS_SECURITY_CODE", ""))
    tests = [
        ("staticmap", "https://restapi.amap.com/v3/staticmap", {"key": rest, "location": "116.4,39.9", "zoom": 11, "size": "800*500"}),
        ("coordinate_conversion", "https://restapi.amap.com/v3/assistant/coordinate/convert", {"key": rest, "locations": "116.4,39.9", "coordsys": "gps"}),
        ("walking_route", "https://restapi.amap.com/v3/direction/walking", {"key": rest, "origin": "116.4,39.9", "destination": "116.41,39.91"}),
        ("js_sdk", "https://webapi.amap.com/maps", {"key": js, "v": "2.0"}),
        ("js_reverse_geocode", "https://restapi.amap.com/v3/geocode/regeo", {"key": js, "jscode": security, "platform": "JS", "location": "116.4,39.9", "extensions": "base"}),
    ]
    for name, base, params in tests:
        try:
            request = urllib.request.Request(base + "?" + urllib.parse.urlencode(params),
                headers={"Referer": "https://excellence-phpbb-offer-doctors.trycloudflare.com/", "User-Agent": "green-agent/map-diagnostics"})
            with urllib.request.urlopen(request, timeout=8) as response:
                data = response.read(2 * 1024 * 1024)
                ctype = response.headers.get("Content-Type", "")
            output = {"probe": name, "http": 200, "content_type": ctype, "bytes": len(data)}
            if "image" in ctype:
                output["result"] = "IMAGE_OK"
            elif "json" in ctype or data.startswith(b"{"):
                body = json.loads(data)
                output["provider_status"] = body.get("status")
                output["provider_code"] = body.get("infocode", body.get("errcode"))
                info = str(body.get("info", ""))
                output["provider_info"] = info if re.fullmatch(r"[A-Z_0-9]+", info) else ""
            else:
                body = data.decode("utf-8", errors="ignore")
                output["sdk_available"] = "AMap" in body
                output["error_codes"] = sorted(set(re.findall(r"(?:INVALID_USER_KEY|INVALID_USER_SCODE|USERKEY_PLAT_NOMATCH|INVALID_USER_DOMAIN|USER_DAILY_QUERY_OVER_LIMIT|SERVICE_NOT_AVAILABLE)", body)))
            print(json.dumps(output))
        except Exception as error:
            reason = getattr(error, "reason", None)
            print(json.dumps({"probe": name, "error_type": type(error).__name__, "reason_type": type(reason).__name__,
                              "errno": getattr(reason, "errno", None), "http": getattr(error, "code", None)}))


if __name__ == "__main__":
    main()
