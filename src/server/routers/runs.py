"""
持久化流式运行路由(Runs)—— 断了能续 / 续了不重 / 重了不卡

端点:
  POST /api/runs                 开始一轮(幂等:同一 client_run_id 不会重复执行)
  GET  /api/runs/<id>            运行快照(状态/阶段/已产出正文)
  GET  /api/runs/<id>/events     事件流
                                   · Accept: text/event-stream → SSE(带 id: seq,可按 after 续传)
                                   · Accept: application/json   → 轮询快照(同 after 语义)
  POST /api/runs/<id>/continue   续写(基于已产出的半截正文,不重跑已完成部分)
  POST /api/runs/<id>/cancel     中止
  GET  /api/stream/stats         流式运行监控

续传约定:
  客户端记住最后收到的 seq,重连时带 `?after=<seq>`(SSE 也会自动带 Last-Event-ID)。
  服务端按 seq 重放落盘事件 → 不丢、不重;客户端再按 seq 去重 → 双保险。
"""

from __future__ import annotations

import json
import queue
import secrets
import threading
import time
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse


_admission_lock = threading.RLock()


def register_run_routes(registry) -> None:
    """注册持久化流式运行路由"""

    from server.errors import APIError
    from server.identity import is_logged_in, resolve_user_id
    from server.routers.chat import command_kwargs, plan_action_kwargs
    from server.conversation_archive import check_archived_owner
    from agent.conversation_store import ConversationOwnershipError, get_conversation_store
    from server.stream_runs import (
        EVENT_ERROR,
        EVENT_RESULT,
        STATUS_CANCELLED,
        STATUS_DONE,
        STATUS_FAILED,
        STATUS_INTERRUPTED,
        STATUS_QUEUED,
        STATUS_RUNNING,
        get_hub,
        get_stream_store,
        spawn_run,
    )

    def _require_llm_key(user_id: str) -> None:
        """登录用户必须自带 key(与 /api/chat 一致),否则不烧服务端 token。"""
        try:
            from llm.user_keys import has_key

            if has_key(user_id):
                return
            from llm import is_mock_mode

            if is_mock_mode() is True:
                return
        except Exception:
            raise APIError('DEPENDENCY_DOWN', '暂时无法校验账号模型配置。') from None
        raise APIError(
            "FORBIDDEN",
            "请先在「设置」里配置你自己的 LLM API key —— 本服务各账号使用各自 key,不共享服务端 token。",
            reason_code="LLM_KEY_REQUIRED",
        )

    def _user_id(handler, data=None) -> str:
        user_id = resolve_user_id(handler, data or {})
        if not is_logged_in(handler) or not user_id or user_id == 'anonymous':
            raise APIError("UNAUTHORIZED", "需要登录")
        return str(user_id)

    def require_owner(conversation_id, user_id):
        try:
            # Check both the live owner and the durable record after a worker restart.
            get_conversation_store().assert_owner(conversation_id, user_id)
            check_archived_owner(user_id, conversation_id)
        except ConversationOwnershipError:
            raise APIError("FORBIDDEN", "无权访问该对话") from None

    # ---------- 开始一轮 ----------

    def runs_start(handler, data):
        user_id = _user_id(handler, data)
        message = data.get("message")
        if not isinstance(message, str) or not message.strip():
            raise APIError("BAD_REQUEST", "请输入消息。")
        if len(message) > 8000 or len(message.encode("utf-8")) > 32768:
            raise APIError("BODY_TOO_LARGE", "消息过长,请限制在 8000 字以内。")
        conversation_id = data.get("conversation_id")
        if conversation_id is not None and (
            not isinstance(conversation_id, str) or not conversation_id or len(conversation_id) > 128
        ):
            raise APIError("BAD_REQUEST", "conversation_id 格式错误。")

        if conversation_id:
            if data.get("start_new"):
                raise APIError("BAD_REQUEST", "新对话不能指定旧会话。")
            require_owner(conversation_id, user_id)
        action_kwargs = plan_action_kwargs(data)
        command_args = command_kwargs(data)
        _require_llm_key(user_id)

        # 幂等键:同一个 client_run_id 只跑一次(刷新页面/重试提交都不会二次烧 token)
        client_run_id = data.get("client_run_id")
        if isinstance(client_run_id, str) and client_run_id.startswith("continue:"):
            raise APIError("BAD_REQUEST", "无效的运行编号。")
        if not isinstance(client_run_id, str) or not client_run_id:
            client_run_id = "cr_" + secrets.token_urlsafe(16)
        client_run_id = client_run_id[:128]

        loc = data.get("location")
        if isinstance(loc, dict) and "lat" in loc and "lng" in loc:
            handler._browser_location = dict(loc)
        request = {
            "message": message,
            "conversation_id": conversation_id,
            "start_new": bool(data.get("start_new")),
            **action_kwargs,
            **command_args,
        }
        store = get_stream_store()

        # 幂等优先:同一 client_run_id 已在跑 → 直接复用,不要再报"上一条还在处理"
        with _admission_lock:
            stream_id, created = store.start_run(user_id, client_run_id, request)
            if not created:
                run = store.get_run(stream_id, user_id) or {}
                handler.send_json({"stream_id": stream_id,
                                   "status": run.get("status", STATUS_RUNNING),
                                   "cursor": store.last_seq(stream_id), "reused": True})
                return
            try:
                # Only the admitted worker may enrich location. Do not persist
                # browser coordinates, request headers or the handler in request_json.
                request["location_context"] = SimpleNamespace(
                    headers=dict(getattr(handler, "headers", {}) or {}),
                    client_address=getattr(handler, "client_address", None),
                    _browser_location=dict(getattr(handler, "_browser_location", {}) or {}),
                )
                # The execution lease is acquired before a 202 is returned.
                spawn_run(stream_id, user_id, request, lambda: handler.agent, store=store)
            except APIError:
                store.remove_run(stream_id)
                raise
            except Exception:
                store.remove_run(stream_id)
                raise APIError("DEPENDENCY_DOWN", "当前无法开始处理,请稍后发送。") from None

        handler.send_json(
            {"stream_id": stream_id, "status": STATUS_QUEUED, "cursor": 0, "reused": False},
            status=202,
        )

    # ---------- 事件流 ----------

    def _parse_stream_id(path: str) -> tuple:
        """从 /api/runs/<id>[/events|/continue|/cancel] 里解析出 (stream_id, action)。"""
        remainder = path.removeprefix("/api/runs/").strip("/")
        if not remainder:
            raise APIError("NOT_FOUND", "运行记录不存在。")
        parts = [p for p in remainder.split("/") if p]
        stream_id = parts[0]
        action = parts[1] if len(parts) > 1 else ""
        if len(stream_id) > 128 or "/" in stream_id:
            raise APIError("NOT_FOUND", "运行记录不存在。")
        return stream_id, action

    def _events_sse(handler, stream_id: str, after: int):
        store = get_stream_store()
        hub = get_hub()
        run = store.get_run(stream_id)
        if run is None:
            raise APIError("NOT_FOUND", "运行记录不存在或已过期。")

        handler.send_response(200)
        handler.send_header("Content-Type", "text/event-stream; charset=utf-8")
        handler.send_header("Content-Encoding", "identity")
        handler.send_header("Cache-Control", "no-cache, no-store")
        handler.send_header("Connection", "keep-alive")
        handler.send_header("X-Accel-Buffering", "no")
        handler.end_headers()

        # 先订阅再重放:避免"重放与实时之间"漏事件;重复的靠 seq 跳过。
        channel = hub.subscribe(stream_id)
        cursor = after
        store.bump("reconnects", 1)

        def write_frame(event_type: str, data: dict, seq: int) -> None:
            payload = json.dumps(data, ensure_ascii=False, default=str)
            frame = f"id: {seq}\nevent: {event_type}\ndata: {payload}\n\n"
            handler.wfile.write(frame.encode("utf-8"))
            handler.wfile.flush()

        def replay():
            nonlocal cursor
            # Freeze the upper bound so a slow subscriber can catch up even
            # while new events arrive. The live channel covers later entries.
            through = store.last_seq(stream_id)
            count = 0
            while cursor < through:
                events = store.events_since(stream_id, cursor)
                if not events:
                    break
                for event in events:
                    write_frame(event["type"], event["data"], event["seq"])
                    cursor = event["seq"]
                    count += 1
            if count:
                store.bump("replayed_events", count)

        try:
            replay()
            while True:
                current = store.get_run(stream_id) or {}
                status = current.get("status", STATUS_RUNNING)
                if status in (STATUS_DONE, STATUS_FAILED, STATUS_CANCELLED, STATUS_INTERRUPTED):
                    replay()
                    handler.wfile.write(b"event: end\ndata: {}\n\n")
                    handler.wfile.flush()
                    break
                try:
                    event = channel.get(timeout=10)
                except queue.Empty:
                    # 心跳:让中间代理不要掐断长连接
                    handler.wfile.write(b": heartbeat\n\n")
                    handler.wfile.flush()
                    continue
                if event.seq > cursor + 1:
                    # A slow subscriber can overrun the bounded in-memory queue.
                    replay()
                if event.seq <= cursor:
                    store.bump("duplicate_events_suppressed", 1)
                    continue
                write_frame(event.type, event.data, event.seq)
                cursor = event.seq
        except (BrokenPipeError, ConnectionResetError, OSError):
            # 客户端断开:本轮继续跑,重连后按 seq 续传
            pass
        finally:
            hub.unsubscribe(stream_id, channel)

    def _continuation_tail(run):
        """A retry may fail before its own first token. Keep its parent context server-side."""
        if run.get("status") not in (STATUS_INTERRUPTED, STATUS_FAILED, STATUS_CANCELLED):
            return ""
        req = run.get("request")
        if not isinstance(req, dict) or req.get("plan_action"):
            return ""
        partial = run.get("partial_text") or ""
        if not isinstance(partial, str):
            return ""
        prefix = ""
        if run.get("parent_stream_id"):
            prefix = req.get("continuation_prefix") or ""
            original = req.get("original_message")
            if (not isinstance(prefix, str) or not isinstance(original, str) or not original.strip()
                    or not run.get("conversation_id") or run["conversation_id"] != req.get("conversation_id")):
                return ""
        return (prefix[-4000:] + partial[-4000:])[-4000:]

    def _can_continue(run):
        return bool(run.get("conversation_id") and _continuation_tail(run).strip())

    def _events_json(handler, stream_id: str, after: int, wait_seconds: float = 0.0):
        store = get_stream_store()
        uid = _user_id(handler)
        run = store.snapshot(stream_id, uid)
        if run is None:
            raise APIError("NOT_FOUND", "运行记录不存在或已过期。")
        events = store.events_since(stream_id, after)
        status = run.get("status", STATUS_RUNNING)
        if not events and wait_seconds > 0 and status in (STATUS_QUEUED, STATUS_RUNNING):
            wait_cap = min(max(0.0, float(wait_seconds)), 15.0)
            hub = get_hub()
            q = hub.subscribe(stream_id)
            try:
                # Re-check after subscribing to close race window
                events = store.events_since(stream_id, after)
                if not events:
                    try:
                        q.get(timeout=wait_cap)
                    except queue.Empty:
                        pass
                    events = store.events_since(stream_id, after)
                    run = store.snapshot(stream_id, uid) or run
                    status = run.get("status", STATUS_RUNNING)
            finally:
                hub.unsubscribe(stream_id, q)
        cursor = events[-1]["seq"] if events else after
        handler.send_json(
            {
                "stream_id": stream_id,
                "status": status,
                "phase": run.get("phase", ""),
                "cursor": cursor,
                "has_more": cursor < run["cursor"],
                "events": events,
                "result": run.get("result") if status == STATUS_DONE else None,
                "error": run.get("error") if status == STATUS_FAILED else None,
                "partial_text": run.get("partial_text", ""),
                "can_continue": _can_continue(run),
            }
        )

    def runs_get(handler):
        user_id = _user_id(handler)
        parsed = urlparse(handler.path)
        stream_id, action = _parse_stream_id(parsed.path)
        store = get_stream_store()
        run = store.get_run(stream_id, user_id) if action else store.snapshot(stream_id, user_id)
        if run is None:
            raise APIError("NOT_FOUND", "运行记录不存在或已过期。")

        if action == "events":
            raw_after = parse_qs(parsed.query).get("after", ["0"])[0]
            header_after = (getattr(handler, "headers", {}) or {}).get("Last-Event-ID")
            try:
                after = int(raw_after)
            except (TypeError, ValueError):
                after = 0
            if header_after:
                try:
                    after = max(after, int(header_after))
                except (TypeError, ValueError):
                    pass
            accept = (getattr(handler, "headers", {}) or {}).get("Accept", "") or ""
            if "text/event-stream" in accept:
                _events_sse(handler, stream_id, max(0, after))
                return
            raw_wait = parse_qs(parsed.query).get("wait", ["0"])[0]
            try:
                wait_sec = float(raw_wait)
            except (TypeError, ValueError):
                wait_sec = 0.0
            _events_json(handler, stream_id, max(0, after), wait_seconds=wait_sec)
            return

        if action:
            raise APIError("NOT_FOUND", "未知的运行子路径。")

        handler.send_json(
            {
                "stream_id": stream_id,
                "status": run.get("status"),
                "phase": run.get("phase", ""),
                "cursor": run["cursor"],
                "conversation_id": run.get("conversation_id", ""),
                "can_continue": _can_continue(run),
                "partial_text": run.get("partial_text", ""),
                "result": run.get("result"),
                "error": run.get("error"),
                "attempt": run.get("attempt", 1),
                "created_at": run.get("created_at"),
                "finished_at": run.get("finished_at"),
            }
        )

    # ---------- 续写 / 中止 ----------

    def runs_post(handler, data):
        user_id = _user_id(handler, data)
        if urlparse(handler.path).path == "/api/runs/lookup":
            key = data.get("client_run_id")
            if not isinstance(key, str) or not 0 < len(key) <= 128:
                raise APIError("BAD_REQUEST", "无效的运行标识。")
            with _admission_lock:
                found = get_stream_store().find_stream_id(user_id, key)
            if not found:
                raise APIError("NOT_FOUND", "运行记录不存在或已过期。")
            handler.send_json({"stream_id": found})
            return
        parsed = urlparse(handler.path)
        stream_id, action = _parse_stream_id(parsed.path)
        store = get_stream_store()
        run = store.get_run(stream_id, user_id)
        if run is None:
            raise APIError("NOT_FOUND", "运行记录不存在或已过期。")

        if action == "cancel":
            cancelled = store.request_cancel(stream_id)
            if not cancelled:
                run = store.get_run(stream_id, user_id) or run
            handler.send_json(
                {"stream_id": stream_id, "status": "cancelling" if cancelled else run.get("status")}
            )
            return

        if action == "continue":
            if run.get("status") not in (STATUS_INTERRUPTED, STATUS_FAILED, STATUS_CANCELLED):
                raise APIError("CONFLICT", "仅中断的回答可以续写。")
            request = dict(run.get("request") or {})
            # Never fork a second blank conversation when continuing an interrupted stream
            resolved_cid = (
                run.get("conversation_id")
                or (run.get("result") or {}).get("conversation_id")
                or request.get("conversation_id")
            )
            if not resolved_cid or request.get("plan_action"):
                raise APIError("CONFLICT", "无法安全续写，请回到原对话核对当前方案。")
            tail = _continuation_tail(run)
            if not tail.strip():
                raise APIError("BAD_REQUEST", "本轮没有可续写的内容。")
            require_owner(resolved_cid, user_id)
            _require_llm_key(user_id)
            original = request.get("original_message") or request.get("message", "")
            # A continuation is a new text turn. Never replay a confirmation,
            # command id, location or a recursively growing continuation request.
            # Keep only a bounded same-owner tail, including earlier partial
            # generations. Each child still contains just its own new deltas.
            request = {
                "conversation_id": resolved_cid, "start_new": False,
                "original_message": original,
                "message": "请从上一轮回答中断处继续，不要重复已经输出的内容。",
                "continuation_prefix": tail,
            }
            client_run_id = f"continue:{stream_id}"
            with _admission_lock:
                new_id, created = store.start_run(user_id, client_run_id, request, parent_stream_id=stream_id)
                if not created:
                    child = store.get_run(new_id, user_id) or {}
                    handler.send_json({"stream_id": new_id, "status": child.get("status"), "reused": True})
                    return
                try:
                    spawn_run(new_id, user_id, request, lambda: handler.agent, store=store)
                except APIError:
                    store.remove_run(new_id)
                    raise
                except Exception:
                    store.remove_run(new_id)
                    raise APIError("DEPENDENCY_DOWN", "当前无法续写,请稍后重试。") from None
                store.bump("continuations", 1)
            handler.send_json(
                {"stream_id": new_id, "status": STATUS_QUEUED, "cursor": 0,
                 "continuation_of": stream_id, "reused": False},
                status=202,
            )
            return

        raise APIError("NOT_FOUND", "未知的运行子路径。")

    # ---------- 监控 ----------

    def stream_stats(handler):
        _user_id(handler)
        store = get_stream_store()
        handler.send_json({"ok": True, "metrics": {"stream": store.stats()}})

    registry.add_route("POST", "/api/runs", runs_start, auth_required=True,
                       description="开始一轮持久化流式运行(按 client_run_id 幂等)")
    registry.add_route("GET", "^/api/runs/", runs_get, auth_required=True,
                       description="读取运行快照/事件流(可按 after 续传)")
    registry.add_route("POST", "^/api/runs/", runs_post, auth_required=True,
                       description="续写或中止本轮运行")
    registry.add_route("GET", "/api/stream/stats", stream_stats, auth_required=True,
                       description="流式运行监控指标(并发/重连/重放/失败率)")


__all__ = ["register_run_routes"]
