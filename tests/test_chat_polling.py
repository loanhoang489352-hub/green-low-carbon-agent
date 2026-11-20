"""Synthetic transport checks: no real users, databases, provider calls or network."""
import threading
import time
from types import SimpleNamespace

import pytest

from server.chat_jobs import ChatJobStore
from server.errors import APIError
from server.router import RouterRegistry
from server.routers.chat import register_chat_routes


def finished(store, user_id, job_id):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        result = store.poll(user_id, job_id)
        if result["status"] != "running":
            return result
        time.sleep(0.005)
    raise AssertionError("Synthetic job did not finish")


@pytest.fixture
def routes(monkeypatch):
    import llm
    import llm.user_keys
    import utils.geolocate
    import server.chat_jobs
    import server.middleware.audit

    store = ChatJobStore()
    audit = []
    monkeypatch.setattr(server.chat_jobs, "get_chat_job_store", lambda: store)
    monkeypatch.setattr(llm.user_keys, "has_key", lambda uid: True)
    monkeypatch.setattr(llm, "is_mock_mode", lambda: False)
    monkeypatch.setattr(utils.geolocate, "best_location", lambda **kw: SimpleNamespace(to_dict=lambda: {"source": "synthetic"}))
    monkeypatch.setattr(server.middleware.audit, "record_audit", lambda **kw: audit.append(kw))
    registry = RouterRegistry()
    register_chat_routes(registry)
    return registry, store, audit


class Handler:
    def __init__(self, user="alice", agent=None, path="/"):
        self.current_user = {"user_id": user} if user else {}
        self.agent = agent or SimpleNamespace(conversation_store=SimpleNamespace(assert_owner=lambda *a: None))
        self.path = path
        self.headers = {"User-Agent": "synthetic"}
        self.client_address = ("127.0.0.1", 0)
        self.response = None

    def send_json(self, data, status=200):
        self.response = (status, data)


def call(registry, handler, method, path, data=None):
    handler.path = path
    route = registry.find(method, path.split("?", 1)[0])
    assert route is not None
    if data is None:
        route.handler(handler)
    else:
        route.handler(handler, data)
    return handler.response


def test_capabilities_transport_and_command_recovery_safe_default(routes, monkeypatch):
    registry, _, _ = routes
    # 2026-11:能力响应新增 runs(前端据此选择"持久化流式运行"通道);仍是公开只读元数据
    expected = {"transport": "sse", 'commands_version': 1, 'runs': True}
    monkeypatch.delenv("PUBLIC_CHAT_TRANSPORT", raising=False)
    assert call(registry, Handler(), "GET", "/api/chat/capabilities") == (200, expected)
    monkeypatch.setenv("PUBLIC_CHAT_TRANSPORT", "polling")
    assert call(registry, Handler(), "GET", "/api/chat/capabilities") == (
        200, {"transport": "polling", 'commands_version': 1, 'runs': True})
    monkeypatch.setenv("PUBLIC_CHAT_TRANSPORT", "secret-invalid")
    assert call(registry, Handler(), "GET", "/api/chat/capabilities")[1] == expected
    assert registry.find("GET", "/api/chat/capabilities").auth_required is False
    assert registry.find("POST", "/api/chat/jobs").auth_required is True
    assert registry.find("GET", "/api/chat/jobs/id").auth_required is True


