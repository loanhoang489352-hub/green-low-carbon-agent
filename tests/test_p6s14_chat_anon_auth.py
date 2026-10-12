"""
P6.S.14 / P17 测试: chat 端点鉴权门禁

P17 内测门禁后,聊天端点一律要求登录(注册需邀请码 + 每人各自 key),
关闭匿名对话,防止匿名烧 LLM 额度。P6.S.14 时代曾把 chat 公开(匿名
user_id 当身份),P17 收回该决定:基础/增强聊天、会话历史、推荐全部需鉴权。

验证:
1. /api/chat 无 token → 401
2. /api/chat/enhanced 无 token → 401
3. /api/recommendations 无 token → 401
4. /api/conversation/history 无 token → 401
5. /api/feedback 等敏感端点仍需 auth(防退步)
6. chat.py 中 chat 路由 auth_required=True
"""
import sys
import os
sys.path.insert(0, str(__file__).replace("\\", "/").replace("tests/test_p6s14_chat_anon_auth.py", "src"))

import urllib.request
import urllib.error
import json
import time


def _http_post(url, data, headers=None, timeout=60):
    headers = headers or {}
    headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=json.dumps(data).encode(), headers=headers, method="POST")
    try:
        resp = urllib.request.urlopen(req, timeout=timeout)
        return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8", errors="ignore"))


def _http_get(url, headers=None, timeout=10):
    headers = headers or {}
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        resp = urllib.request.urlopen(req, timeout=timeout)
        return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8", errors="ignore"))


def test_server_running():
    """前置:server 必须跑着"""
    code, body = _http_get("http://localhost:8000/api/health", timeout=5)
    if code != 200:
        print(f"⏭ SKIPPED: server not running (code={code})")
        return False
    return True


def test_chat_basic_anonymous_requires_auth():
    """P17: /api/chat (basic) 无 token 应 401(内测门禁,关闭匿名对话)"""
    if not test_server_running():
        return
    code, body = _http_post(
        "http://localhost:8000/api/chat",
        {"user_id": "anonymous", "message": "你好"},
    )
    assert code == 401, f"匿名 /api/chat 应 401, 实际 {code}: {body}"
    print("✅ test_chat_basic_anonymous_requires_auth PASSED")


def test_chat_enhanced_anonymous_requires_auth():
    """P17: /api/chat/enhanced 无 token 应 401"""
    if not test_server_running():
        return
    code, body = _http_post(
        "http://localhost:8000/api/chat/enhanced",
        {"user_id": "u_anon_p6s14", "message": "碳中和是什么?"},
    )
    assert code == 401, f"匿名 chat/enhanced 应 401, 实际 {code}: {body}"
    print("✅ test_chat_enhanced_anonymous_requires_auth PASSED")


def test_conversation_history_anonymous_requires_auth():
    """P17: /api/conversation/history 无 token 应 401"""
    if not test_server_running():
        return
    code, body = _http_post(
        "http://localhost:8000/api/conversation/history",
        {"conversation_id": "test_conv_anon"},
    )
    assert code == 401, f"匿名 conversation history 应 401, 实际 {code}: {body}"
    print("✅ test_conversation_history_anonymous_requires_auth PASSED")


def test_recommendations_anonymous_requires_auth():
    """P17: /api/recommendations 无 token 应 401"""
    if not test_server_running():
        return
    code, body = _http_post(
        "http://localhost:8000/api/recommendations",
        {"user_id": "u_anon_p6s14"},
    )
    assert code == 401, f"匿名 recommendations 应 401, 实际 {code}: {body}"
    print("✅ test_recommendations_anonymous_requires_auth PASSED")


def test_sensitive_endpoints_still_require_auth():
    """P6.S.14: 敏感端点(feedback)仍需 auth,防止过度放宽"""
    if not test_server_running():
        return
    code, body = _http_post(
        "http://localhost:8000/api/feedback",
        {"user_id": "u_anon", "message_id": "x", "rating": 5},
    )
    assert code == 401, f"feedback 应仍 401, 实际 {code}"
    print("✅ test_sensitive_endpoints_still_require_auth PASSED")


def test_chat_routes_auth_required_true():
    """P17: chat.py 中 chat 路由应 auth_required=True(内测门禁)"""
    from server.routers import register_all_routes
    from server.router import get_registry, reset_registry

    reset_registry()
    reg = get_registry()
    register_all_routes(reg)

    for path in [
        "/api/chat",
        "/api/chat/enhanced",
        "/api/conversation/reset",
        "/api/conversation/history",
        "/api/recommendations",
    ]:
        route = reg.find("POST", path)
        assert route is not None, f"{path} 路由未注册"
        assert route.auth_required is True, (
            f"{path} 应 auth_required=True, 实际 {route.auth_required}"
        )
    print("✅ test_chat_routes_auth_required_true PASSED")


def test_feedback_route_still_requires_auth():
    """P6.S.14: feedback 仍 auth_required=True(不退步)"""
    from server.routers import register_all_routes
    from server.router import get_registry, reset_registry

    reset_registry()
    reg = get_registry()
    register_all_routes(reg)

    feedback_route = next(
        (r for r in reg.list_routes() if r.path == "/api/feedback" and r.method == "POST"),
        None,
    )
    assert feedback_route is not None
    assert feedback_route.auth_required is True, "feedback 应仍需 auth"
    print("✅ test_feedback_route_still_requires_auth PASSED")


if __name__ == "__main__":
    test_server_running()
    test_chat_routes_auth_required_true()
    test_feedback_route_still_requires_auth()
    test_chat_basic_anonymous_requires_auth()
    test_chat_enhanced_anonymous_requires_auth()
    test_conversation_history_anonymous_requires_auth()
    test_recommendations_anonymous_requires_auth()
    test_sensitive_endpoints_still_require_auth()
    print("\n🎉 All P6.S.14/P17 tests PASSED")
