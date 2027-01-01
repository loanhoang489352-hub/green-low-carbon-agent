"""
持久化流式运行(Durable Stream Runs)测试

对应用户诉求的六个维度:
  断线恢复 / 去重 / 渲染 / 续写 / 重试 / 监控

覆盖:
1. 事件日志:单调 seq、落盘、按 seq 重放(断了能续)
2. 幂等启动:同一 client_run_id 不会重复执行(重试不双烧)
3. 续写:基于半截正文继续,首段重叠裁剪(续了不重)
4. 中止与终态:运行状态机
5. 监控指标:活跃数/完成率/重连/重放
"""
from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))

import pytest


# ---------------------------------------------------------------------------
# 假 agent / 假响应
# ---------------------------------------------------------------------------
class _FakeResponse:
    def __init__(self, message="完整回答"):
        self.message = message
        self.conversation_id = "conv_test"
        self.intent = "react"
        self.suggestions = []
        self.knowledge_refs = []
        self.timestamp = None
        self.recommendations = []
        self.tool_result = None
        self.personalization_info = {}
        self.profile_updates = {}
        self.trace = []


class _FakeAgent:
    """按脚本吐出增量的假 agent。"""

    def __init__(self, pieces=("北京", "到", "上海"), steps=(("intent", "理解意图"),), fail=False):
        self.pieces = list(pieces)
        self.steps = list(steps)
        self.fail = fail
        self.calls = 0
        self.seen = {}

    def chat_enhanced(self, user_id, message, conversation_id=None, trace=None, on_delta=None,
                      cancel_event=None, **kwargs):
        self.calls += 1
        self.seen = dict(kwargs)
        if trace is not None:
            for step, label in self.steps:
                trace.add(step, label, {"ok": True})
        if self.fail:
            raise RuntimeError("provider 炸了")
        for piece in self.pieces:
            if cancel_event is not None and cancel_event.is_set():
                from agent.trace import JobCancelled

                raise JobCancelled()
            if on_delta is not None:
                on_delta(piece)
        return _FakeResponse("".join(self.pieces))


@pytest.fixture()
def store(tmp_path):
    from server.stream_runs import StreamRunStore

    return StreamRunStore(db_path=tmp_path / "stream_runs.db")


# ---------------------------------------------------------------------------
# 事件日志 / 断线恢复
# ---------------------------------------------------------------------------
def test_events_are_persisted_with_monotonic_seq(store):
    store.append_event("s1", "status", {"phase": "理解意图"})
    store.append_event("s1", "delta", {"text": "你"})
    store.append_event("s1", "delta", {"text": "好"})

    events = store.events_since("s1", 0)
    assert [e["seq"] for e in events] == [1, 2, 3]
    assert events[1]["data"]["text"] == "你"


def test_replay_from_seq_returns_only_newer_events(store):
    for index in range(5):
        store.append_event("s1", "delta", {"text": str(index)})
    replayed = store.events_since("s1", 3)
    assert [e["seq"] for e in replayed] == [4, 5]


def test_events_survive_new_store_instance(tmp_path):
    """重连/重启后仍能重放(事件落盘,不是内存)。"""
    from server.stream_runs import StreamRunStore

    db = tmp_path / "stream_runs.db"
    first = StreamRunStore(db_path=db)
    first.append_event("s1", "delta", {"text": "持久"})

    second = StreamRunStore(db_path=db)
    events = second.events_since("s1", 0)
    assert events and events[0]["data"]["text"] == "持久"


def test_trim_events_keeps_tail_only(store):
    for index in range(30):
        store.append_event("s1", "delta", {"text": str(index)})
    store.trim_events("s1", keep_last=10)
    events = store.events_since("s1", 0)
    assert len(events) == 10
    assert events[-1]["seq"] == 30


def test_trim_events_keeps_all_when_below_limit(store):
    store.append_event("s1", "delta", {"text": "x"})
    store.trim_events("s1", keep_last=10)
    assert len(store.events_since("s1", 0)) == 1


# ---------------------------------------------------------------------------
# 幂等 / 重试
# ---------------------------------------------------------------------------
def test_start_run_is_idempotent(store):
    first, created_first = store.start_run("u1", "cr-1", {"message": "hi"})
    second, created_second = store.start_run("u1", "cr-1", {"message": "hi"})
    assert first == second
    assert created_first is True
    assert created_second is False


