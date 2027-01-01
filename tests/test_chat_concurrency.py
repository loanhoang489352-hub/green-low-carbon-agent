"""Synthetic saturation/cancellation checks; no users, DBs or providers."""
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler
import json
from types import SimpleNamespace
from pathlib import Path
import ast
import os
import sys
import threading
import time

import pytest

from agent.trace import JobCancelled
from server import app
from server.chat_jobs import ChatJobStore
from server.errors import APIError
from server.router import RouterRegistry
from server.routers.chat import register_chat_routes


def settled(store, owner, job_id):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        with store._lock:
            if store._jobs[job_id].completed_at is not None:
                return store.poll(owner, job_id)
        time.sleep(0.005)
    raise AssertionError("Synthetic worker did not exit")


def test_stop_does_not_release_running_provider_or_account():
    store = ChatJobStore(max_running=1)
    entered, release = threading.Event(), threading.Event()

    def blocking(emit):
        entered.set()
        assert release.wait(3)
        return {"message": "late"}

    try:
        key = store.start("alice", blocking)
        assert entered.wait(2)
        store.cancel("alice", key)
        assert store.poll("alice", key)["status"] == "cancelled"
        for _ in range(20):
            with pytest.raises(APIError) as same:
                store.start("alice", blocking)
            assert same.value.code == "CONFLICT"
            with pytest.raises(APIError) as full:
                store.start("bob", blocking)
            assert full.value.status == 429
        assert len(store._executor._threads) == 1
        release.set()
        assert settled(store, "alice", key)["result"] is None
        next_key = store.start("alice", lambda emit: {"message": "next"})
        assert settled(store, "alice", next_key)["status"] == "done"
    finally:
        release.set()
        store.shutdown(wait=True)


def test_agent_cancellation_class_is_caught_and_capacity_is_reusable():
    store = ChatJobStore(max_running=1)
    try:
        def cancel(emit, delta, signal):
            raise JobCancelled()

        key = store.start("alice", cancel)
        assert settled(store, "alice", key)["status"] == "cancelled"
        next_key = store.start("alice", lambda emit: {})
        assert settled(store, "alice", next_key)["status"] == "done"
    finally:
        store.shutdown(wait=True)


def test_fixed_workers_bounded_queue_and_queued_cancellation():
    store = ChatJobStore(max_running=2, max_queued=2)
    entered, release = threading.Barrier(3), threading.Event()
    lock = threading.Lock()
    activity = {"active": 0, "peak": 0}
    queued_ran = threading.Event()

    def blocking(emit):
        with lock:
            activity["active"] += 1
            activity["peak"] = max(activity["peak"], activity["active"])
        entered.wait(timeout=2)
        assert release.wait(3)
        with lock:
            activity["active"] -= 1
        return {}

    try:
        first = store.start("alice", blocking)
        second = store.start("bob", blocking)
        entered.wait(timeout=2)
        third = store.start("carol", lambda emit: queued_ran.set())
        fourth = store.start("dave", lambda emit: {})
        assert store.poll("carol", third)["queued"] is True
        assert store.poll("carol", third)["status"] == "running"
        assert len(store._executor._threads) == 2
        with pytest.raises(APIError) as full:
            store.start("eve", lambda emit: {})
        assert full.value.status == 429
        assert full.value.extra["retry_after"] == 2
        store.cancel("carol", third)
        release.set()
        assert settled(store, "alice", first)["status"] == "done"
        assert settled(store, "bob", second)["status"] == "done"
        assert settled(store, "carol", third)["status"] == "cancelled"
        assert settled(store, "dave", fourth)["status"] == "done"
        assert not queued_ran.is_set()
        assert activity["peak"] == 2
    finally:
        release.set()
        store.shutdown(wait=True)


def test_inline_and_jobs_share_user_and_physical_capacity():
    store = ChatJobStore(max_running=1, max_queued=1)
    ran = threading.Event()
    try:
        with store.inline_turn("alice"):
            with pytest.raises(APIError) as busy:
                store.start("alice", lambda emit: {})
            assert busy.value.code == "CONFLICT"
            with pytest.raises(APIError) as full:
                with store.inline_turn("bob"):
                    pass
            assert full.value.status == 429
            key = store.start("bob", lambda emit: ran.set())
            assert not ran.wait(0.05)
            assert store.poll("bob", key)["queued"] is True
        assert settled(store, "bob", key)["status"] == "done"
        assert ran.is_set()
    finally:
        store.shutdown(wait=True)


