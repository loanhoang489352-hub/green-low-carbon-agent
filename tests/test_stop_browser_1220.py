"""Loopback HTTP, production runs handlers and worker, synthetic identity and agent."""
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"


@pytest.mark.parametrize("scenario", ["cancel", "lost", "done", "no_delta", "reload", "child", "offline", "late", "empty_retry", "empty_reload"])
def test_browser_stop(tmp_path, monkeypatch, scenario):
    sync = pytest.importorskip("playwright.sync_api")
    import server.app as app
    import server.stream_runs as runs
    import server.routers.chat as chat
    import llm.user_keys
    from server.router import get_registry, reset_registry
    from server.routers.runs import register_run_routes

    # Independent simulated users on loopback must not consume each other's
    # sliding-window allowance. Keep production thresholds and middleware.
    from server.middleware import rate_limit
    monkeypatch.setattr(rate_limit, "_default_limiter", None)
    store = runs.StreamRunStore(tmp_path / "runs.db")
    monkeypatch.setattr(runs, "_store", store)
    monkeypatch.setattr(app, "is_auth_enabled", lambda: True)
    monkeypatch.setattr(llm.user_keys, "has_key", lambda uid: True)
    monkeypatch.setattr(chat, "request_location", lambda *args: None)
    retry_child = scenario in ("empty_retry", "empty_reload")
    if scenario == "child" or retry_child:
        import server.conversation_archive as archive
        import agent.conversation_store as conversations
        monkeypatch.setattr(archive, "check_archived_owner", lambda *_: None)
        monkeypatch.setattr(conversations, "get_conversation_store",
                            lambda: SimpleNamespace(assert_owner=lambda *_: None))
        parent, _ = store.start_run("test-user", "original", dict(message="hi", conversation_id="cid"))
        store.update_run(parent, status='running')
        store.append_delta(parent, "parent text")
        store.finish_run(parent, "cancelled")
    reset_registry()
    register_run_routes(get_registry())
    entered, release = threading.Event(), threading.Event()
    delayed = threading.Event()
    requests = []
    receipts = []
    attempts = []

    class Agent:
        def chat_enhanced(self, uid, message, cid, on_delta, **kwargs):
            if retry_child:
                attempts.append(runs.continuation_history(uid, cid))
                if len(attempts) == 1:
                    raise RuntimeError("synthetic before first token")
                return SimpleNamespace(message="合成续写完成", conversation_id=cid)
            if scenario == "cancel":
                trace = kwargs["trace"]
                parent_step = trace.start("travel_planning", "出行核验")
                with trace.children_of(parent_step):
                    first = trace.start("tool", "核对路线")
                    second = trace.start("graph", "核对资料")
                    trace.finish(second, {"summary": "没有可用证据"}, status="error")
                    trace.finish(first, {"summary": "已核对"})
                trace.finish(parent_step)
            on_delta("partial")
            entered.set()
            assert release.wait(20)
            if scenario not in ("done", "no_delta"):
                on_delta("late")
            # Only an acknowledged prior save is allowed to win a late stop.
            return SimpleNamespace(message="finished", conversation_id="synthetic",
                personalization_info={"conversation_commit": {"saved": scenario == "done"}})

    class Handler(app.RoutedRequestHandler):
        agent = Agent()
        _auth_account_mgr = SimpleNamespace(verify_token=lambda *_: {"user_id": "test-user"})

        def _dispatch(self, method):
            requests.append((method, self.path))
            super()._dispatch(method)

        def send_json(self, data, status=200):
            if status == 202 and scenario in ("late", "child"):
                delayed.wait(10)
            if self.path == "/api/runs" and status == 202 and scenario == "lost":
                release.wait(15)
                self.close_connection = True
                return
            if self.path.endswith("/cancel"):
                receipts.append(data["status"])
            super().send_json(data, status)

    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    origin = f"http://127.0.0.1:{http.server_port}"

    def route(r):
        path = urlsplit(r.request.url).path
        if not r.request.url.startswith(origin + "/"):
            return r.abort()
        if path == "/api/runs" or path.startswith("/api/runs/"):
            if scenario in ("late", "child") and path.endswith("/lookup"):
                delayed.set()
                return r.abort()
            if scenario == "offline" and path.count("/") == 3 and r.request.method == "GET" and not release.is_set():
                return r.abort()
            return r.continue_()
        if not path.startswith("/api/"):
            asset = WEB / (Path(path).name or "index.html")
            return r.fulfill(path=asset) if asset.is_file() else r.fulfill(status=404)
        data = {
            "/api/auth/check": dict(valid=True, username="测试用户", user_id="test-user"),
            "/api/chat/capabilities": dict(transport="polling", runs=True),
            "/api/conversations": dict(conversations=[]),
            "/api/models": dict(models=[]),
        }
        r.fulfill(json=data.get(path, {}))

    try:
        with sync.sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page()
            page.set_default_timeout(8000)
            page.route("**/*", route)
            page.add_init_script("""for (const k of ['session','account','user'])
                localStorage.setItem('green_agent_'+k+'_id','test-'+k)""")
            page.goto(origin)
            page.wait_for_function("() => isRegistered && !!sessionId")
            if scenario == "child" or retry_child:
                page.evaluate("id => { void continueStreamRun(id); }", parent)
            else:
                page.fill("#message-input", "test")
                page.click(".send-btn")
            if retry_child:
                page.wait_for_function("() => !_isSending && document.body.innerText.includes('接续失败')")
                assert len(attempts) == 1
                assert "parent text" not in page.evaluate("() => JSON.stringify(sessionStorage)")
                if scenario == "empty_reload":
                    page.reload()
                page.locator(".resume-stream").click(timeout=4000)
                page.wait_for_function("() => !_isSending && document.body.innerText.includes('合成续写完成')")
                assert len(attempts) == 2 and attempts[0] == attempts[1]
                assert [row['content'] for row in attempts[1]] == ["hi", "parent text"]
                assert len([url for method, url in requests if method == "POST" and url.endswith("/continue")]) == 2
                assert not page.locator(".resume-stream").count()
                browser.close()
                return
            page.wait_for_function("() => !!_activeStreamRun")
            if scenario not in ("lost", "late", "child"):
                page.wait_for_function("() => _activeStreamRun?.partialText === 'partial'")
            assert entered.wait(3), requests
            if scenario == "cancel":
                panel = page.locator(".trace-panel.live")
                panel.locator(":scope > summary").click()
                assert panel.locator(".trace-children > .trace-row").count() == 2
                assert "子步骤完成 1/2" in panel.inner_text() and "失败 1" in panel.inner_text()
                assert "准备本轮处理" not in panel.inner_text()
            if scenario == "reload":
                page.reload()
                page.click(".resume-stream")
                page.wait_for_function("() => _activeStreamRun?.partialText === 'partial'")
            with page.expect_response("**/cancel") as response:
                page.click("#stop-btn")
            assert response.value.status == 200
            page.wait_for_function("() => !_isSending && document.body.innerText.includes('状态未确认')")
            cancel = [p for m, p in requests if p.endswith("/cancel")]
            assert len(cancel) == 1 and receipts == ["cancelling"]
            sid = cancel[0].split("/")[3]
            assert store.get_run(sid)["status"] == "running"
            assert store.cancel_event(sid).is_set()
            if scenario == "offline":
                page.wait_for_timeout(5300)
                assert "状态未确认" in page.inner_text("#chat-container")
            release.set()
            if scenario == "offline":
                page.reload()
            notice = "服务端已完成" if scenario == "done" else "服务端已停止"
            page.wait_for_function("s => document.body.innerText.includes(s)", arg=notice)
            assert store.get_run(sid)["status"] == ("done" if scenario == "done" else "cancelled")
            assert requests.count(("POST", "/api/runs")) == int(scenario != "child")
            if scenario == "child":
                assert sid != parent and store.find_stream_id("test-user", "continue:" + parent) == sid
            elif scenario == "late":
                assert delayed.is_set()
            elif scenario == "lost":
                assert ("POST", "/api/runs/lookup") in requests
            else:
                assert "partial" in page.inner_text("#chat-container")
            if scenario == "cancel":
                page.reload()
                page.wait_for_function("s => document.body.innerText.includes(s)", arg=notice)
            browser.close()
    finally:
        release.set()
        delayed.set()
        http.shutdown()
        http.server_close()
        reset_registry()