def test_same_client_run_id_different_users_are_separate(store):
    first, _ = store.start_run("u1", "cr-x", {"message": "hi"})
    second, created = store.start_run("u2", "cr-x", {"message": "hi"})
    assert first != second
    assert created is True


def test_run_lifecycle_records_result(store):
    from server.stream_runs import STATUS_DONE, execute_run

    agent = _FakeAgent()
    stream_id, _ = store.start_run("u2", "cr-2", {"message": "hi"})
    execute_run(stream_id, "u2", {"message": "hi"}, agent, threading.Event(), store=store)

    record = store.get_run(stream_id)
    assert record["status"] == STATUS_DONE
    assert record["result"]["message"] == "北京到上海"
    assert agent.calls == 1


def test_execute_run_emits_real_status_events(store):
    from server.stream_runs import execute_run

    stream_id, _ = store.start_run("u1", "cr-1", {"message": "hi"})
    execute_run(stream_id, "u1", {"message": "hi"}, _FakeAgent(), threading.Event(), store=store)

    events = store.events_since(stream_id, 0)
    types = [e["type"] for e in events]
    assert "status" in types
    assert "delta" in types
    assert types[-1] == "result"
    phases = {e["data"].get("phase") for e in events if e["type"] == "status"}
    assert "理解意图" in phases          # 真实阶段文案,不是前端编的


def test_failed_run_records_public_error(store):
    from server.stream_runs import STATUS_FAILED, execute_run

    stream_id, _ = store.start_run("u1", "cr-1", {"message": "hi"})
    execute_run(stream_id, "u1", {"message": "hi"}, _FakeAgent(fail=True), threading.Event(), store=store)

    record = store.get_run(stream_id)
    assert record["status"] == STATUS_FAILED
    assert record["error"]["code"]
    assert "provider" not in json.dumps(record["error"], ensure_ascii=False)


def test_cancelled_run_is_marked(store):
    from server.stream_runs import STATUS_CANCELLED, execute_run

    stream_id, _ = store.start_run("u1", "cr-1", {"message": "hi"})
    cancel = threading.Event()
    cancel.set()
    execute_run(stream_id, "u1", {"message": "hi"}, _FakeAgent(), cancel, store=store)

    record = store.get_run(stream_id)
    assert record["status"] == STATUS_CANCELLED


def test_partial_text_accumulates_for_continuation(store):
    from server.stream_runs import execute_run

    stream_id, _ = store.start_run("u1", "cr-1", {"message": "hi"})
    execute_run(stream_id, "u1", {"message": "hi"}, _FakeAgent(pieces=("前半", "后半")),
                threading.Event(), store=store)
    assert store.get_run(stream_id)["partial_text"] == "前半后半"


# ---------------------------------------------------------------------------
# 续写:重叠裁剪
# ---------------------------------------------------------------------------
def test_trim_overlap_removes_repeated_prefix():
    from server.stream_runs import trim_overlap

    prefix = "北京到上海建议坐地铁"
    incoming = "北京到上海建议坐地铁，大约 40 分钟"
    trimmed = trim_overlap(prefix, incoming)
    assert trimmed == "，大约 40 分钟"


def test_trim_overlap_keeps_unrelated_text():
    from server.stream_runs import trim_overlap

    assert trim_overlap("完全不同的开头", "全新的内容") == "全新的内容"


def test_continuation_run_does_not_repeat_prefix(store):
    """续写时,服务端把与已有正文重复的首段裁掉(续了不重)。"""
    from server.stream_runs import execute_run

    stream_id, _ = store.start_run("u1", "cr-1", {"message": "hi"})
    store.append_partial(stream_id, "北京到上海建议坐地铁")
    execute_run(
        stream_id, "u1",
        {"message": "hi", "continuation_prefix": "北京到上海建议坐地铁"},
        _FakeAgent(pieces=("北京到上海建议坐地铁，大约 40 分钟",)),
        threading.Event(), store=store,
    )
    deltas = [e["data"]["text"] for e in store.events_since(stream_id, 0) if e["type"] == "delta"]
    assert deltas == ["，大约 40 分钟"]


# ---------------------------------------------------------------------------
# 中止 / 监控
# ---------------------------------------------------------------------------
def test_request_cancel_sets_event(store):
    event = store.cancel_event("s1")
    assert store.request_cancel("s1") is True
    assert event.is_set()
    assert store.request_cancel("unknown") is False


