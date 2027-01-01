"""
P17: 管理后台(admin dashboard)测试

覆盖:
1. 非 admin 账号访问 /api/admin/* → 403;admin → 200
2. /api/admin/users 返回体不含 password_hash / api_key / session_id 等敏感字段
3. 对话逐条读取结果与 short_term.db 一致
4. /api/admin/feedback 聚合结构正确
5. deactivate 后账号 is_active=0,再次登录被拒
6. PUBLIC_GATEWAY=true 环境下 /api/admin/me 仍可达(已从拦截名单移除)
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from io import BytesIO
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent
import sys

sys.path.insert(0, str(PROJECT_ROOT / "src"))

import pytest


# ---------------------------------------------------------------------------
# 工具函数(与 test_auth_e2e.py 一致)
# ---------------------------------------------------------------------------
def _make_routed_handler(method: str, path: str, body: bytes, headers: dict = None):
    from server.app import RoutedRequestHandler

    handler = RoutedRequestHandler.__new__(RoutedRequestHandler)
    handler.path = path
    handler.headers = headers or {}
    handler.command = method
    handler.request_version = "HTTP/1.1"
    handler.rfile = BytesIO(body if body else b"")
    handler.last_status = None
    handler.last_body = b""
    handler.wfile = BytesIO()
    handler.send_response = lambda status: setattr(handler, "last_status", status)
    handler.send_header = lambda k, v: None
    handler.end_headers = lambda: None

    def _read_body():
        return body.decode("utf-8") if body else ""

    handler._read_body = _read_body
    handler._cors_origin = lambda: "*"
    handler.log_message = lambda fmt, *a: None

    def instance_send_json(data, status=200):
        handler.last_status = status
        handler.last_body = json.dumps(data, ensure_ascii=False, default=str).encode("utf-8")

    handler.send_json = instance_send_json
    return handler


@pytest.fixture
def routes():
    """重置并注册所有路由(含 /api/admin/*)。"""
    from server.router import reset_registry, get_registry, set_auth_enabled
    from server.routers import register_all_routes

    reset_registry()
    set_auth_enabled(True)
    register_all_routes(get_registry())
    return get_registry()


@pytest.fixture
def accounts():
    """注册一对账号:admin(授管理员) + user(普通),返回其登录信息;结束后清理。"""
    from auth.account_manager import AccountManager

    mgr = AccountManager()
    suffix = uuid.uuid4().hex[:8]
    admin_name = f"adm_{suffix}"
    user_name = f"usr_{suffix}"

    assert mgr.register(admin_name, "adminpass123")["success"]
    assert mgr.register(user_name, "userpass123")["success"]

    admin_login = mgr.login(admin_name, "adminpass123")
    user_login = mgr.login(user_name, "userpass123")
    assert admin_login["success"] and user_login["success"]

    assert mgr.set_admin(admin_login["account_id"], True)

    yield {
        "mgr": mgr,
        "admin": admin_login,
        "user": user_login,
    }

    # 清理:撤销管理员 + 注销会话
    try:
        mgr.set_admin(admin_login["account_id"], False)
        mgr.logout(admin_login["session_id"])
        mgr.logout(user_login["session_id"])
    except Exception:
        pass


def _do(method, path, token=None, body=b""):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    handler = _make_routed_handler(method, path, body, headers=headers)
    if method == "GET":
        from server.app import RoutedRequestHandler

        RoutedRequestHandler.do_GET(handler)
    else:
        from server.app import RoutedRequestHandler

        RoutedRequestHandler.do_POST(handler)
    return handler.last_status, json.loads(handler.last_body.decode("utf-8"))


# ---------------------------------------------------------------------------
# 1. 角色鉴权:非 admin 403 / admin 200
# ---------------------------------------------------------------------------
def test_admin_me_non_admin_403(routes, accounts):
    status, body = _do("GET", "/api/admin/me", token=accounts["user"]["session_id"])
    assert status == 403
    assert body["error"]["code"] == "FORBIDDEN"


def test_admin_me_admin_200(routes, accounts):
    status, body = _do("GET", "/api/admin/me", token=accounts["admin"]["session_id"])
    assert status == 200
    assert body["ok"] is True
    assert body["admin"]["is_admin"] is True


def test_admin_users_non_admin_403(routes, accounts):
    status, body = _do("GET", "/api/admin/users", token=accounts["user"]["session_id"])
    assert status == 403


def test_admin_no_token_401(routes):
    status, body = _do("GET", "/api/admin/users")
    # 无 token:auth 拦截先于 admin 检查 → 401(而非 403)
    assert status == 401


def test_agent_caretaker_status_is_admin_only(routes, accounts, monkeypatch, tmp_path):
    from observability import agent_caretaker

    real_caretaker = agent_caretaker.AgentCaretaker
    monkeypatch.setattr(agent_caretaker, "AgentCaretaker",
                        lambda: real_caretaker(data_dir=tmp_path))
    status, _ = _do("GET", "/api/admin/agent-caretaker")
    assert status == 401
    status, _ = _do("GET", "/api/admin/agent-caretaker",
                    token=accounts["user"]["session_id"])
    assert status == 403
    status, body = _do("GET", "/api/admin/agent-caretaker",
                       token=accounts["admin"]["session_id"])
    assert status == 200
    assert body["ok"] is False
    assert body["caretaker"]["coverage"] == "uninitialized"
    assert body["caretaker"]["issues"] == []


# ---------------------------------------------------------------------------
# 2. 敏感字段隔离
# ---------------------------------------------------------------------------
def test_admin_users_no_sensitive_fields(routes, accounts):
    status, body = _do("GET", "/api/admin/users", token=accounts["admin"]["session_id"])
    assert status == 200
    assert body["ok"] is True
    assert isinstance(body.get("users"), list)

    raw = json.dumps(body, ensure_ascii=False)
    for forbidden in ("password_hash", "api_key", "session_id", "llm_key", "password"):
        assert forbidden not in raw, f"敏感字段 {forbidden} 泄露!"

    # 每个用户对象只含白名单键
    for u in body["users"]:
        allowed = {
            "account_id", "username", "user_id", "created_at",
            "last_login", "is_active", "is_admin", "profile",
        }
        assert set(u.keys()) <= allowed, f"意外字段: {set(u.keys()) - allowed}"


# ---------------------------------------------------------------------------
# 3. 对话逐条读取与 short_term.db 一致
# ---------------------------------------------------------------------------
def test_admin_conversation_detail_matches_db(routes, accounts):
    from paths import SHORT_TERM_DB

    conv_id = f"admtest_{uuid.uuid4().hex[:8]}"
    user_id = accounts["admin"]["account_id"]
    messages = [
        {"role": "user", "content": "什么是碳排放?", "timestamp": "2026-01-01T00:00:00", "metadata": {}},
        {"role": "assistant", "content": "碳排放是指温室气体排放。", "timestamp": "2026-01-01T00:00:01", "metadata": {}},
    ]
    payload = json.dumps(messages, ensure_ascii=False)

    conn = sqlite3.connect(str(SHORT_TERM_DB))
    try:
        conn.execute(
            "INSERT OR REPLACE INTO conversations (conversation_id, payload, updated_at) VALUES (?, ?, ?)",
            (conv_id, payload, "2026-01-01T00:00:01"),
        )
        conn.execute(
            "INSERT OR REPLACE INTO conversation_meta "
            "(conversation_id, user_id, message_count, last_activity, created_at) VALUES (?, ?, ?, ?, ?)",
            (conv_id, user_id, 2, "2026-01-01T00:00:01", "2026-01-01T00:00:00"),
        )
        conn.commit()
    finally:
        conn.close()

    try:
        status, body = _do(
            "GET", f"/api/admin/conversations/{conv_id}", token=accounts["admin"]["session_id"]
        )
        assert status == 200
        assert body["conversation_id"] == conv_id
        assert len(body["messages"]) == 2
        assert body["messages"][0]["role"] == "user"
        assert body["messages"][0]["content"] == "什么是碳排放?"
        assert body["messages"][1]["role"] == "assistant"
        assert body["meta"]["user_id"] == user_id
        assert body["meta"]["message_count"] == 2
    finally:
        conn = sqlite3.connect(str(SHORT_TERM_DB))
        try:
            conn.execute("DELETE FROM conversations WHERE conversation_id = ?", (conv_id,))
            conn.execute("DELETE FROM conversation_meta WHERE conversation_id = ?", (conv_id,))
            conn.commit()
        finally:
            conn.close()


# ---------------------------------------------------------------------------
# 4. 反馈聚合结构
# ---------------------------------------------------------------------------
def test_admin_feedback_endpoint_aggregates(routes, accounts):
    status, body = _do(
        "GET", "/api/admin/feedback?days=30", token=accounts["admin"]["session_id"]
    )
    assert status == 200
    assert body["ok"] is True
    assert "stats" in body
    assert "negative" in body
    assert "items" in body
    assert isinstance(body["items"], list)


# ---------------------------------------------------------------------------
# 5. deactivate → is_active=0 + 登录被拒
# ---------------------------------------------------------------------------
def test_admin_deactivate_then_login_rejected(routes, accounts):
    mgr = accounts["mgr"]
    user_account_id = accounts["user"]["account_id"]

    # 停用前可登录(另开新会话验证)
    status, _ = _do(
        "POST",
        f"/api/admin/users/{user_account_id}/deactivate",
        token=accounts["admin"]["session_id"],
        body=json.dumps({"active": False}).encode("utf-8"),
    )
    assert status == 200

    # 账号 is_active 已置 0
    info = mgr.get_account_info(user_account_id)
    assert info["is_active"] is False

    # 再次登录被拒
    login = mgr.login(accounts["user"]["username"], "userpass123")
    assert login["success"] is False
    assert "禁用" in login.get("error", "")

    # 恢复后能登录
    status, _ = _do(
        "POST",
        f"/api/admin/users/{user_account_id}/deactivate",
        token=accounts["admin"]["session_id"],
        body=json.dumps({"active": True}).encode("utf-8"),
    )
    assert status == 200
    login2 = mgr.login(accounts["user"]["username"], "userpass123")
    assert login2["success"] is True
    mgr.logout(login2["session_id"])


# ---------------------------------------------------------------------------
# 6. PUBLIC_GATEWAY=true 不拦截 /api/admin
# ---------------------------------------------------------------------------
def test_public_gateway_does_not_block_admin(routes, accounts, monkeypatch):
    monkeypatch.setenv("PUBLIC_GATEWAY", "true")
    status, body = _do("GET", "/api/admin/me", token=accounts["admin"]["session_id"])
    # 若被网关拦截会返 404(NOT_FOUND),这里应正常 200
    assert status == 200, f"PUBLIC_GATEWAY 误拦 /api/admin: {status} {body}"
