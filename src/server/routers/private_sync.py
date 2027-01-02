"""On-demand owner-bound clients, isolated from the model-facing global registry."""
import json
import os
from pathlib import Path
import threading

from server.errors import APIError

_CONFIG = Path(__file__).resolve().parents[3] / "config" / "mcp_private.yaml"
_ACTIONS = {"calendar_get": "caldav", "calendar_put": "caldav", "obsidian_save": "obsidian"}
_SLOTS = threading.BoundedSemaphore(2)


def _owner(handler):
    uid = (getattr(handler, "current_user", None) or {}).get("user_id")
    owner = os.environ.get("GREEN_PRIVATE_USER_ID", "").strip()
    return bool(owner and uid and str(uid) == owner and not owner.startswith(("temp_", "anonymous", "$")))


def _ready(name):
    if name == "caldav":
        return (os.getenv("CALDAV_URL", "").startswith("https://")
                and all(os.getenv(k, "").strip() for k in ("CALDAV_USERNAME", "CALDAV_PASSWORD")))
    vault = os.getenv("OBSIDIAN_VAULT_PATH", "")
    return bool(vault and Path(vault).is_absolute() and Path(vault).is_dir())


def _call(name, action, args):
    from mcp.client import MCPClient
    from mcp.registry import MCPRegistry
    configs = MCPRegistry().load_config(str(_CONFIG))
    cfg = next(c for c in configs if c.name == name and c.enabled)
    client = MCPClient(cfg)
    try:
        if not client.connect():
            raise APIError("SERVICE_UNAVAILABLE", "个人连接器启动失败", status=503)
        response = client.call_tool(action, args)
        if not response.get("success"):
            raise APIError("BAD_REQUEST", "请核对参数、日历格式与个人连接配置")
        return json.loads(response["content"]["content"][0]["text"])
    finally:
        client.disconnect()


def _status(handler, data=None):
    bound = _owner(handler)
    handler.send_json({"ok": True, "calendar": bound and _ready("caldav"),
                       "obsidian": bound and _ready("obsidian")})


def _sync(handler, data):
    if not _owner(handler):
        raise APIError("FORBIDDEN", "请先绑定个人连接器")
    if not isinstance(data, dict) or data.keys() - {"action", "arguments", "confirmed"}:
        raise APIError("BAD_REQUEST", "请检查参数")
    action, args = data.get("action"), data.get("arguments")
    if (not isinstance(action, str) or action not in _ACTIONS or not isinstance(args, dict)
            or len(json.dumps(args, ensure_ascii=False)) > 16000):
        raise APIError("BAD_REQUEST", "无效的操作或内容过长")
    if action != "calendar_get":
        from agent.energy.delegation import get_delegation_level
        if data.get("confirmed") is not True or get_delegation_level(handler.current_user["user_id"], strict=True) == 3:
            raise APIError("FORBIDDEN", "只看不存或尚未确认，未写入")
    name = _ACTIONS[action]
    if not _ready(name):
        return handler.send_json({"ok": True, "result": {"status": "not_configured"}})
    if not _SLOTS.acquire(blocking=False):
        raise APIError("RATE_LIMITED", "同步正在进行，请稍后检查结果", status=429)
    try:
        result = _call(name, action, args)
    finally:
        _SLOTS.release()
    handler.send_json({"ok": True, "result": result})


def register_private_sync_routes(registry):
    for method, fn in (("GET", _status), ("POST", _sync)):
        registry.add_route(method, "/api/energy/private-sync", fn, auth_required=True,
                           description="本人授权的日历和笔记")
