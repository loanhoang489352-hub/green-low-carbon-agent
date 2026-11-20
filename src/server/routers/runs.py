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
from urllib.parse import parse_qs, urlparse


def register_run_routes(registry) -> None:
    """注册持久化流式运行路由"""

    from server.errors import APIError
    from server.identity import resolve_user_id
    from server.stream_runs import (
        EVENT_ERROR,
        EVENT_RESULT,
        STATUS_CANCELLED,
        STATUS_DONE,
        STATUS_FAILED,
        STATUS_INTERRUPTED,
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
            return
        raise APIError(
            "FORBIDDEN",
            "请先在「设置」里配置你自己的 LLM API key —— 本服务各账号使用各自 key,不共享服务端 token。",
            reason_code="LLM_KEY_REQUIRED",
        )

    def _user_id(handler, data=None) -> str:
        user_id = resolve_user_id(handler, data or {})
        if not user_id:
            raise APIError("UNAUTHORIZED", "需要登录")
        return str(user_id)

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

        _require_llm_key(user_id)

        # 幂等键:同一个 client_run_id 只跑一次(刷新页面/重试提交都不会二次烧 token)
        client_run_id = data.get("client_run_id")
        if not isinstance(client_run_id, str) or not client_run_id:
            client_run_id = "cr_" + secrets.token_urlsafe(16)
        client_run_id = client_run_id[:128]

        request = {
            "message": message,
            "conversation_id": conversation_id,
            "start_new": bool(data.get("start_new")),
            "location": data.get("location") or {},
            "plan_action": data.get("plan_action"),
        }
        store = get_stream_store()

        # 幂等优先:同一 client_run_id 已在跑 → 直接复用,不要再报"上一条还在处理"
        stream_id, created = store.start_run(user_id, client_run_id, request)
        if not created:
            run = store.get_run(stream_id, user_id) or {}
            handler.send_json(
                {
                    "stream_id": stream_id,
                    "status": run.get("status", STATUS_RUNNING),
                    "cursor": store.last_seq(stream_id),
                    "reused": True,
                }
            )
            return

        try:
            from server.chat_jobs import get_chat_job_store

            if get_chat_job_store().account_busy(user_id):
                store.remove_run(stream_id)
                raise APIError("CONFLICT", "上一条消息仍在处理或停止中,请等待其结束。", retry_after=2)
        except APIError:
            raise
        except Exception:
            pass

        try:
            # 传 getter 而不是实例:懒加载的 agent 首次构造很慢,不能挡住首包
            spawn_run(stream_id, user_id, request, lambda: handler.agent, store=store)
        except Exception:
            store.finish_run(
                stream_id,
                STATUS_FAILED,
                error={"code": "DEPENDENCY_DOWN", "message": "当前无法开始处理,请稍后发送。"},
            )
            raise APIError("DEPENDENCY_DOWN", "当前无法开始处理,请稍后发送。") from None

        handler.send_json(
            {"stream_id": stream_id, "status": STATUS_RUNNING, "cursor": 0, "reused": False},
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

        try:
            for event in store.events_since(stream_id, cursor):
                write_frame(event["type"], event["data"], event["seq"])
                cursor = event["seq"]
                store.bump("replayed_events", 1)

            while True:
                current = store.get_run(stream_id) or {}
                status = current.get("status", STATUS_RUNNING)
                if status in (STATUS_DONE, STATUS_FAILED, STATUS_CANCELLED, STATUS_INTERRUPTED):
                    # 终态:补齐落盘的最后几条事件后收尾
                    for event in store.events_since(stream_id, cursor):
                        write_frame(event["type"], event["data"], event["seq"])
                        cursor = event["seq"]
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

    def _events_json(handler, stream_id: str, after: int):
        store = get_stream_store()
        run = store.get_run(stream_id)
        if run is None:
            raise APIError("NOT_FOUND", "运行记录不存在或已过期。")
        events = store.events_since(stream_id, after)
        cursor = events[-1]["seq"] if events else after
        status = run.get("status", STATUS_RUNNING)
        handler.send_json(
            {
                "stream_id": stream_id,
                "status": status,
                "phase": run.get("phase", ""),
                "cursor": cursor,
                "events": events,
                "result": run.get("result") if status == STATUS_DONE else None,
                "error": run.get("error") if status == STATUS_FAILED else None,
                "partial_text": run.get("partial_text", ""),
                "can_continue": bool(
                    run.get("partial_text")
                    and status in (STATUS_INTERRUPTED, STATUS_FAILED, STATUS_CANCELLED)
                ),
            }
        )

    def runs_get(handler):
        user_id = _user_id(handler)
        parsed = urlparse(handler.path)
        stream_id, action = _parse_stream_id(parsed.path)
        store = get_stream_store()
        run = store.get_run(stream_id, user_id)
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
            _events_json(handler, stream_id, max(0, after))
            return

        if action:
            raise APIError("NOT_FOUND", "未知的运行子路径。")

        handler.send_json(
            {
                "stream_id": stream_id,
                "status": run.get("status"),
                "phase": run.get("phase", ""),
                "cursor": store.last_seq(stream_id),
                "conversation_id": run.get("conversation_id", ""),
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
        parsed = urlparse(handler.path)
        stream_id, action = _parse_stream_id(parsed.path)
        store = get_stream_store()
        run = store.get_run(stream_id, user_id)
        if run is None:
            raise APIError("NOT_FOUND", "运行记录不存在或已过期。")

        if action == "cancel":
            cancelled = store.request_cancel(stream_id)
            handler.send_json(
                {"stream_id": stream_id, "status": "cancelling" if cancelled else run.get("status")}
            )
            return

        if action == "continue":
            partial = run.get("partial_text") or ""
            if run.get("status") == STATUS_RUNNING:
                raise APIError("CONFLICT", "本轮还在进行中,无需续写。")
            if not partial:
                raise APIError("BAD_REQUEST", "本轮没有可续写的内容。")
            request = dict(run.get("request") or {})
            original = request.get("message", "")
            request["message"] = (
                f"{original}\n\n"
                "（上一轮回答被中断,以下是已经输出的部分）\n"
                f"{partial}\n\n"
                "请从中断处继续回答,不要重复已经输出的内容。"
            )
            request["continuation_prefix"] = partial
            client_run_id = f"{run.get('client_run_id', 'cr')}#c{run.get('attempt', 1)}"
            new_id, created = store.start_run(user_id, client_run_id, request, parent_stream_id=stream_id)
            if not created:
                handler.send_json({"stream_id": new_id, "status": run.get("status"), "reused": True})
                return
            store.bump("continuations", 1)
            spawn_run(new_id, user_id, request, lambda: handler.agent, store=store)
            handler.send_json(
                {"stream_id": new_id, "status": STATUS_RUNNING, "cursor": 0,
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
