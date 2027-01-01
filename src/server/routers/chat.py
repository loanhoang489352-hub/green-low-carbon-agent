"""
聊天路由 (P5-E: 改用 APIError 异常体系,异常不再泄栈)
"""

import json
import os
import threading
from asyncio import CancelledError
from functools import wraps
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse


from server.errors import APIError


def command_kwargs(data):
    from agent.commands import CommandInputError, fingerprint, validate_command_id

    if data.get('command_id') is None:
        return {}
    try:
        key = validate_command_id(data['command_id'])
        value = {name: data.get(name) for name in (
            'message', 'conversation_id', 'plan_action', 'location')}
        value['start_new'] = bool(data.get('start_new'))
        return {'command_id': key, 'command_fingerprint': fingerprint(value)}
    except CommandInputError as error:
        raise APIError('BAD_REQUEST', str(error)) from None

def plan_action_kwargs(data):
    action = data.get('plan_action')
    if action is None:
        return {}
    if data.get("start_new"):
        raise APIError("BAD_REQUEST", "方案操作必须使用原会话。")
    if isinstance(action, dict) and action.get('type') == 'travel_roads_continue':
        from agent.travel.road_continuation import CONTINUE_MESSAGE, normalize_action
        try:
            action = normalize_action(action)
            if (not isinstance(data.get('conversation_id'), str) or not 1 <= len(data['conversation_id']) <= 128
                    or data.get('message') != CONTINUE_MESSAGE or data.get('location') is not None
                    or data.get('start_new')):
                raise ValueError('invalid continuation context')
        except (ValueError, TypeError, KeyError):
            raise APIError('BAD_REQUEST', '补路参数无效，请使用当前行程引用及补路动作。') from None
        return {'plan_action':action}
    if isinstance(action, dict) and action.get('type') == 'energy_confirm':
        if (not data.get('conversation_id')
                or set(action) - {'type', 'plan_id'}
                or ('plan_id' in action and (not isinstance(action['plan_id'], str) or not 1 <= len(action['plan_id']) <= 80))):
            raise APIError('BAD_REQUEST', '节能方案确认参数无效。')
        return {'plan_action': dict(action)}
    if isinstance(action, dict) and action.get('type') in ('task_resume', 'task_dismiss'):
        if (not data.get('conversation_id')
                or set(action) - {'type', 'domain'}
                or action.get('domain') not in ('energy', 'travel')):
            raise APIError('BAD_REQUEST', '任务栈操作参数无效。')
        return {'plan_action': dict(action)}
    if isinstance(action, dict) and action.get('type') == 'travel_route_confirm':
        if (not data.get('conversation_id')
                or set(action) - {'type', 'mode', 'choice_id'}
                or ('choice_id' in action and (not isinstance(action['choice_id'], str)
                    or len(action['choice_id']) != 32 or not all(c in '0123456789abcdef' for c in action['choice_id'])))
                or ('mode' in action and (not isinstance(action['mode'], str) or not 1 <= len(action['mode']) <= 40))):
            raise APIError('BAD_REQUEST', '出行方案确认参数无效。')
        return {'plan_action': dict(action)}
    if isinstance(action, dict) and action.get('type') == 'travel_place_batch':
        choices = action.get('choices')
        if (not data.get('conversation_id')
                or set(action) != {'type', 'task_id', 'task_version', 'choices'}
                or type(action.get('task_version')) is not int or not 1 <= action['task_version'] <= 1000000
                or not isinstance(action.get('task_id'), str) or not 1 <= len(action['task_id']) <= 80
                or not isinstance(choices, list) or not 1 <= len(choices) <= 20
                or any(
                    not isinstance(ch, dict)
                    or set(ch) != {'day', 'place_index', 'poi_id'}
                    or type(ch.get('day')) is not int or not 1 <= ch['day'] <= 30
                    or type(ch.get('place_index')) is not int or not 1 <= ch['place_index'] <= 30
                    or not isinstance(ch.get('poi_id'), str) or not 1 <= len(ch['poi_id']) <= 80
                    for ch in choices
                )):
            raise APIError('BAD_REQUEST', '批量选站参数无效，请使用当前方案中的一键采纳按钮。')
        return {'plan_action': dict(action)}
    place = isinstance(action, dict) and action.get('type') == 'travel_place'
    hotel = isinstance(action, dict) and action.get('type') == 'travel_hotel'
    if (not data.get('conversation_id') or not (place or hotel)
            or set(action) != ({'type','task_id','task_version','day','place_index','poi_id'} if place
                               else {'type','task_id','task_version','hotel_id'})
            or any(type(action.get(k)) is not int or not 1 <= action[k] <= 1000000
                   for k in (('task_version','day','place_index') if place else ('task_version',)))
            or any(not isinstance(action.get(k), str) or not 1 <= len(action[k]) <= 80
                   for k in (('task_id','poi_id') if place else ('task_id','hotel_id')))):
        raise APIError('BAD_REQUEST','方案选择参数无效，请使用当前方案中的候选按钮。')
    return {'plan_action':dict(action)}

