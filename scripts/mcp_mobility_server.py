"""Narrow, read-only adapters. Keys never enter registry URLs or tool results."""
import json
import re
import sys

from capability_stdio import serve, tool
from agent.travel.outdoor import conditions, coordinate, fetch_json, setting

from http.client import HTTPSConnection, HTTPException
from urllib.parse import urlencode

POINT = {"longitude": {"type": "number", "description": "经度，用户指定查询点"},
         "latitude": {"type": "number", "description": "纬度，用户指定查询点"}}
ROAD = {"origin": {"type": "string", "description": "路段起点，高德经度,纬度"},
        "destination": {"type": "string", "description": "路段终点，高德经度,纬度"}}
AMAP_TOOLS = [
    tool("charging", "查询指定点周边 3 km 充电桩 POI，不表示空闲或可用状态。", POINT, POINT),
    tool("traffic", "查询两点间高德首条驾车路线当前分段路况，仅代表所查方向。", ROAD, ROAD),
]
OUTDOOR_TOOLS = [
    tool("conditions", "当前空气质量和气象预警，含来源、缺失状态及步行骑行限制。", POINT, POINT),
]


def _nearby(key, location=None):
    """Call only the named official tool, never expose remote-discovered tools to chat."""
    headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    endpoint = "/mcp?" + urlencode({"key": key})

    def post(method, params, request_id=None):
        message = {"jsonrpc": "2.0", "method": method, "params": params}
        if request_id is not None:
            message["id"] = request_id
        conn = HTTPSConnection("mcp.amap.com", timeout=4)
        try:
            conn.request("POST", endpoint, json.dumps(message).encode("utf-8"), headers)
            response = conn.getresponse()
            if response.status not in (200, 202, 204):
                raise OSError()
            if request_id is None:
                return
            if response.getheader("Mcp-Session-Id"):
                headers["Mcp-Session-Id"] = response.getheader("Mcp-Session-Id")
            if "text/event-stream" in response.getheader("Content-Type", ""):
                remaining = 524288
                while remaining > 0:
                    line = response.readline(remaining)
                    if not line:
                        break
                    remaining -= len(line)
                    if line.startswith(b"data:"):
                        item = json.loads(line[5:])
                        if item.get("id") == request_id:
                            return item["result"]
                raise ValueError()
            raw = response.read(524289)
            if len(raw) > 524288:
                raise ValueError()
            reply = json.loads(raw)
            if reply.get("id") != request_id:
                raise ValueError()
            return reply["result"]
        finally:
            conn.close()

    init = post("initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                "clientInfo": {"name": "green-agent", "version": "1.0"}}, 1)
    headers["MCP-Protocol-Version"] = init["protocolVersion"]
    post("notifications/initialized", {})
    if location is None:
        return [t["inputSchema"] for t in post("tools/list", {}, 2)["tools"]
                if t["name"] == "maps_around_search"]
    result = post("tools/call", {"name": "maps_around_search", "arguments": {
        "location": location, "keywords": "充电站", "radius": "3000"}}, 2)
    if result.get("isError"):
        raise ValueError()
    data = result.get("structuredContent") or json.loads(result["content"][0]["text"])
    if isinstance(data, list):
        return data
    return data["pois"] if "pois" in data else data["results"]


def amap(name, args):
    web_key = setting("GAODE_API_KEY")
    mcp_key = setting("AMAP_MCP_KEY") or web_key
    if name == "traffic":
        for point in (args["origin"], args["destination"]):
            if not re.fullmatch(r"-?\d{1,3}(?:\.\d{1,6})?,-?\d{1,2}(?:\.\d{1,6})?", point):
                raise ValueError()
            lng, lat = map(float, point.split(","))
            coordinate(lng, 180)
            coordinate(lat, 90)
        if not web_key:
            return {"status": "not_configured"}
        data = fetch_json("https://restapi.amap.com/v3/direction/driving", timeout=7,
                          params={"key": web_key, **args, "extensions": "all", "strategy": 0})
        paths = data.get("route", {}).get("paths", [])
        if data.get("status") != "1" or not paths:
            return {"status": "unavailable", "reason": "未取得可核实的路线"}
        segments = []
        for step in paths[0].get("steps") or []:
            for tmc in step.get("tmcs") or []:
                state = tmc.get("status")
                segments.append({"road": step.get("road") or "未命名", "distance_m": int(tmc["distance"]),
                                 "traffic": state if state in ("畅通", "缓行", "拥堵", "严重拥堵") else "未知"})
        known = sum(s["traffic"] != "未知" for s in segments[:50])
        return {"status": "available" if known else "unavailable", "segments": segments[:50],
                "truncated": len(segments) > 50, "source": "高德驾车规划 · 首条路线分段路况"}
    if name != "charging":
        raise ValueError()
    coordinate(args["longitude"], 180)
    coordinate(args["latitude"], 90)
    # Keep the supplied precision for the actual POI search.
    location = f"{args['longitude']:.6f},{args['latitude']:.6f}"
    if not mcp_key:
        return {"status": "not_configured"}
    source = "高德官方 MCP · maps_around_search"
    try:
        rows = _nearby(mcp_key, location)
        if not isinstance(rows, list):
            raise ValueError()
    except (ValueError, LookupError, AttributeError, TypeError, OSError, HTTPException):
        return {"status": "unavailable", "source": source}
    fields = ("name", "address", "location", "distance", "id")
    return {"status": "available" if rows else "no_results", "source": source,
            "availability": "unknown", "pois": [{k: item[k] for k in fields if k in item}
                                                  for item in rows[:10]]}


if __name__ == "__main__":
    if sys.argv[1:] == ["outdoor"]:
        serve("outdoor", OUTDOOR_TOOLS, lambda name, args: conditions(**args))
    elif sys.argv[1:] == ["amap"]:
        serve("amap", AMAP_TOOLS, amap)