def test_simultaneous_burst_has_bounded_workers_and_admission():
    store = ChatJobStore(max_running=4, max_queued=8)
    release = threading.Event()
    lock = threading.Lock()
    activity = {"active": 0, "peak": 0}

    def run(emit):
        with lock:
            activity["active"] += 1
            activity["peak"] = max(activity["peak"], activity["active"])
        assert release.wait(3)
        with lock:
            activity["active"] -= 1
        return {}

    def submit(index):
        owner = f"synthetic-{index}"
        try:
            return owner, store.start(owner, run)
        except APIError as exc:
            assert exc.status == 429
            return None

    try:
        with ThreadPoolExecutor(max_workers=16) as clients:
            results = list(clients.map(submit, range(48)))
        accepted = [result for result in results if result]
        assert len(accepted) == 12
        assert len(store._executor._threads) == 4
        assert len(store._accounts) == 12
        release.set()
        for owner, key in accepted:
            assert settled(store, owner, key)["status"] == "done"
        assert activity["peak"] <= 4
        assert not store._accounts
    finally:
        release.set()
        store.shutdown(wait=True)


def test_stream_lease_burst_rejects_before_thread_creation():
    store = ChatJobStore(max_running=4, max_queued=8)
    leases = []

    def admit(index):
        try:
            return store.reserve_stream_turn(f"stream-{index}")
        except APIError as exc:
            assert exc.status == 429
            return None

    try:
        with ThreadPoolExecutor(max_workers=24) as clients:
            leases = [lease for lease in clients.map(admit, range(48)) if lease]
        assert len(leases) == 12
        assert len(store._accounts) == 12
        assert len(store._executor._threads) == 0
        for lease in leases:
            lease()
        assert not store._accounts
        with store.inline_turn("after-release"):
            assert store.account_busy("after-release")
    finally:
        for lease in leases:
            lease()
        store.shutdown(wait=True)


def test_two_hundred_outstanding_streams_use_fixed_worker_pool():
    store = ChatJobStore(max_running=8, max_queued=192)
    release = threading.Event()
    done = threading.Event()
    lock = threading.Lock()
    completed = [0]
    leases = []

    def work(lease):
        try:
            assert release.wait(5)
        finally:
            lease()
            with lock:
                completed[0] += 1
                if completed[0] == 200:
                    done.set()

    try:
        for index in range(200):
            lease = store.reserve_stream_turn(f'load-{index}')
            leases.append(lease)
            store.submit_stream(lambda lease=lease: work(lease))
        with pytest.raises(APIError) as full:
            store.reserve_stream_turn('load-201')
        assert full.value.status == 429
        assert len(store._accounts) == 200
        assert len(store._executor._threads) <= 8
        release.set()
        assert done.wait(15)
        assert not store._accounts
    finally:
        release.set()
        store.shutdown(wait=True)