def test_stats_reports_runs_and_events(store):
    from server.stream_runs import execute_run

    for index in range(2):
        stream_id, _ = store.start_run("u1", f"cr-{index}", {"message": "hi"})
        execute_run(stream_id, "u1", {"message": "hi"}, _FakeAgent(), threading.Event(), store=store)
    stats = store.stats()
    assert stats["total_runs"] == 2
    assert stats["completed"] == 2
    assert stats["events_total"] > 0
    assert stats["completion_rate"] == 1.0


def test_mark_orphaned_runs_interrupted(tmp_path, monkeypatch):
    import server.stream_runs as module

    monkeypatch.setattr(module, "_store", module.StreamRunStore(db_path=tmp_path / "s.db"))
    store = module.get_stream_store()
    stream_id, _ = store.start_run("u1", "cr-1", {"message": "hi"})
    store.update_run(stream_id, status="running")
    assert module.mark_orphaned_runs_interrupted() == 1
    assert store.get_run(stream_id)["status"] == "interrupted"


# ---------------------------------------------------------------------------
# 路由:幂等启动 + 事件读取
# ---------------------------------------------------------------------------
def _make_handler(method: str, path: str, body: bytes = b"", headers: dict = None):
    from io import BytesIO

    from server.app import RoutedRequestHandler

    handler = RoutedRequestHandler.__new__(RoutedRequestHandler)
    handler.path = path
    handler.headers = headers or {}
    handler.command = method
    handler.request_version = "HTTP/1.1"
    handler.rfile = BytesIO(body)
    handler.wfile = BytesIO()
    handler.last_status = None
    handler.last_body = b""
    handler.send_response = lambda status: setattr(handler, "last_status", status)
    handler.send_header = lambda k, v: None
    handler.end_headers = lambda: None
    handler._read_body = lambda: body.decode("utf-8") if body else ""
    handler._cors_origin = lambda: "*"
    handler.log_message = lambda fmt, *a: None
    handler.current_user = {"user_id": "u_test"}

    def instance_send_json(data, status=200):
        handler.last_status = status
        handler.last_body = json.dumps(data, ensure_ascii=False, default=str).encode("utf-8")

    handler.send_json = instance_send_json
    return handler


def test_run_routes_are_registered():
    from server.router import get_registry, reset_registry
    from server.routers import register_all_routes

    reset_registry()
    register_all_routes(get_registry())
    registry = get_registry()
    paths = {route.path for route in registry.list_routes()}
    assert "/api/runs" in paths
    assert "^/api/runs/" in paths
    assert "/api/stream/stats" in paths


def test_events_endpoint_returns_json_snapshot(store, monkeypatch):
    import server.stream_runs as module

    monkeypatch.setattr(module, "_store", store)
    from server.router import get_registry, reset_registry
    from server.routers import register_all_routes

    reset_registry()
    register_all_routes(get_registry())
    route = get_registry().find("GET", "/api/runs/s1/events")
    assert route is not None

    stream_id, _ = store.start_run("u_test", "cr-1", {"message": "hi"})
    store.append_event(stream_id, "delta", {"text": "hi"})

    handler = _make_handler("GET", f"/api/runs/{stream_id}/events?after=0",
                            headers={"Accept": "application/json"})
    route.handler(handler)
    payload = json.loads(handler.last_body.decode("utf-8"))
    assert payload["cursor"] == 1
    assert payload["events"][0]["data"]["text"] == "hi"


def test_start_endpoint_is_idempotent(store, monkeypatch):
    import server.stream_runs as module

    monkeypatch.setattr(module, "_store", store)
    monkeypatch.setattr("llm.user_keys.has_key", lambda user_id: True)
    from server.router import get_registry, reset_registry
    from server.routers import register_all_routes

    reset_registry()
    register_all_routes(get_registry())
    route = get_registry().find("POST", "/api/runs")
    assert route is not None

    handler = _make_handler("POST", "/api/runs", body=json.dumps({
        "message": "北京到上海怎么走", "client_run_id": "cr-fixed",
    }).encode("utf-8"))
    handler.agent = _FakeAgent()

    monkeypatch.setattr("server.chat_jobs.get_chat_job_store", lambda: _NoBusyJobs())
    route.handler(handler, {"message": "北京到上海怎么走", "client_run_id": "cr-fixed"})
    first = json.loads(handler.last_body.decode("utf-8"))

    handler2 = _make_handler("POST", "/api/runs", body=b"{}")
    handler2.agent = _FakeAgent()
    route.handler(handler2, {"message": "北京到上海怎么走", "client_run_id": "cr-fixed"})
    second = json.loads(handler2.last_body.decode("utf-8"))

    assert first["stream_id"] == second["stream_id"]
    assert second.get("reused") is True
    # 幂等:第二次提交没有再启动一轮
    assert handler2.agent.calls == 0