def test_trace_incremental_response_identity_context_and_audit(routes, monkeypatch):
    from llm.client import _current_user_ctx
    from observability.trace import get_trace_id

    registry, store, audit = routes
    entered, release = threading.Event(), threading.Event()
    seen = []
    def chat(user, message, conversation_id, trace, user_location, **kwargs):
        # 2026-10: chat_enhanced 新增 start_new / on_delta / cancel_event(真 token 流 + 中止)
        seen.append((user, message, _current_user_ctx.get(), get_trace_id(), user_location))
        step = trace.start("llm", "生成回答")
        entered.set()
        assert release.wait(2)
        trace.finish(step)
        return SimpleNamespace(message="synthetic answer", conversation_id="conv-synthetic",
            intent="energy_planning", suggestions=["next"], knowledge_refs=["source"],
            timestamp="synthetic-time", personalization_info={"sample": True},
            recommendations=[{"action": "synthetic"}], profile_updates={"sample": 1},
            tool_result={"sample": 2}, trace=trace.to_dict())
    handler = Handler(agent=SimpleNamespace(chat_enhanced=chat,
        conversation_store=SimpleNamespace(assert_owner=lambda *a: None)))
    monkeypatch.setenv("TRUSTED_PROXY_IPS", "127.0.0.1")
    handler.headers["CF-Connecting-IP"] = "203.0.113.42"
    status, response = call(registry, handler, "POST", "/api/chat/jobs", {"message": "question", "user_id": "bob"})
    assert status == 202
    assert entered.wait(2)
    job_id = response["job_id"]
    initial = store.poll("alice", job_id)
    assert initial["status"] == "running"
    assert initial["events"][0]["status"] == "running"
    assert initial["events"][0]["duration_ms"] is None
    assert seen[0][:3] == ("alice", "question", "alice")
    assert seen[0][3] != "-"
    assert _current_user_ctx.get() is None
    release.set()
    done = finished(store, "alice", job_id)
    incremental = store.poll("alice", job_id, initial["cursor"])
    assert len(incremental["events"]) == 1
    assert incremental["events"][0]["status"] == "done"
    assert incremental["events"][0]["duration_ms"] >= 0
    assert done["result"]["message"] == "synthetic answer"
    assert done["result"]["location"] == {"source": "synthetic"}
    assert set(done["result"]) == {"message", "conversation_id", "intent", "suggestions", "knowledge_refs", "timestamp", "recommendations", "tool_result", "location", "personalization", "profile_updates", "trace"}
    deadline = time.monotonic() + 2
    while not audit and time.monotonic() < deadline:
        time.sleep(0.005)
    assert audit[0]["user_id"] == "alice"
    assert audit[0]["status_code"] == 200
    assert audit[0]["ip"] == "203.0.113.42"


@pytest.mark.parametrize("message,code", [("", "BAD_REQUEST"), ("  ", "BAD_REQUEST"), (123, "BAD_REQUEST"), (None, "BAD_REQUEST"), ("x" * 8001, "BODY_TOO_LARGE")])
def test_message_validation(routes, message, code):
    with pytest.raises(APIError) as exc:
        call(routes[0], Handler(), "POST", "/api/chat/jobs", {"message": message})
    assert exc.value.code == code


def test_missing_key_and_login_are_blocked(routes, monkeypatch):
    import llm.user_keys
    monkeypatch.setattr(llm.user_keys, "has_key", lambda uid: False)
    for handler, code in [(Handler(user=None), "UNAUTHORIZED"), (Handler(), "FORBIDDEN")]:
        with pytest.raises(APIError) as exc:
            call(routes[0], handler, "POST", "/api/chat/jobs", {"message": "question"})
        assert exc.value.code == code
    with pytest.raises(APIError) as exc:
        call(routes[0], Handler(user=None), "GET", "/api/chat/jobs/anything")
    assert exc.value.code == "UNAUTHORIZED"


def test_conversation_owner_is_checked_before_submission(routes):
    from agent.conversation_store import ConversationOwnershipError
    def deny(*args):
        raise ConversationOwnershipError("private user identity")
    handler = Handler(agent=SimpleNamespace(conversation_store=SimpleNamespace(assert_owner=deny)))
    with pytest.raises(APIError) as exc:
        call(routes[0], handler, "POST", "/api/chat/jobs", {"message": "question", "conversation_id": "other-user"})
    assert exc.value.code == "FORBIDDEN"


def test_conversation_list_is_owner_scoped_and_requires_login(routes, monkeypatch):
    """历史对话列表:只列本人会话,未登录直接 401(不接受 query 里的 user_id)。"""
    import server.conversation_archive as archive

    monkeypatch.setattr(archive, 'list_conversations', lambda user_id, limit=30:
                        [{"conversation_id": "c1", "user_id": user_id, "preview": "家里电费太高", "message_count": 4}])
    registry, _, _ = routes
    status, payload = call(registry, Handler(user="alice"), "GET", "/api/conversations?limit=5")
    assert status == 200
    assert payload["count"] == 1
    # 列表只由 handler.current_user 决定,query 里的 user_id 不参与
    status, payload = call(registry, Handler(user="bob"), "GET", "/api/conversations?user_id=alice")
    assert payload["conversations"][0]["user_id"] == "bob"
    with pytest.raises(APIError) as exc:
        call(registry, Handler(user=None), "GET", "/api/conversations")
    assert exc.value.code == "UNAUTHORIZED"
    assert registry.find("GET", "/api/conversations").auth_required is True