def test_two_hundred_http_chat_jobs_complete_without_cross_user_results(monkeypatch):
    """Cost-free HTTP transport/load gate with 200 isolated synthetic users."""
    store = ChatJobStore(max_running=8, max_queued=192, max_completed=256)
    import server.chat_jobs
    monkeypatch.setattr(server.chat_jobs, 'get_chat_job_store', lambda: store)

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            owner = self.path.removeprefix('/jobs/')
            try:
                job_id = store.start(owner, lambda emit: {'owner': owner})
                status, payload = 202, {'job_id': job_id}
            except APIError as exc:
                status, payload = exc.status, {'code': exc.code}
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            _, _, owner, job_id = self.path.split('/')
            try:
                payload = store.poll(owner, job_id)
                status = 200
            except APIError as exc:
                payload, status = {'code': exc.code}, exc.status
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = app.BoundedThreadingHTTPServer(('127.0.0.1', 0), Handler, max_request_threads=128)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    timings = []
    timing_lock = threading.Lock()

    def request(method, path):
        connection = HTTPConnection('127.0.0.1', server.server_port, timeout=10)
        try:
            connection.request(method, path)
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def one_user(index):
        started = time.monotonic()
        owner = f'load-{index}'
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            try:
                status, payload = request('POST', f'/jobs/{owner}')
            except (OSError, TimeoutError):
                time.sleep(.02)
                continue
            if status == 202:
                break
            assert status in (429, 503), (status, payload)
            time.sleep(.02)
        else:
            raise AssertionError(f'HTTP admission deadline exceeded: {owner}')
        job_id = payload['job_id']
        while time.monotonic() < deadline:
            status, result = request('GET', f'/poll/{owner}/{job_id}')
            assert status == 200
            if result['status'] == 'done':
                assert result['result']['owner'] == owner
                with timing_lock:
                    timings.append(time.monotonic() - started)
                return
            time.sleep(.02)
        raise AssertionError(f'HTTP completion deadline exceeded: {owner}')

    try:
        with ThreadPoolExecutor(max_workers=200) as clients:
            list(clients.map(one_user, range(200)))
        assert len(store._executor._threads) <= 8
        assert not store._accounts
        assert len(timings) == 200
        ordered = sorted(timings)
        print(f'HTTP synthetic 200/200 completed; p95={ordered[189]:.3f}s; '
              f'max={ordered[-1]:.3f}s; workers={len(store._executor._threads)}')
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_http_202_does_not_wait_for_external_geolocation(monkeypatch):
    import llm
    import llm.user_keys
    import server.chat_jobs
    import server.middleware.audit
    import utils.geolocate

    store = ChatJobStore(max_running=1)
    entered, release = threading.Event(), threading.Event()
    seen = []

    def geolocate(handler, user_id):
        seen.append(handler)
        entered.set()
        assert release.wait(3)
        return SimpleNamespace(to_dict=lambda: {"source": "synthetic"})

    monkeypatch.setattr(llm.user_keys, "has_key", lambda user: True)
    monkeypatch.setattr(llm, "is_mock_mode", lambda: False)
    monkeypatch.setattr(server.chat_jobs, "get_chat_job_store", lambda: store)
    monkeypatch.setattr(utils.geolocate, "best_location", geolocate)
    monkeypatch.setattr(server.middleware.audit, "record_audit", lambda **kw: None)
    agent = SimpleNamespace(chat_enhanced=lambda *a, **kw: SimpleNamespace(message="ok"))
    response = []
    handler = SimpleNamespace(current_user={"user_id": "alice"}, agent=agent,
                              headers={"User-Agent": "test"}, client_address=("127.0.0.1", 1),
                              send_json=lambda data, status=200: response.append((status, data)))
    registry = RouterRegistry()
    register_chat_routes(registry)
    try:
        start = registry.find("POST", "/api/chat/jobs").handler
        start(handler, {"message": "question"})
        assert response[0][0] == 202
        assert entered.wait(2)
        assert seen[0] is not handler
        with pytest.raises(APIError) as conflict:
            registry.find("POST", "/api/chat/enhanced").handler(handler, {"message": "another"})
        assert conflict.value.code == "CONFLICT"
        release.set()
        assert settled(store, "alice", response[0][1]["job_id"])["status"] == "done"
    finally:
        release.set()
        store.shutdown(wait=True)


def test_main_lazy_initialization_is_once_under_simultaneous_first_requests(monkeypatch):
    # Execute the actual function bodies without main.py's environment/CWD,
    # stdout wrapping or server startup side effects.
    source = Path(__file__).resolve().parents[1] / "src" / "main.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    functions = [node for node in tree.body if isinstance(node, ast.FunctionDef)
                 and node.name in {"get_agent", "_initialize_agent"}]
    namespace = {"agent_instance": None, "_agent_init_lock": threading.Lock(), "os": os}
    exec(compile(ast.Module(body=functions, type_ignores=[]), str(source), "exec"), namespace)
    calls = []
    started, release = threading.Event(), threading.Event()

    def create(**kw):
        calls.append(kw)
        started.set()
        assert release.wait(2)
        return SimpleNamespace(langgraph_agent=None)

    monkeypatch.setitem(sys.modules, "agent.core", SimpleNamespace(GreenAgent=create))
    monkeypatch.setenv("USE_LANGGRAPH", "false")
    with ThreadPoolExecutor(max_workers=16) as clients:
        futures = [clients.submit(namespace["get_agent"]) for _ in range(16)]
        assert started.wait(2)
        release.set()
        agents = [future.result(timeout=2) for future in futures]
    assert len(calls) == 1
    assert all(agent is agents[0] for agent in agents)