def test_full_stream_capacity_rejects_without_orphan_run(store, monkeypatch):
    from server.chat_jobs import ChatJobStore
    from server.errors import APIError
    from server.router import get_registry, reset_registry
    from server.routers import register_all_routes
    import server.stream_runs as module

    jobs = ChatJobStore(max_running=1)
    lease = jobs.reserve_stream_turn('other-account')
    monkeypatch.setattr(module, '_store', store)
    monkeypatch.setattr('server.chat_jobs.get_chat_job_store', lambda: jobs)
    monkeypatch.setattr('llm.user_keys.has_key', lambda user_id: True)
    reset_registry()
    register_all_routes(get_registry())
    route = get_registry().find('POST', '/api/runs')
    handler = _make_handler('POST', '/api/runs')
    handler.agent = _FakeAgent()
    try:
        with pytest.raises(APIError) as failure:
            route.handler(handler, {'message': '合成请求', 'client_run_id': 'capacity-case'})
        assert failure.value.status == 429
        with store._connect() as db:
            assert db.execute('SELECT count(*) FROM stream_runs').fetchone()[0] == 0
        lease()
        route.handler(handler, {'message': '合成请求', 'client_run_id': 'capacity-case'})
        assert handler.last_status == 202
    finally:
        lease()
        jobs.shutdown(wait=True)


def test_cancelled_queued_stream_never_calls_agent(store, monkeypatch):
    from server.chat_jobs import ChatJobStore
    from server.stream_runs import spawn_run

    jobs = ChatJobStore(max_running=1, max_queued=1)
    blocker = threading.Event()
    jobs.submit_stream(lambda: blocker.wait(3))
    monkeypatch.setattr('server.chat_jobs.get_chat_job_store', lambda: jobs)
    run_id, _ = store.start_run('queued-owner', 'queued-test', {'message': '合成请求'})
    agent = _FakeAgent()
    try:
        spawn_run(run_id, 'queued-owner', {'message': '合成请求'}, agent, store=store)
        assert store.get_run(run_id)['status'] == 'queued'
        assert store.request_cancel(run_id)
        blocker.set()
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and store.get_run(run_id)['status'] == 'queued':
            time.sleep(.01)
        assert store.get_run(run_id)['status'] == 'cancelled'
        assert agent.calls == 0
        assert not jobs.account_busy('queued-owner')
    finally:
        blocker.set()
        jobs.shutdown(wait=True)


class _NoBusyJobs:
    def account_busy(self, user_id):
        return False

    def reserve_stream_turn(self, user_id):
        return lambda: None

    def stream_execution_slot(self, event):
        from contextlib import nullcontext
        return nullcontext()

    def submit_stream(self, work):
        threading.Thread(target=work, daemon=True).start()

def test_store_control_rolls_back_and_reopens(tmp_path):
    from server.stream_runs import StreamRunStore
    store = StreamRunStore(tmp_path / "runs.db")
    try:
        key, _ = store.start_run("user", "client", {})
        with pytest.raises(RuntimeError):
            with store._control_db() as conn:
                conn.execute("DELETE FROM stream_runs WHERE stream_id=?", (key,))
                raise RuntimeError("simulated failure")
        assert store.get_run(key, "user") is not None
        store.close()
        assert store.get_run(key, "user") is not None
        assert store.get_run(key, "other") is None
    finally:
        store.close()