def request_location(handler, user_id, action_kwargs):
    if (action_kwargs.get('plan_action') or {}).get('type') == 'travel_roads_continue':
        return {}
    try:
        from utils.geolocate import best_location
        return best_location(handler=handler, user_id=user_id).to_dict()
    except Exception:
        return {}

def register_chat_routes(registry) -> None:
    """注册聊天相关路由"""

    from agent.trace import JobCancelled
    from agent.tool_runtime import RuntimeLimit
    from agent.llm_wait import public_wait_error
    from agent.conversation_store import ConversationOwnershipError
    from agent.routing.state_version import StateConflict, CONFLICT_MESSAGE
    from agent.commands import CommandConflict, CommandUnavailable, CommandInputError

    def _require_owner_conversation(handler, conv_id) -> None:
        """P0: 校验 conversation_id 属于当前登录用户(防水平越权)"""
        current = getattr(handler, "current_user", None) or {}
        if not current.get("user_id"):
            raise APIError("UNAUTHORIZED", "需要登录")
        try:
            store = handler.agent.conversation_store
            if hasattr(store, "assert_owner"):
                store.assert_owner(conv_id, current["user_id"])
        except ConversationOwnershipError:
            raise APIError("FORBIDDEN", "无权访问该对话")
        except APIError:
            raise
        except Exception:
            # 会话不在 store 中(如重启后仅存在于 SQLite):允许通过,由业务层兜底
            pass

    def _prepare_llm_context(handler, user_id) -> None:
        """P17: 登录用户用自己的 LLM key;无 key 且非强 mock → 阻断(不烧服务端 token)。

        匿名/游客不设上下文 → 走全局(owner 或 mock)行为。
        """
        current = getattr(handler, "current_user", None) or {}
        if not current.get("user_id"):
            return  # 匿名,保持现状
        from llm.user_keys import has_key

        if has_key(user_id):
            from llm.client import set_llm_user

            set_llm_user(user_id)
            return
        # 无 key 的登录用户
        from llm import is_mock_mode

        if is_mock_mode() is True:
            return  # 强 mock 不消耗真实 token,放行(便于开发/测试)
        raise APIError(
            "FORBIDDEN",
            "请先在「设置」里配置你自己的 LLM API key —— 本服务各账号使用各自 key,不共享服务端 token。",
        )

    def chat(handler, data):
        # 已登录用户强制用其账号 user_id(防止 body 冒充他人);匿名走 anonymous/temp_*
        current = getattr(handler, "current_user", None) or {}
        user_id = data.get("user_id", "anonymous")
        if current.get("user_id"):
            user_id = current["user_id"]
        elif not user_id or not (user_id == "anonymous" or user_id.startswith("temp_")):
            raise APIError("UNAUTHORIZED", "匿名对话需使用 anonymous 或 temp_ 前缀 user_id")
        message = data.get("message", "")
        conversation_id = data.get("conversation_id")

        if not message:
            raise APIError("BAD_REQUEST", "Message is required")

        action_kwargs = plan_action_kwargs(data)
        _prepare_llm_context(handler, user_id)
        loc = data.get('location')
        if isinstance(loc, dict) and 'lat' in loc and 'lng' in loc:
            handler._browser_location = dict(loc)
        location_info = request_location(handler, user_id, action_kwargs)

        try:
            response = handler.agent.chat_enhanced(
                user_id, message, conversation_id, user_location=location_info,
                start_new=bool(data.get('start_new')), **action_kwargs, **command_kwargs(data))
        except ConversationOwnershipError:
            raise APIError("FORBIDDEN", "无权访问该对话")
        # P6.S.3: 完整序列化(含 tool_result 让前端可渲染地图/天气/路线)
        handler.send_json(
            {
                "message": response.message,
                "conversation_id": response.conversation_id,
                "intent": response.intent if hasattr(response, "intent") else None,
                "suggestions": response.suggestions if hasattr(response, "suggestions") else [],
                "tool_result": response.tool_result if hasattr(response, "tool_result") else None,
                "personalization": getattr(response, 'personalization_info', None) or {},
                "trace": getattr(response, 'trace', []),
            }
        )

    def chat_enhanced(handler, data):
        # P0: 已鉴权端点,强制用登录身份,禁止 body 冒充他人 user_id
        # identity 统一走 server.identity.resolve_user_id(与节能端共用同一策略)
        from server.identity import resolve_user_id

        user_id = resolve_user_id(handler, data)
        message = data.get("message", "")
        conversation_id = data.get("conversation_id")

        if not message:
            raise APIError("BAD_REQUEST", "Message is required")

        action_kwargs = plan_action_kwargs(data)
        _prepare_llm_context(handler, user_id)

        # P6.S.22: 浏览器传入的 location(前端 navigator.geolocation) → handler._browser_location
        loc = data.get("location")
        if isinstance(loc, dict) and "lat" in loc and "lng" in loc:
            try:
                # Preserve GPS accuracy/time/coordinate system; best_location
                # validates the payload before it is used by route planning.
                handler._browser_location = dict(loc)
            except Exception:
                pass

        # 解析用户真实定位(浏览器精确坐标/IP/画像) → 传给 chat_enhanced,供出行规划消歧/起点
        location_info = request_location(handler, user_id, action_kwargs)

        try:
            response = handler.agent.chat_enhanced(
                user_id, message, conversation_id, user_location=location_info,
                start_new=bool(data.get("start_new")),
                **action_kwargs,
                **command_kwargs(data),
            )
        except ConversationOwnershipError:
            raise APIError("FORBIDDEN", "无权访问该对话")
        handler.send_json(
            {
                "message": response.message,
                "conversation_id": response.conversation_id,
                "intent": response.intent,
                "suggestions": response.suggestions,
                "knowledge_refs": response.knowledge_refs,
                "timestamp": response.timestamp,
                "personalization": response.personalization_info,
                "recommendations": response.recommendations,
                "profile_updates": response.profile_updates,
                "location": location_info,  # P6.S.22: 返定位来源供前端展示
                "tool_result": response.tool_result if hasattr(response, "tool_result") else None,  # P6.S.23
                "trace": getattr(response, "trace", []),  # 节点透明度:执行轨迹(意图/RAG/记忆/LLM/工具)
            }
        )

    def conversation_reset(handler, data):
        # P0: 需鉴权 + owner 校验(只能重置自己的对话)
        conv_id = data.get("conversation_id")
        if not conv_id:
            raise APIError("BAD_REQUEST", "conversation_id required")
        _require_owner_conversation(handler, conv_id)
        handler.agent.reset_conversation(conv_id)
        handler.send_json({"status": "success"})

    def conversations_list(handler):
        """2026-10: 列出**本人**的历史会话(供「历史对话」侧栏)。

        只按登录身份过滤,不接受 body/query 里的 user_id,避免越权列他人会话。
        """
        current = getattr(handler, "current_user", None) or {}
        if not current.get("user_id"):
            raise APIError("UNAUTHORIZED", "需要登录")
        user_id = str(current["user_id"])
        try:
            raw_limit = parse_qs(urlparse(handler.path).query).get("limit", ["30"])[0]
            limit = max(1, min(int(raw_limit), 100))
        except (TypeError, ValueError):
            limit = 30
        from server.conversation_archive import list_conversations

        items = list_conversations(user_id, limit=limit)
        handler.send_json({"conversations": items, "count": len(items)})

    def conversation_history(handler, data):
        from server.conversation_archive import read_history

        current = getattr(handler, 'current_user', None) or {}
        history = read_history(current.get('user_id'), data.get('conversation_id'))
        handler.send_json({"history": history})

    def recommendations(handler, data):
        from server.identity import resolve_user_id
        user_id = resolve_user_id(handler, data)
        profile = handler.agent.get_user_profile(user_id)
        from user_profile.personalized_recommender import PersonalizedRecommendationEngine

        engine = PersonalizedRecommendationEngine()
        recs = engine.generate_recommendations(profile, count=3)
        handler.send_json(
            {
                "recommendations": [
                    {
                        "action": r.action,
                        "category": r.category,
                        "reason": r.reason,
                        "carbon_saving": r.estimated_carbon_saving,
                        "difficulty": r.difficulty,
                        "impact": r.impact,
                        "examples": r.examples,
                    }
                    for r in recs
                ]
            }
        )

    def agent_react(handler, data):
        """Standalone execution awaits the durable Run/command contract."""
        raise APIError("DEPENDENCY_DOWN",
            "此独立执行入口尚未就绪，请使用增强聊天或实时执行轨迹入口。",
            reason_code="EXECUTION_PROTOCOL_NOT_READY")

    def chat_stream_sse(handler, data):
        """Standalone execution awaits the durable Run/command contract."""
        raise APIError("DEPENDENCY_DOWN",
            "此独立执行入口尚未就绪，请使用增强聊天或实时执行轨迹入口。",
            reason_code="EXECUTION_PROTOCOL_NOT_READY")

    def chat_trace_stream(handler, data):
        """P6.S.x: SSE 实时执行轨迹 — 后端逐步 push trace 事件,前端边收边渲染"思考过程"。
        复用 chat_enhanced(trace=实时trace),每 add/start/finish 一步就推一条 event:trace。
        """
        import json as _json
        from agent.trace import JobCancelled, Trace

        from server.identity import resolve_user_id
        user_id = resolve_user_id(handler, data)
        command_args = command_kwargs(data)
        message = data.get("message", "")
        conversation_id = data.get("conversation_id")
        action_kwargs = plan_action_kwargs(data)
        _prepare_llm_context(handler, user_id)

        # P6.S.22: 读 body 的 browser location 并存到 handler._browser_location,
        # 否则 best_location 拿不到浏览器精确坐标 → 会落到默认北京。与 /api/chat/enhanced 一致。
        try:
            loc = data.get("location")
            if isinstance(loc, dict) and "lat" in loc and "lng" in loc:
                handler._browser_location = dict(loc)
        except Exception:
            pass

        handler.send_response(200)
        handler.send_header("Content-Type", "text/event-stream; charset=utf-8")
        handler.send_header("Cache-Control", "no-cache")
        handler.send_header("X-Accel-Buffering", "no")
        handler.end_headers()

        cancel_event = threading.Event()

        def emit(event: str, payload: str):
            try:
                line = f"event: {event}\ndata: {payload}\n\n"
                handler.wfile.write(line.encode("utf-8"))
                handler.wfile.flush()
            except Exception:
                # 客户端断开(关页面/点停止):置位中止事件,让本轮尽快收尾,
                # 不要继续烧 LLM 额度。写失败本身仍吞掉,不能让异常冒到响应层。
                cancel_event.set()

        def on_step(entry):
            # 每记录一步,实时推给前端
            emit("trace", _json.dumps(entry, ensure_ascii=False, default=str))

        def on_delta(piece: str):
            # 真 token 流:正文增量单独走 event: delta,前端往同一气泡追加。
            emit("delta", _json.dumps({"text": piece}, ensure_ascii=False))

        live_trace = Trace(on_step=on_step)
        emit("start", _json.dumps({"user_id": user_id, "status": "thinking", "message": message}, ensure_ascii=False))
        # 解析用户真实定位(浏览器精确坐标/IP/画像) → 传给 chat_enhanced 供出行规划消歧/起点
        user_location = request_location(handler, user_id, action_kwargs)
        try:
            resp = handler.agent.chat_enhanced(
                user_id, message, conversation_id, trace=live_trace, user_location=user_location,
                start_new=bool(data.get("start_new")), on_delta=on_delta, cancel_event=cancel_event,
                **action_kwargs,
                **command_args,
            )
            emit(
                "done",
                _json.dumps(
                    {
                        "message": getattr(resp, "message", ""),
                        "conversation_id": getattr(resp, "conversation_id", conversation_id),
                        "intent": getattr(resp, "intent", "react"),
                        "suggestions": getattr(resp, "suggestions", []),
                        "knowledge_refs": getattr(resp, "knowledge_refs", []),
                        "recommendations": getattr(resp, "recommendations", []),
                        "tool_result": getattr(resp, "tool_result", None),
                        "location": getattr(resp, "personalization_info", {}).get("location"),
                        "personalization": getattr(resp, "personalization_info", {}),
                        "profile_updates": getattr(resp, "profile_updates", {}),
                        "trace": getattr(resp, "trace", []),
                    },
                    ensure_ascii=False,
                    default=str,
                ),
            )
        except (JobCancelled, CancelledError):
            # 客户端断开:不发 error(对面已经走了),直接收尾。
            emit("cancelled", "{}")
        except StateConflict:
            emit("error", _json.dumps({"error": CONFLICT_MESSAGE, "code": "CONFLICT"}, ensure_ascii=False))
        except CommandConflict as error:
            emit('error', _json.dumps({'error': str(error), 'code': 'CONFLICT'}, ensure_ascii=False))
        except CommandUnavailable as error:
            emit('error', _json.dumps({'error': str(error), 'code': 'DEPENDENCY_DOWN'}, ensure_ascii=False))
        except Exception as error:
            public = public_wait_error(error)
            payload = ({'error': public['message'], 'code': public['code'], 'may_still_run': public['may_still_run']}
                       if public else {"error": "本轮回答未能完成，请稍后重试。", "code": "INTERNAL"})
            emit("error", _json.dumps(payload, ensure_ascii=False))
        emit("end", "{}")

    def chat_capabilities(handler):
        """Only transport metadata is public; no configuration or credentials."""
        transport = os.environ.get("PUBLIC_CHAT_TRANSPORT", "sse").strip().lower()
        handler.send_json({
            "transport": "polling" if transport == "polling" else "sse",
            'commands_version': 1,
            # 持久化流式运行(可续传):前端据此选择 /api/runs 通道
            'runs': True,
        })

    def public_plan_get(handler):
        from server.public_plan_archive import read_public_plan
        current = getattr(handler, 'current_user', None) or {}
        handler.send_json(read_public_plan(current.get('user_id'), urlparse(handler.path).query))

    def public_plan_comparison_get(handler):
        from server.public_plan_archive import read_public_plan_comparison
        current = getattr(handler, 'current_user', None) or {}
        handler.send_json(read_public_plan_comparison(current.get('user_id'), urlparse(handler.path).query))

    def durable_run_cancel(handler, data):
        from server.run_cancellation import cancel_run
        current = getattr(handler, 'current_user', None) or {}
        handler.send_json(cancel_run(current.get('user_id'), data))

    def durable_admission_cancel(handler, data):
        from server.run_cancellation import cancel_admission
        current = getattr(handler, 'current_user', None) or {}
        handler.send_json(cancel_admission(current.get('user_id'), data))

    def chat_command_status(handler):
        from server.identity import resolve_user_id
        from agent.commands import read_command_status
        if not (getattr(handler, 'current_user', None) or {}).get('user_id'):
            raise APIError('UNAUTHORIZED', '需要登录')
        key = urlparse(handler.path).path.removeprefix('/api/chat/commands/')
        try:
            result = read_command_status(resolve_user_id(handler, {}), key)
        except CommandInputError as error:
            raise APIError('BAD_REQUEST', str(error)) from None
        except CommandUnavailable as error:
            raise APIError('DEPENDENCY_DOWN', str(error)) from None
        if result is None:
            raise APIError('NOT_FOUND', '本轮处理记录不存在或无法读取。')
        handler.send_json(result)

    def chat_job_start(handler, data):
        from server.chat_jobs import get_chat_job_store
        from server.identity import resolve_user_id
        from agent.trace import Trace
        from llm.client import set_llm_user

        if not (getattr(handler, "current_user", None) or {}).get("user_id"):
            raise APIError("UNAUTHORIZED", "需要登录")
        user_id = resolve_user_id(handler, data)
        message = data.get("message")
        if not isinstance(message, str) or not message.strip():
            raise APIError("BAD_REQUEST", "请输入消息。")
        if len(message) > 8000 or len(message.encode("utf-8")) > 32768:
            raise APIError("BODY_TOO_LARGE", "消息过长，请限制在 8000 字以内。")
        conversation_id = data.get("conversation_id")
        if conversation_id is not None and (
            not isinstance(conversation_id, str) or not conversation_id or len(conversation_id) > 128
        ):
            raise APIError("BAD_REQUEST", "conversation_id 格式错误。")
        if conversation_id:
            _require_owner_conversation(handler, conversation_id)
        # 2026-10:「+ 新对话」显式开新会话(不复用最近会话)
        start_new = bool(data.get("start_new"))
        action_kwargs = plan_action_kwargs(data)
        command_args = command_kwargs(data)
        try:
            _prepare_llm_context(handler, user_id)
        finally:
            set_llm_user(None)

        loc = data.get("location")
        if isinstance(loc, dict) and "lat" in loc and "lng" in loc:
            try:
                handler._browser_location = dict(loc)
            except (ValueError, TypeError):
                pass
        # Capture ordinary values before returning HTTP 202; the worker never
        # reads from or writes to the request handler/socket.
        location_context = SimpleNamespace(
            headers=dict(getattr(handler, "headers", {})),
            client_address=getattr(handler, "client_address", None),
            _browser_location=dict(getattr(handler, "_browser_location", {}) or {}),
        )
        agent = handler.agent
        from server.middleware.rate_limit import resolve_client_ip
        ip = resolve_client_ip(handler)
        user_agent = getattr(handler, "headers", {}).get("User-Agent")

        def run(on_step, on_delta=None, cancel_event=None):
            live_trace = Trace(on_step=on_step)
            # Provider calls for location enrichment also consume worker budget.
            # Do not hold the submitting HTTP request while external APIs reply.
            location_info = request_location(location_context, user_id, action_kwargs)
            resp = agent.chat_enhanced(
                user_id, message, conversation_id, trace=live_trace, user_location=location_info,
                start_new=start_new, on_delta=on_delta, cancel_event=cancel_event,
                **action_kwargs,
                **command_args,
            )
            return {
                "message": getattr(resp, "message", ""),
                "conversation_id": getattr(resp, "conversation_id", conversation_id),
                "intent": getattr(resp, "intent", "react"),
                "suggestions": getattr(resp, "suggestions", []),
                "knowledge_refs": getattr(resp, "knowledge_refs", []),
                "timestamp": getattr(resp, "timestamp", None),
                "recommendations": getattr(resp, "recommendations", []),
                "tool_result": getattr(resp, "tool_result", None),
                "location": location_info,
                "personalization": getattr(resp, "personalization_info", {}),
                "profile_updates": getattr(resp, "profile_updates", {}),
                "trace": getattr(resp, "trace", live_trace.to_dict()),
            }

        def audit(job_id, status):
            from server.middleware.audit import record_audit
            record_audit(action="chat.enhanced.completed", user_id=user_id, target=job_id,
                         ip=ip, user_agent=user_agent, status_code=status)

        admission = {'command': command_args} if command_args else {}
        job_id = get_chat_job_store().start(user_id, run, audit=audit, **admission)
        handler.send_json({"job_id": job_id, "status": "running"}, status=202)

    def chat_job_poll(handler):
        from server.chat_jobs import get_chat_job_store
        current = getattr(handler, "current_user", None) or {}
        if not current.get("user_id"):
            raise APIError("UNAUTHORIZED", "需要登录")
        parsed = urlparse(handler.path)
        job_id = parsed.path.removeprefix("/api/chat/jobs/")
        if not job_id or "/" in job_id or len(job_id) > 128:
            raise APIError("NOT_FOUND", "本轮处理记录不存在或已过期。")
        raw_after = parse_qs(parsed.query).get("after", ["0"])[0]
        try:
            after = int(raw_after)
            if after < 0 or after > 1000000000:
                raise ValueError
        except (TypeError, ValueError):
            raise APIError("BAD_REQUEST", "轮询游标格式错误。")
        handler.send_json(get_chat_job_store().poll(str(current["user_id"]), job_id, after))

    def chat_job_cancel(handler):
        """2026-10: 中止本轮(用户输错了想改)—— owner 校验,只停自己的 job。"""
        from server.chat_jobs import get_chat_job_store

        current = getattr(handler, "current_user", None) or {}
        if not current.get("user_id"):
            raise APIError("UNAUTHORIZED", "需要登录")
        job_id = urlparse(handler.path).path.removeprefix("/api/chat/jobs/").removesuffix("/cancel")
        if not job_id or "/" in job_id or len(job_id) > 128:
            raise APIError("NOT_FOUND", "本轮处理记录不存在或已过期。")
        cancelled = get_chat_job_store().cancel(str(current["user_id"]), job_id)
        handler.send_json({"job_id": job_id, "status": "cancelled" if cancelled else "not_running"})

    def bounded_turn(fn):
        @wraps(fn)
        def guarded(handler, data):
            from server.chat_jobs import get_chat_job_store
            from server.identity import resolve_user_id
            from llm.client import set_llm_user
            from agent.trace import JobCancelled

            message = data.get("message")
            if not isinstance(message, str) or not message.strip():
                raise APIError("BAD_REQUEST", "请输入消息。")
            if len(message) > 8000 or len(message.encode("utf-8")) > 32768:
                raise APIError("BODY_TOO_LARGE", "消息过长，请限制在 8000 字以内。")
            if data.get('command_id') is not None:
                if fn.__name__ not in ('chat', 'chat_enhanced', 'chat_trace_stream'):
                    raise APIError('BAD_REQUEST', '此入口不支持命令编号，请使用增强聊天入口。')
                command_kwargs(data)
            conv_id = data.get("conversation_id")
            if conv_id:
                _require_owner_conversation(handler, conv_id)
            user_id = resolve_user_id(handler, data)
            with get_chat_job_store().inline_turn(user_id):
                try:
                    return fn(handler, data)
                except (JobCancelled, CancelledError):
                    raise APIError('CONFLICT', '该请求已停止，不能重新执行；请查看历史记录或发送新的明确请求。',
                                   reason_code='COMMAND_CANCELLED') from None
                except StateConflict:
                    raise APIError("CONFLICT", CONFLICT_MESSAGE) from None
                except CommandConflict as error:
                    raise APIError('CONFLICT', str(error)) from None
                except CommandUnavailable as error:
                    raise APIError('DEPENDENCY_DOWN', str(error)) from None
                except CommandInputError as error:
                    raise APIError('BAD_REQUEST', str(error)) from None
                except RuntimeLimit as error:
                    public = public_wait_error(error)
                    if public:
                        raise APIError('DEPENDENCY_DOWN', public['message'],
                                       reason_code=public['code'], may_still_run=public['may_still_run']) from None
                    raise
                finally:
                    set_llm_user(None)
        return guarded

    chat = bounded_turn(chat)
    chat_enhanced = bounded_turn(chat_enhanced)
    chat_trace_stream = bounded_turn(chat_trace_stream)
    chat_stream_sse = bounded_turn(chat_stream_sse)
    agent_react = bounded_turn(agent_react)

    # P5-D 鉴权强制落地:
    #   - /api/chat 需鉴权(P17: 内测门禁 — 关闭匿名对话,必须注册/登录,防匿名烧额度)
    #   - /api/chat/enhanced 需鉴权(走 RAG + 个性化,涉及 user 隐私数据)
    #   - /api/recommendations 需鉴权(画像驱动,user 隐私)
    #   - /api/conversation/{id} 已在 profile.py 中注册为 True
    registry.add_route("POST", "/api/chat", chat, auth_required=True, description="基础聊天(需登录,内测门禁)")
    registry.add_route("GET", "/api/chat/capabilities", chat_capabilities, auth_required=False,
                       description="聊天传输及命令只读恢复能力元数据")
    registry.add_route('GET', '^/api/chat/commands/', chat_command_status, auth_required=True,
                       description='只读核对本人命令及已保存结果，不启动业务执行')
    registry.add_route('GET', '/api/travel/public-plan', public_plan_get, auth_required=True,
                       description='本账户final公共行程快照，只读')
    registry.add_route('GET', '/api/travel/public-plan-comparison', public_plan_comparison_get, auth_required=True,
                       description='本账户两个final公共行程版本比较，只读')
    registry.add_route('POST', '/api/agent/admission/cancel', durable_admission_cancel, auth_required=True)
    registry.add_route('POST', '/api/agent/run/cancel', durable_run_cancel, auth_required=True,
                       description='显式请求取消本人持久化Run，合作式停止，不回放或回滚已存产物')
    registry.add_route("POST", "/api/chat/jobs", chat_job_start, auth_required=True,
                       description="开始账号专属聊天任务")
    registry.add_route("GET", "^/api/chat/jobs/", chat_job_poll, auth_required=True,
                       description="轮询本人聊天执行过程与结果")
    registry.add_route("POST", "^/api/chat/jobs/", chat_job_cancel, auth_required=True,
                       description="中止本人正在处理的一轮(2026-10)")
    registry.add_route(
        "POST",
        "/api/chat/enhanced",
        chat_enhanced,
        auth_required=True,
        description="增强聊天(RAG+个性化,需鉴权)",
    )
    registry.add_route(
        "POST",
        "/api/conversation/reset",
        conversation_reset,
        auth_required=True,
        description="重置对话(需鉴权,P0 修复)",
    )
    registry.add_route(
        "POST",
        "/api/conversation/history",
        conversation_history,
        auth_required=True,
        description="对话历史(需鉴权,P0 修复)",
    )
    registry.add_route(
        "GET",
        "/api/conversations",
        conversations_list,
        auth_required=True,
        description="历史会话列表(仅本人,供历史对话侧栏)",
    )
    registry.add_route(
        "POST",
        "/api/recommendations",
        recommendations,
        auth_required=True,
        description="个性化推荐(画像驱动,需鉴权)",
    )
    registry.add_route(
        "POST",
        "/api/agent/react",
        agent_react,
        auth_required=True,
        description="P6.S.17: ReAct 测试 — LLM 自主选 tool(需鉴权,P0 修复防匿名烧额度)",
    )
    registry.add_route(
        "POST",
        "/api/chat/stream",
        chat_stream_sse,
        auth_required=True,
        description="P6.S.18: SSE 流式 chat(需鉴权,P0 修复防匿名烧额度)",
    )
    registry.add_route(
        "POST",
        "/api/chat/stream-trace",
        chat_trace_stream,
        auth_required=True,
        description="P6.S.x: SSE 实时执行轨迹(逐步 push trace,前端边收边渲染思考过程)",
    )