def test_server_saturation_rejects_before_spawning_thread(monkeypatch):
    entered, release = threading.Event(), threading.Event()
    shutdown = []
    import server.chat_jobs
    monkeypatch.setattr(server.chat_jobs, "get_chat_job_store",
                        lambda: SimpleNamespace(shutdown=lambda **kw: shutdown.append(kw)))

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/slow":
                entered.set()
                assert release.wait(3)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ready")

        def log_message(self, *a):
            pass

    server = app.BoundedThreadingHTTPServer(("127.0.0.1", 0), Handler, max_request_threads=1)
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()

    def request(path):
        connection = HTTPConnection("127.0.0.1", server.server_port, timeout=2)
        try:
            connection.request("GET", path)
            response = connection.getresponse()
            return response.status, response.getheader("Retry-After"), response.read()
        finally:
            connection.close()

    try:
        with ThreadPoolExecutor(max_workers=1) as clients:
            slow = clients.submit(request, "/slow")
            assert entered.wait(2)
            status, retry_after, body = request("/ready")
            assert status == 503 and retry_after == "2"
            assert b"DEPENDENCY_DOWN" in body
            release.set()
            assert slow.result(timeout=2)[0] == 200
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            if request("/ready")[0] == 200:
                break
        else:
            raise AssertionError("Request capacity was not released")
    finally:
        release.set()
        server.shutdown()
        server.server_close()
        server_thread.join(timeout=2)
    assert shutdown == [{"wait": False}]


def test_health_http_is_responsive_when_chat_workers_and_queue_are_full(monkeypatch):
    store = ChatJobStore(max_running=1, max_queued=1)
    entered, release = threading.Event(), threading.Event()
    import server.chat_jobs
    monkeypatch.setattr(server.chat_jobs, "get_chat_job_store", lambda: store)

    def slow(emit):
        entered.set()
        assert release.wait(3)
        return {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ready")

        def log_message(self, *a):
            pass

    server = app.BoundedThreadingHTTPServer(("127.0.0.1", 0), Handler, max_request_threads=4)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        first = store.start("alice", slow)
        assert entered.wait(2)
        second = store.start("bob", lambda emit: {})
        with pytest.raises(APIError) as full:
            store.start("carol", lambda emit: {})
        assert full.value.status == 429
        connection = HTTPConnection("127.0.0.1", server.server_port, timeout=1)
        try:
            connection.request("GET", "/api/ready")
            assert connection.getresponse().status == 200
        finally:
            connection.close()
        release.set()
        assert settled(store, "alice", first)["status"] == "done"
        assert settled(store, "bob", second)["status"] == "done"
    finally:
        release.set()
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        store.shutdown(wait=True)

def test_short_surge_waits_once_then_rejects_until_cooldown(monkeypatch):
    # The accept loop waits only for short bursts, and always takes a free slot.
    from unittest.mock import Mock, call
    server = object.__new__(app.BoundedThreadingHTTPServer)
    server._request_slots = Mock()
    server._request_slots.acquire.side_effect = [False, True, False, False, False, True, False, True]
    server._reject_until = 0
    now = [10.0]
    monkeypatch.setattr(app, "time", SimpleNamespace(monotonic=lambda: now[0]))
    assert server._acquire_request_slot()
    assert not server._acquire_request_slot()
    assert not server._acquire_request_slot()
    assert server._acquire_request_slot()
    now[0] += 1
    assert server._acquire_request_slot()
    immediate, wait = call(blocking=False), call(timeout=0.35)
    assert server._request_slots.acquire.call_args_list == [
        immediate, wait, immediate, wait, immediate, immediate, immediate, wait]