def test_concurrent_control_starts_create_once_per_owner(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from server.stream_runs import StreamRunStore
    store = StreamRunStore(tmp_path / "runs.db")
    try:
        def submit(owner):
            key, created = store.start_run(owner, "retry", {})
            assert store.get_run(key, owner) is not None
            return key, created
        with ThreadPoolExecutor(max_workers=12) as pool:
            results = list(pool.map(submit, ["a", "b"] * 32))
        assert sum(created for _, created in results) == 2
        assert len({key for key, _ in results}) == 2
        for owners in (results[::2], results[1::2]):
            assert len({key for key, _ in owners}) == 1
    finally:
        store.close()


def test_cancel_route_acknowledges_request_not_completion(store, monkeypatch):
    import server.stream_runs as module
    from server.router import get_registry, reset_registry
    from server.routers import register_all_routes

    monkeypatch.setattr(module, "_store", store)
    reset_registry()
    register_all_routes(get_registry())
    stream_id, _ = store.start_run("u_test", "cancel-case", {"message": "hi"})
    event = store.cancel_event(stream_id)
    path = f"/api/runs/{stream_id}/cancel"
    route = get_registry().find("POST", path)
    assert route is not None
    handler = _make_handler("POST", path)
    route.handler(handler, {})
    assert handler.last_status == 200
    assert json.loads(handler.last_body)["status"] == "cancelling"
    assert event.is_set()
    assert store.get_run(stream_id, "u_test")["status"] == "queued"

def test_cancel_route_stops_running_worker_at_next_delta(store, monkeypatch):
    import server.stream_runs as module
    from server.stream_runs import execute_run
    from server.router import get_registry, reset_registry
    from server.routers import register_all_routes

    monkeypatch.setattr(module, "_store", store)
    reset_registry()
    register_all_routes(get_registry())
    stream_id, _ = store.start_run("u_test", "running-cancel", {"message": "hi"})
    cancel_event = store.cancel_event(stream_id)
    entered = threading.Event()
    resume = threading.Event()

    class PausingAgent:
        def chat_enhanced(self, user_id, message, conversation_id=None, on_delta=None, **kwargs):
            on_delta("partial")
            entered.set()
            if not resume.wait(5):
                raise RuntimeError("test worker timed out")
            on_delta("late")
            return _FakeResponse()
    worker = threading.Thread(target=execute_run, args=(stream_id, "u_test", {"message": "hi"}, PausingAgent(), cancel_event), kwargs={"store": store}, daemon=True)
    worker.start()
    try:
        assert entered.wait(5)
        assert store.get_run(stream_id, "u_test")["status"] == "running"
        path = f"/api/runs/{stream_id}/cancel"
        route = get_registry().find("POST", path)
        assert route is not None
        handler = _make_handler("POST", path)
        route.handler(handler, {})
        assert json.loads(handler.last_body)["status"] == "cancelling"
        assert cancel_event.is_set()
        assert store.get_run(stream_id, "u_test")["status"] == "running"
    finally:
        resume.set()
        worker.join(timeout=5)
    assert not worker.is_alive()
    record = store.get_run(stream_id, "u_test")
    assert record["status"] == "cancelled"
    assert record["partial_text"] == "partial"
    events = store.events_since(stream_id, 0)
    assert [e["data"]["text"] for e in events if e["type"] == "delta"] == ["partial"]
    assert events[-1]["type"] == "error"
    assert events[-1]["data"]["code"] == "CANCELLED"
    assert not any(e["type"] == "result" for e in events)
    path = f"/api/runs/{stream_id}"
    route = get_registry().find("GET", path)
    assert route is not None
    handler = _make_handler("GET", path)
    route.handler(handler)
    snapshot = json.loads(handler.last_body)
    assert snapshot["status"] == "cancelled"
    assert snapshot["partial_text"] == "partial"
    

def test_lookup_is_scoped_and_does_not_create(store, monkeypatch):
    import server.stream_runs as module
    from server.errors import APIError
    from server.router import get_registry, reset_registry
    from server.routers import register_all_routes

    monkeypatch.setattr(module, "_store", store)
    reset_registry()
    register_all_routes(get_registry())
    path = "/api/runs/lookup"
    handler = _make_handler("POST", path)
    lookup = get_registry().find("POST", path).handler
    store.start_run("another", "shared", {"message": "hidden"})
    with pytest.raises(APIError) as exc:
        lookup(handler, {"client_run_id": "shared"})
    assert exc.value.code == "NOT_FOUND"
    assert store.find_stream_id("u_test", "shared") is None
    sid, _ = store.start_run("u_test", "shared", {"message": "hi"})
    lookup(handler, {"client_run_id": "shared"})
    assert json.loads(handler.last_body) == {"stream_id": sid}
