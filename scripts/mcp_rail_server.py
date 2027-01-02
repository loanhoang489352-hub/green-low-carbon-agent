"""Read-only MCP facade for the pinned community 12306-mcp stdio server.

Discovery runs offline. Only a valid ticket request starts the network client.
No npx downloads, cookies from the browser, API keys or ticket purchases.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from agent.travel.rail_tickets import normalize_result, ticket_arguments

BUNDLE = ROOT / "scripts" / "rail_mcp" / "rail.bundle.mjs"
BUNDLE_SHA256 = "9009138bf29aacaf565f98b078e691dbeb68cce14fd69ac8c40aa7b8b98b6d0e"
TOOL = {
    "name": "rail_tickets",
    "description": "仅应用户明确查票请求查询 12306 高铁动车直达车次、二等座余票与票价。仅限公共城市或车站名和日期，不传住址，不购票。",
    "annotations": {"readOnlyHint": True, "openWorldHint": True},
    "inputSchema": {
        "type": "object", "additionalProperties": False,
        "required": ["origin", "destination", "travel_date"],
        "properties": {
            "origin": {"type": "string", "description": "出发城市或车站，站名以站结尾时仅查该站"},
            "destination": {"type": "string", "description": "到达城市或车站"},
            "travel_date": {"type": "string", "format": "date", "description": "出发日期 YYYY-MM-DD"},
        },
    },
}


def fetch(arguments):
    from mcp.client import MCPClient, MCPClientConfig

    if hashlib.sha256(BUNDLE.read_bytes()).hexdigest() != BUNDLE_SHA256:
        raise ValueError("rail bundle mismatch")
    client = MCPClient(MCPClientConfig(
        name="community_rail", command="node", args=[str(BUNDLE)], cwd=str(BUNDLE.parent),
        env={"TZ": "Asia/Shanghai"}, connect_timeout_s=7, request_timeout_s=6,
    ))
    try:
        if not client.connect():
            raise ConnectionError()
        result = client.call_tool("get-tickets", arguments)
        payload = result.get("content") or {}
        if not result.get("success") or payload.get("isError"):
            raise ConnectionError()
        text = payload["content"][0]["text"]
        if len(text) > 100_000:
            raise ValueError()
        return json.loads(text)
    finally:
        client.disconnect()


def query(arguments):
    try:
        params = ticket_arguments(arguments)
    except ValueError:
        return {"status": "invalid_input", "message": "请指定两个不同的城市或车站，以及有效的出发日期 YYYY-MM-DD。"}
    try:
        return normalize_result(fetch(params), params)
    except Exception as exc:
        # The provider's errors can contain cookies and request details.
        code = ("upstream" if isinstance(exc, (ConnectionError, json.JSONDecodeError))
                else "local" if isinstance(exc, (ImportError, OSError)) else "unverified")
        return {"status": "unavailable", "code": code,
                "message": "未取得可核验的 12306 班次或票价，请通过铁路 12306 核对。"}


if __name__ == "__main__":
    from capability_stdio import serve
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    serve("rail_server", [TOOL], lambda _name, arguments: query(arguments))