def test_cancel_route_reports_status_and_is_owner_scoped(routes):
    registry, store, _ = routes
    release = threading.Event()
    started = threading.Event()

    def run(emit, on_delta, cancel_event):
        started.set()
        release.wait(2)
        return {"message": "late"}

    try:
        job_id = store.start("alice", run)
        assert started.wait(2)
        status, payload = call(registry, Handler(user="alice"), "POST", f"/api/chat/jobs/{job_id}/cancel")
        assert status == 200 and payload["status"] == "cancelled"
        # 别人的 job:NOT_FOUND,且不能顺手把别人的回答中止掉
        with pytest.raises(APIError) as exc:
            call(registry, Handler(user="bob"), "POST", f"/api/chat/jobs/{job_id}/cancel")
        assert exc.value.code == "NOT_FOUND"
        # 已结束的一轮:no-op
        assert store.cancel("alice", job_id) is True
        assert registry.find("POST", f"/api/chat/jobs/{job_id}/cancel") is not None
    finally:
        release.set()


def test_cancel_route_rejects_malformed_job_id(routes):
    registry, _, _ = routes
    with pytest.raises(APIError) as exc:
        call(registry, Handler(), "POST", "/api/chat/jobs/../../etc/cancel")
    assert exc.value.code == "NOT_FOUND"


def test_poll_owner_and_expired_have_identical_errors(routes):
    registry, store, _ = routes
    job_id = store.start("alice", lambda emit: {"message": "private"})
    finished(store, "alice", job_id)
    for owner, key in [("bob", job_id), ("alice", "missing")]:
        with pytest.raises(APIError) as exc:
            call(registry, Handler(user=owner), "GET", f"/api/chat/jobs/{key}?after=0")
        assert exc.value.code == "NOT_FOUND"
        assert "private" not in exc.value.message
    for cursor in ["-1", "not-number", "1000000001"]:
        with pytest.raises(APIError) as exc:
            call(registry, Handler(), "GET", f"/api/chat/jobs/{job_id}?after={cursor}")
        assert exc.value.code == "BAD_REQUEST"


def test_per_account_and_global_capacity_are_bounded():
    store = ChatJobStore(max_running=2)
    release = threading.Event()
    def run(emit):
        assert release.wait(2)
        return {}
    ids = []
    try:
        ids.append(("alice", store.start("alice", run)))
        with pytest.raises(APIError) as exc:
            store.start("alice", run)
        assert exc.value.code == "CONFLICT"
        ids.append(("bob", store.start("bob", run)))
        with pytest.raises(APIError) as exc:
            store.start("carol", run)
        assert exc.value.code == "RATE_LIMITED"
    finally:
        release.set()
        for owner, key in ids:
            finished(store, owner, key)


def test_failed_job_is_redacted_and_worker_context_clears():
    from llm.client import _current_user_ctx
    from observability.trace import get_trace_id
    store = ChatJobStore()
    complete = threading.Event()
    seen = []
    def fail(emit):
        assert _current_user_ctx.get() == "alice"
        assert get_trace_id() != "-"
        raise RuntimeError("secret-api-key-and-private-prompt")
    def audit(key, status):
        seen.append((_current_user_ctx.get(), get_trace_id(), status))
        complete.set()
    key = store.start("alice", fail, audit)
    result = finished(store, "alice", key)
    assert result["status"] == "failed"
    assert "secret" not in str(result)
    assert complete.wait(2)
    assert seen == [(None, "-", 500)]
    next_key = store.start("alice", lambda emit: {})
    assert finished(store, "alice", next_key)["status"] == "done"


def test_completed_ttl_and_retention_are_bounded():
    clock = [0.0]
    store = ChatJobStore(ttl_seconds=10, max_completed=1, clock=lambda: clock[0])
    key = store.start("alice", lambda emit: {})
    finished(store, "alice", key)
    clock[0] = 11
    with pytest.raises(APIError) as exc:
        store.poll("alice", key)
    assert exc.value.code == "NOT_FOUND"
    first = store.start("bob", lambda emit: {})
    finished(store, "bob", first)
    clock[0] += 1
    last = store.start("carol", lambda emit: {})
    finished(store, "carol", last)
    with pytest.raises(APIError):
        store.poll("bob", first)
    assert store.poll("carol", last)["status"] == "done"
