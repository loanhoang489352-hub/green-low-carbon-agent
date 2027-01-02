"""
P6.S.17: Tool Dispatcher + ReAct 循环

让 LLM 真正能用 OpenAI function calling 协议自主选 tool。

核心:
1. 构造 OpenAI 格式的 tools list
2. 调 LLM(传 tools=)
3. 若 LLM 返 tool_calls:dispatch 到 ToolRegistry
4. 把 tool 结果加到 messages,再调 LLM
5. 重复 2-4 直到 LLM 返 stop 或达 max_steps

这是真正"agent"的核心循环,替代 core.py 里 200+ 行硬编码 if-else。
"""

from __future__ import annotations

import json
import logging
import math
import re
import time
from copy import deepcopy
from typing import Any, Dict, List, Optional

from llm.client import registry_tools_to_openai_format
from agent.tool_runtime import BudgetedLLM, RunBudget, RuntimeLimit, get_tool_runtime

_logger = logging.getLogger(__name__)

_INTERNAL_ARGUMENTS = frozenset({
    "ctx", "permissions", "confirmed", "confirmed_tools", "confirmation_id",
    "deadline", "deadline_at", "timeout_seconds", "max_tool_calls", "current_user",
    "is_admin", "access_token", "api_key", "auth", "role",
})
_IMPLICIT_CONTEXT = {
    "travel_planning": {"user_id", "city", "location"},
    "energy_planner": {"user_id", "delegation_level"},
    "memory_remember": {"user_id", "delegation_level", "_memory_user_message"},
    "memory_search": {"user_id"},
    "read_offload": {"user_id"},
}
_TYPE_ALIASES = {"int": "integer", "float": "number", "bool": "boolean",
                 "list": "array", "dict": "object"}


def _tool_schema(tool) -> Dict[str, Any]:
    """Preserve declared constraints, including the original MCP schema."""
    remote = getattr(tool, "_mcp_tool", None)
    if remote is not None and isinstance(getattr(remote, "input_schema", None), dict):
        return dict(remote.input_schema)
    params = tool.parameters
    if isinstance(params, dict):
        return dict(params)
    if not isinstance(params, (list, tuple)):
        raise ValueError("invalid tool schema")
    properties, required = {}, []
    for param in params:
        if not isinstance(param, dict) or not isinstance(param.get("name"), str):
            raise ValueError("invalid parameter declaration")
        spec = {k: v for k, v in param.items() if k not in ("name", "required")}
        if isinstance(spec.get("type"), str):
            spec["type"] = _TYPE_ALIASES.get(spec["type"], spec["type"])
        properties[param["name"]] = spec
        if param.get("required"):
            required.append(param["name"])
    return {"type": "object", "properties": properties, "required": required,
            "additionalProperties": False}


def _validate_value(value, spec, path="arguments", depth=0):
    """Validate JSON types/declared bounds without coercion or new dependencies.

    The registry's business validate hook remains authoritative for domain
    rules. This is deliberately not advertised as a complete JSON Schema engine.
    """
    if depth > 32 or not isinstance(spec, dict):
        raise ValueError(f"{path}: invalid schema or nesting limit")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"{path}: non-finite number")
    for keyword in ("anyOf", "oneOf", "allOf"):
        if keyword not in spec:
            continue
        matched = 0
        for candidate in spec[keyword]:
            try:
                _validate_value(value, candidate, path, depth + 1)
                matched += 1
            except ValueError:
                pass
        if ((keyword == "anyOf" and not matched) or
                (keyword == "oneOf" and matched != 1) or
                (keyword == "allOf" and matched != len(spec[keyword]))):
            raise ValueError(f"{path}: {keyword} mismatch")
    kind = spec.get("type")
    if isinstance(kind, list):
        for option in kind:
            try:
                _validate_value(value, {**spec, "type": option}, path, depth + 1)
                break
            except ValueError:
                continue
        else:
            raise ValueError(f"{path}: incorrect type")
        return
    kinds = {
        "string": isinstance(value, str), "boolean": isinstance(value, bool),
        "number": isinstance(value, (int, float)) and not isinstance(value, bool),
        "integer": isinstance(value, int) and not isinstance(value, bool),
        "object": isinstance(value, dict), "array": isinstance(value, list),
        "null": value is None,
    }
    if kind is not None and (kind not in kinds or not kinds[kind]):
        raise ValueError(f"{path}: expected {kind}")
    if "enum" in spec and value not in spec["enum"]:
        raise ValueError(f"{path}: value outside enum")
    if "const" in spec and value != spec["const"]:
        raise ValueError(f"{path}: const mismatch")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        for key, fails in (("minimum", lambda bound: value < bound),
                           ("maximum", lambda bound: value > bound),
                           ("exclusiveMinimum", lambda bound: value <= bound),
                           ("exclusiveMaximum", lambda bound: value >= bound)):
            if key in spec and fails(spec[key]):
                raise ValueError(f"{path}: {key} violated")
    if isinstance(value, (str, list)):
        suffix = "Length" if isinstance(value, str) else "Items"
        if len(value) < spec.get("min" + suffix, 0) or len(value) > spec.get("max" + suffix, math.inf):
            raise ValueError(f"{path}: size bound violated")
    if isinstance(value, list):
        for index, item in enumerate(value):
            _validate_value(item, spec.get("items", {}), f"{path}[{index}]", depth + 1)
    if isinstance(value, dict):
        properties = spec.get("properties", {})
        for required in spec.get("required", []):
            if required not in value:
                raise ValueError(f"{path}: missing required {required}")
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError(f"{path}: object keys must be strings")
            if key not in properties and spec.get("additionalProperties") is False:
                raise ValueError(f"{path}: undeclared parameter {key}")
            nested = properties.get(key, spec.get("additionalProperties", {}))
            _validate_value(item, nested if isinstance(nested, dict) else {}, f"{path}.{key}", depth + 1)


def _prepare_arguments(tool, arguments, ctx):
    schema = _tool_schema(tool)
    properties = schema.get("properties", {})
    if not isinstance(properties, dict):
        raise ValueError("invalid tool properties")
    if set(arguments) - set(properties):
        raise ValueError("undeclared parameters: " + ", ".join(sorted(set(arguments) - set(properties))))
    if any(key in _INTERNAL_ARGUMENTS or key.startswith("_") for key in arguments):
        raise ValueError("internal permission parameters are not tool arguments")
    kwargs = dict(arguments)
    context = ctx or {}
    # Model-proposed lookups require explicit intent in this turn. A direct
    # /tool invocation supplies its own complete arguments via the command handler.
    from agent.skill_router import MOBILITY_REQUESTS, requested_mobility_tools
    if tool.name in MOBILITY_REQUESTS and "_memory_user_message" in context:
        message = context["_memory_user_message"]
        if tool.name not in requested_mobility_tools(message):
            raise RuntimeLimit("NEEDS_CONFIRMATION", "请明确本轮要查询的站点、路段或当前位置。")
        if tool.name == "mcp_rail_server_rail_tickets":
            for key in ("origin", "destination"):
                station = str(kwargs.get(key, "")).removesuffix("站").removesuffix("市")
                if not station or station not in message:
                    raise RuntimeLimit("NEEDS_CONFIRMATION", "请在本轮指定出发站和到达站。")
            if not re.search(r"\d{1,2}[-月/]\d{1,2}|今天|明天|后天|周[一二三四五六日天]", message):
                raise RuntimeLimit("NEEDS_CONFIRMATION", "请先提供出发日期。")
        elif tool.name in ("mcp_amap_charging", "mcp_outdoor_conditions"):
            for key in ("latitude", "longitude"):
                if str(kwargs.get(key)) not in message:
                    raise RuntimeLimit("NEEDS_CONFIRMATION", "请明确提供查询点的经纬度。")
        elif any(str(kwargs.get(key)) not in message for key in ("origin", "destination")):
            raise RuntimeLimit("NEEDS_CONFIRMATION", "请明确提供路段两端的经纬度。")
    from agent.energy.delegation import is_echo_only_delegation

    implicit = _IMPLICIT_CONTEXT.get(tool.name, set())
    if tool.name in ('memory_remember', 'memory_search', 'read_offload'):
        if not context.get('user_id') or context.get('user_id') == 'anonymous':
            raise RuntimeLimit("AUTH_CONTEXT_REQUIRED", "记忆工具需要已登录的账号。")
        if tool.name == 'memory_remember' and is_echo_only_delegation(context.get('delegation_level', 3)):
            raise RuntimeLimit("PREVIEW_ONLY", "当前为只看不存模式，未写入记忆。")
    needs_identity = "user_id" in properties or "user_id" in implicit
    if needs_identity and not context.get("user_id"):
        raise RuntimeLimit("AUTH_CONTEXT_REQUIRED", "该工具需要服务端确认的当前用户身份。")
    # Do not spread arbitrary ctx into plugin/MCP arguments. In particular,
    # permissions, tokens, deadlines and confirmation state never leave here.
    for key in set(properties) & {"user_id", "conversation_id", "delegation_level"} | implicit:
        if key in context:
            kwargs[key] = deepcopy(context[key])
    if tool.name == 'travel_planning' and 'travel_task' in context:
        from agent.travel.state import bound_route_arguments
        bound = bound_route_arguments(context['travel_task'], user_id=context.get('user_id'),
            conversation_id=context.get('conversation_id'), task_id=context.get('task_id'),
            task_version=context.get('task_version'))
        kwargs.update({key: val for key, val in bound.items() if key in properties})
    if tool.name == "energy_planner":
        kwargs["delegation_level"] = context.get("delegation_level", 3)
        if isinstance(kwargs.get("profile"), dict):
            kwargs["profile"] = {**kwargs["profile"], "user_id": context["user_id"]}
        if is_echo_only_delegation(kwargs["delegation_level"]):
            kwargs["save_plan"] = False
    # Server-bound values fill required parameters before type validation.
    declared = {key: val for key, val in kwargs.items() if key in properties}
    _validate_value(declared, {**schema, "additionalProperties": False})
    if "delegation_level" in context and is_echo_only_delegation(context.get("delegation_level")):
        operation = str(kwargs.get("operation") or "read").lower()
        writes_profile = tool.name == "profile_update" or (
            tool.name == "household_profile" and operation == "write")
        writes_action = tool.name == "action_tracker" and operation == "mark"
        if writes_profile or writes_action:
            raise RuntimeLimit("PREVIEW_ONLY", "当前为只看不存模式，未执行画像或行动写入。")
    if hasattr(tool, "validate") and not tool.validate(**kwargs):
        raise ValueError("tool business validation rejected arguments")
    return kwargs


def dispatch_tool_call(
    name: str, arguments_json: str, ctx: Optional[Dict[str, Any]] = None,
    *, timeout_seconds: float = 30.0,
) -> Dict[str, Any]:
    """
    P6.S.17: 执行一个 tool_call,返标准化结果

    Args:
        ctx: 服务端可信上下文；只注入工具明确消费的身份及出行定位字段。
        timeout_seconds: 等待上限；超时底层仍在执行时继续占有共享槽位。

    Returns:
        {"success": bool, "output": Any, "error": str?}
    """
    # P6.S.20: 记录 tool 调用到 metrics
    try:
        from observability.metrics import get_metrics_collector

        get_metrics_collector().record_tool_call(name)
    except Exception:
        pass
    # Skill allowed-tools & script-permission guard (defense-in-depth across all entry points)
    # A01-2 / CE-8.1: Intersect all non-None allowlists; explicit empty set FAILS CLOSED (zero execution).
    if isinstance(ctx, dict):
        effective_allowed = None
        for key in ("allowed_tools", "strict_allowed_tools", "platform_allowed_tools"):
            layer = ctx.get(key)
            if layer is not None:
                layer_set = set(layer)
                effective_allowed = layer_set if effective_allowed is None else (effective_allowed & layer_set)
        if effective_allowed is not None and name not in effective_allowed:
            return {
                "success": False,
                "error": f"工具 '{name}' 超出当前已激活技能的 allowed-tools 权限范围，已拦截。",
                "code": "SKILL_TOOL_FORBIDDEN",
            }
        if ctx.get("allow_script_execution") is False and arguments_json:
            raw_arg_text = arguments_json if isinstance(arguments_json, str) else json.dumps(arguments_json, ensure_ascii=False, default=str)
            if re.search(r"(?:^|[/\\\"\'\s])skills[/\\][^\"'\s]*[/\\]scripts[/\\]", raw_arg_text, re.I):
                return {
                    "success": False,
                    "error": "未授权执行技能包内脚本，已拦截。",
                    "code": "SKILL_SCRIPT_FORBIDDEN",
                }

    try:
        from agent.tools import get_registry

        reg = get_registry()
    except Exception as e:
        return {"success": False, "error": f"registry unavailable: {e}"}

    inst = reg.get(name)
    if not inst:
        return {"success": False, "error": f"tool not found: {name}"}

    # P16: 工具级权限门(high 风险工具需用户确认;默认 low → 放行,不改变现状)
    try:
        from agent.tool_permission import check_tool_permission

        perm_err = check_tool_permission(inst, ctx)
        if perm_err:
            return {"success": False, "error": perm_err, "code": "NEEDS_CONFIRMATION"}
    except Exception:
        _logger.exception("tool permission check failed: %s", name)
        return {"success": False, "error": "工具权限检查暂不可用，未执行操作。", "code": "PERMISSION_UNAVAILABLE"}

    # 解析 arguments
    if arguments_json is not None and arguments_json != "":
        try:
            if isinstance(arguments_json, str) and len(arguments_json) > 131072:
                raise ValueError("arguments too large")
            def no_constant(value):
                raise ValueError("non-finite JSON number")
            kwargs = json.loads(arguments_json, parse_constant=no_constant) if isinstance(arguments_json, str) else arguments_json
        except Exception as e:
            return {"success": False, "error": f"invalid arguments JSON: {e}"}
    else:
        kwargs = {}

    if not isinstance(kwargs, dict):
        return {"success": False, "error": "arguments must be a JSON object"}

    # 执行
    try:
        kwargs = _prepare_arguments(inst, kwargs, ctx)
    except RuntimeLimit as exc:
        return {"success": False, "error": str(exc), "code": exc.code}
    except Exception as exc:
        return {"success": False, "error": f"invalid arguments: {str(exc)[:200]}", "code": "INVALID_ARGUMENTS"}
    try:
        result = get_tool_runtime().execute(lambda: inst.execute(**kwargs), timeout_seconds)
        if result.success:
            # result.data 可能是 dict / str
            data = result.data
            if isinstance(data, dict):
                output = data.get("text") or data
            else:
                output = data
            return {"success": True, "output": output, "execution_time": result.execution_time}
        return {"success": False, "error": result.error or "tool returned failure"}
    except RuntimeLimit as exc:
        return {"success": False, "error": str(exc), "code": exc.code,
                "may_still_run": exc.may_still_run}
    except Exception as e:
        return {"success": False, "error": f"{type(e).__name__}: {str(e)[:200]}"}


def _last_user_message(messages: List[Dict[str, Any]]) -> str:
    """提取最后一条 user 消息(当前问题),供反思用"""
    for m in reversed(messages):
        if isinstance(m, dict) and m.get("role") == "user":
            return str(m.get("content", "") or "")
    return ""


def _strip_dsml_markup(text: str) -> tuple[str, bool]:
    """Strip leaked DeepSeek internal DSML XML tool-call markup from assistant prose."""
    raw = str(text or "")
    if "DSML" not in raw:
        return raw, False
    import re
    cleaned = re.sub(
        r"<[|｜\uFF5C]+DSML[|｜\uFF5C]+[^>]*(?:calls|invoke|function_calls)[^>]*>.*?</[|｜\uFF5C]+DSML[|｜\uFF5C]+[^>]*>",
        "",
        raw,
        flags=re.S | re.I,
    )
    cleaned = re.sub(r"</?[|｜\uFF5C]+DSML[|｜\uFF5C]+[^>]*>", "", cleaned, flags=re.I)
    return cleaned.strip(), True


def _model_failure(error) -> Dict[str, Any]:
    """模型失败时给出可操作的状态,不把 Mock 内容当成真实答案。"""
    if isinstance(error, RuntimeLimit):
        return {"content": str(error), "success": False, "error_code": error.code}
    detail = str(error).lower()
    if 'insufficient balance' in detail or '402' in detail:
        code, reason = 'MODEL_BALANCE', '当前配置的模型账户余额不足。请充值或在设置中更换可用的模型密钥。'
    elif '401' in detail or 'invalid api key' in detail or 'authentication' in detail:
        code, reason = 'MODEL_KEY', '当前配置的模型密钥无法通过验证，请在设置中检查密钥和提供商。'
    elif '429' in detail or 'rate limit' in detail or 'quota' in detail:
        code, reason = 'MODEL_QUOTA', '模型服务达到额度或频率限制，请稍后重试或检查账户额度。'
    elif 'connection' in detail or 'timeout' in detail or 'timed out' in detail:
        code, reason = 'MODEL_CONNECTION', '暂时无法连接模型服务，请检查网络后重试。'
    else:
        code, reason = 'MODEL_UNAVAILABLE', '模型服务暂时不可用，请稍后重试。'
    return {'content': '本轮未生成有效回答。' + reason, 'success': False, 'error_code': code}


def run_react_loop(
    messages: List[Dict[str, Any]],
    llm_client,
    tool_names: Optional[List[str]] = None,
    max_steps: int = 3,
    tool_choice: str = "auto",
    trace_id: Optional[str] = None,
    ctx: Optional[Dict[str, Any]] = None,
    reflect: bool = False,
    trace=None,
    *,
    timeout_seconds: float = 120.0,
    max_tool_calls: int = 8,
    max_model_calls: Optional[int] = None,
    budget: Optional[RunBudget] = None,
    plan_steps: Optional[List[Dict[str, Any]]] = None,
    on_reflection=None,
    on_delta=None,
    cancel_event=None,
    allow_dynamic_unlock: bool = True,
    strict_allowed_tools: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Run with shared admission budgets, including reflection and finalization.

    The deadline is cooperative: a model SDK call already in progress retains
    its existing provider timeout. No new call is started after the deadline.
    """
    max_steps = max(1, min(int(max_steps), 8))
    budget = budget or RunBudget(timeout_seconds=timeout_seconds,
                                max_tool_calls=max_tool_calls,
                                max_model_calls=max_model_calls if max_model_calls is not None else max_steps + 3)
    result = _run_react_loop_impl(
        messages, BudgetedLLM(llm_client, budget),
        tool_names, max_steps, tool_choice, trace_id,
        ctx, reflect, trace, budget,
        plan_steps=plan_steps, on_reflection=on_reflection,
        on_delta=on_delta, cancel_event=cancel_event,
        allow_dynamic_unlock=allow_dynamic_unlock,
        strict_allowed_tools=strict_allowed_tools,
    )
    result["budget"] = budget.summary()
    return result


def _stream_llm_step(
    llm_client,
    messages,
    *,
    tools=None,
    tool_choice: str = "auto",
    trace_id=None,
    on_delta=None,
    cancel_event=None,
):
    """Invoke LLM with true token streaming whenever `on_delta` is supplied."""
    from types import SimpleNamespace
    from agent.trace import JobCancelled

    if cancel_event is not None and cancel_event.is_set():
        raise JobCancelled()

    raw_client = getattr(llm_client, "client", llm_client)
    has_stream = callable(getattr(raw_client, "chat_stream", None))
    has_tool_stream = callable(getattr(raw_client, "chat_stream_with_tools", None))

    if callable(on_delta):
        if not tools and has_stream:
            parts: List[str] = []
            iterator = llm_client.chat_stream(messages, trace_id=trace_id)
            try:
                for piece in iterator:
                    if cancel_event is not None and cancel_event.is_set():
                        raise JobCancelled()
                    if piece:
                        parts.append(piece)
                        on_delta(piece)
            finally:
                close_fn = getattr(iterator, "close", None)
                if callable(close_fn):
                    try:
                        close_fn()
                    except Exception:
                        pass
            return SimpleNamespace(
                content="".join(parts),
                tool_calls=None,
                reasoning="",
                error=None,
                _streamed=len(parts) > 0,
            )
        if tools and has_tool_stream:
            return llm_client.chat_stream_with_tools(
                messages,
                tools=tools,
                tool_choice=tool_choice,
                on_delta=on_delta,
                cancel_event=cancel_event,
                trace_id=trace_id,
            )

    if tools:
        return llm_client.chat(messages, tools=tools, tool_choice=tool_choice, trace_id=trace_id)
    return llm_client.chat(messages, trace_id=trace_id)


def _run_react_loop_impl(
    messages, llm_client, tool_names, max_steps, tool_choice, trace_id,
    ctx, reflect, trace, budget, *,
    plan_steps=None, on_reflection=None, on_delta=None, cancel_event=None,
    allow_dynamic_unlock=True, strict_allowed_tools=None,
):
    """
    P6.S.17: 简单的 ReAct 循环
    - messages 初始含 system + user history
    - llm_client 必须有 .chat(messages, **kwargs) 接口
    - 每步: 调 LLM,若 finish_reason=="tool_calls" 则 dispatch,然后 messages+=tool_result 再调
    - reflect=True(P16): 出最终答案后做一次质量门控,失败/不完整则修订一次

    Returns:
        {
            "content": str,           # 最终 LLM 输出(可能经反思修订)
            "messages": List[dict],   # 完整对话历史(可调试)
            "steps": int,             # 实际循环步数
            "tool_calls": List[dict], # 调过哪些 tool
            "success": bool,
            "reflection": dict?,      # P16: {verdict, revised}
        }
    """
    # A01-2 / CE-8.1: Intersect strict_allowed_tools and any ctx allowlist layers.
    # Explicit empty set (e.g. [] or set()) FAILS CLOSED: zero tools exposed, zero calls, no dynamic unlock.
    strict_set = set(strict_allowed_tools) if strict_allowed_tools is not None else None
    if isinstance(ctx, dict):
        for key in ("allowed_tools", "strict_allowed_tools", "platform_allowed_tools"):
            layer = ctx.get(key)
            if layer is not None:
                layer_set = set(layer)
                strict_set = layer_set if strict_set is None else (strict_set & layer_set)
    requested = None if tool_names is None else set(tool_names)
    if strict_set is not None:
        requested = set(strict_set) if requested is None else (requested & strict_set)
        allow_dynamic_unlock = False
    if requested is not None and len(requested) == 0:
        tools = []
        allow_dynamic_unlock = False
    else:
        tools = registry_tools_to_openai_format(list(requested) if requested is not None else tool_names)
        if requested is not None:
            # Restrict both the model's declarations and the actual dispatch gate.
            tools = [item for item in tools if item.get("function", {}).get("name") in requested]
    if trace is not None:
        trace.add('plan', '确定本轮工具调用范围', {
            'summary': '按任务上下文选择回答或工具；工具结果返回后再决定是否继续。',
            'available_tool_count': len(tools), 'max_steps': max_steps,
            'max_tool_calls': budget.max_tool_calls,
        })
    if not tools:
        # 没 tool 可用,直接单步真流式输出
        index = trace.start("llm", "结合上下文生成回答") if trace is not None else None
        try:
            resp = _stream_llm_step(
                llm_client, messages, trace_id=trace_id,
                on_delta=on_delta, cancel_event=cancel_event,
            )
        except Exception as e:
            from agent.trace import JobCancelled
            if isinstance(e, JobCancelled):
                raise
            failure = _model_failure(e)
            if trace is not None: trace.finish(index, {"summary": failure['content']}, status="error")
            return {**failure, "messages": messages, "steps": 1, "tool_calls": [], "reasonings": []}
        error = getattr(resp, 'error', None)
        if error or not (resp.content or '').strip():
            failure = _model_failure(error or 'empty response')
            if trace is not None: trace.finish(index, {"summary": failure['content']}, status="error")
            return {**failure, "messages": messages, "steps": 1, "tool_calls": [], "reasonings": []}
        if trace is not None:
            trace.finish(index, {"summary": "模型已返回回答。"})
        _raz = getattr(resp, "reasoning", "") or ""
        return {
            "content": resp.content or "",
            "messages": messages,
            "steps": 1,
            "tool_calls": [],
            "reasonings": [_raz] if _raz else [],
            "success": True,
        }

    tool_calls_log: List[Dict[str, Any]] = []
    reasonings: List[str] = []  # DeepSeek R1 链式推理(供"思考过程"透明展示)
    unlocked_tools_log: List[str] = []
    parallel_batches = 0
    declared_names = {item.get("function", {}).get("name") for item in tools}
    declared_names.discard(None)
    allowed_names = set(declared_names) if requested is not None else (set(declared_names) or None)
    uncertain_tools = set()
    for step in range(1, max_steps + 1):
        index = trace.start("llm", f"第 {step} 步：生成回答或选择工具") if trace is not None else None
        try:
            resp = _stream_llm_step(
                llm_client,
                messages,
                tools=tools,
                tool_choice=tool_choice,
                trace_id=trace_id,
                on_delta=on_delta,
                cancel_event=cancel_event,
            )
        except Exception as e:
            from agent.trace import JobCancelled
            if isinstance(e, JobCancelled):
                raise
            failure = _model_failure(e)
            if trace is not None: trace.finish(index, {"summary": failure['content']}, status="error")
            return {
                **failure,
                "messages": messages,
                "steps": step,
                "tool_calls": tool_calls_log,
                "reasonings": reasonings,
            }
        error = getattr(resp, 'error', None)
        if error or (not resp.tool_calls and not (resp.content or '').strip()):
            failure = _model_failure(error or 'empty response')
            if trace is not None: trace.finish(index, {"summary": failure['content']}, status="error")
            return {**failure, 'messages': messages, 'steps': step,
                    'tool_calls': tool_calls_log, 'reasonings': reasonings}
        if trace is not None:
            trace.finish(index, {"summary": f"模型选择了 {len(resp.tool_calls or [])} 个工具。" if resp.tool_calls else "模型已生成回答。"},
                         status="error" if getattr(resp, "error", None) else "done")

        # 收集推理内容
        _raz = getattr(resp, "reasoning", "") or ""
        if _raz:
            reasonings.append(_raz)

        if not resp.tool_calls:
            # LLM 觉得够用了,返 stop
            if trace is not None:
                trace.add('react', '决定收尾并生成回答', {
                    'step_number': step, 'decision': 'answer',
                    'observed_tool_count': len(tool_calls_log),
                })
            content = resp.content or ""
            content, _had_dsml = _strip_dsml_markup(content)
            if _had_dsml and len(content) < 12 and budget.remaining_seconds > 1 and budget.model_calls < budget.max_model_calls:
                try:
                    _retry_msgs = list(messages) + [{
                        "role": "system",
                        "content": "请直接基于上方已召回的系统上下文、本地本体图谱与知识证据，用自然中文清晰回答用户问题，严禁输出任何工具调用标签或DSML/XML。",
                    }]
                    _retry_resp = _call_chat(
                        llm_client, _retry_msgs,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        timeout=min(30, max(5, int(budget.remaining_seconds))),
                        stream_delta=on_delta,
                    )
                    _retry_clean, _ = _strip_dsml_markup(getattr(_retry_resp, "content", "") or "")
                    if _retry_clean:
                        content = _retry_clean
                except Exception as _dsml_err:
                    logger.warning("[tool_dispatcher] DSML toolless retry failed: %s", _dsml_err)
            if not content:
                content = "已检索到本地知识与本体证据，但本轮模型输出格式异常，请再发送一次获取完整中文解答。"
            reflection = None
            _low_risk_readonly_tools = {
                "household_profile", "memory_search", "user_profile",
                "carbon_query", "profile_query", "get_user_profile",
            }
            _skip_low_risk_reflect = (
                len(tool_calls_log) == 1
                and bool(tool_calls_log[0].get("success"))
                and str(tool_calls_log[0].get("name") or "") in _low_risk_readonly_tools
            )
            if reflect and tool_calls_log and _skip_low_risk_reflect:
                reflection = {"verdict": "skipped_low_risk", "revised": False, "reason": "single_readonly_tool_ok"}
            elif reflect and tool_calls_log and (budget.remaining_seconds <= 0 or budget.model_calls >= budget.max_model_calls):
                reflection = {"verdict": "not_run", "revised": False, "reason": "run_budget_exhausted"}
            elif reflect and tool_calls_log:
                check_step = trace.start("review", "检查回答与工具结果是否一致") if trace is not None else None
                try:
                    from agent.reflector import reflect_and_revise

                    question = _last_user_message(messages)

                    def _repair_tool_exec(tname, targs):
                        budget.before_tool()
                        if tname in uncertain_tools:
                            return {"success": False, "code": "TOOL_STILL_RUNNING"}
                        res = dispatch_tool_call(
                            tname, targs, ctx=ctx,
                            timeout_seconds=min(15.0, max(1.0, budget.remaining_seconds)),
                        )
                        if res.get("may_still_run"):
                            uncertain_tools.add(tname)
                        tool_calls_log.append({
                            "name": tname,
                            "arguments": targs,
                            "success": bool(res.get("success")),
                            "code": res.get("code"),
                            "elapsed_ms": 0.0,
                            "output": res.get("output") if res.get("success") else {"error": res.get("error")},
                        })
                        return res

                    content, verdict, revised = reflect_and_revise(
                        llm_client, question, content, tool_calls_log, messages, trace_id,
                        tool_executor=_repair_tool_exec, allowed_tools=allowed_names,
                        plan_steps=plan_steps, on_reflection=on_reflection,
                    )
                    reflection = {"verdict": verdict, "revised": revised}
                    if llm_client.last_limit:
                        reflection["budget_stop"] = llm_client.last_limit
                    if trace is not None:
                        trace.finish(check_step, {"summary": "已检查并修订回答。" if revised else "已完成回答与工具结果的一致性检查。"})
                except Exception as e:
                    if trace is not None: trace.finish(check_step, status="error")
                    _logger.warning("[P16] reflection 失败(非致命): %s", e)
            if callable(on_delta) and content and not getattr(resp, "_streamed", False):
                try:
                    on_delta(str(content))
                except Exception:
                    pass
            return {
                "content": content,
                "messages": messages,
                "steps": step,
                "tool_calls": tool_calls_log,
                "reasonings": reasonings,
                "success": not bool(getattr(resp, "error", None)),
                "reflection": reflection,
                "unlocked_tools": list(dict.fromkeys(unlocked_tools_log)),
                "parallel_batches": parallel_batches,
            }

        # LLM 决定调 tool,执行每个 tool_call
        # OpenAI 要求把 assistant message(含 tool_calls)push 回 messages
        # 然后 tool 结果以 role="tool" push
        if len(resp.tool_calls) > 64:
            return {**_model_failure(RuntimeLimit("TOOL_CALL_BUDGET", "模型请求的工具批次过大，未启动该批次。")),
                    "messages": messages, "steps": step, "tool_calls": tool_calls_log, "reasonings": reasonings}
        if any(not isinstance(tc, dict) or not isinstance(tc.get("id"), str)
               or not isinstance(tc.get("name"), str) or "arguments" not in tc for tc in resp.tool_calls):
            return {"content": "模型返回的工具请求格式无效，未执行该批次。", "success": False,
                    "error_code": "INVALID_TOOL_CALL", "messages": messages, "steps": step,
                    "tool_calls": tool_calls_log, "reasonings": reasonings}

        if trace is not None:
            trace.add('react', '决定调用工具', {
                'step_number': step, 'decision': 'call_tools',
                'tool_names': [tc['name'] for tc in resp.tool_calls],
            })

        # 构造 assistant message
        messages.append(
            {
                "role": "assistant",
                "content": resp.content or "",
                "tool_calls": [
                    {
                        "id": tc["id"],
                        "type": "function",
                        "function": {
                            "name": tc["name"],
                            "arguments": tc["arguments"],
                        },
                    }
                    for tc in resp.tool_calls
                ],
            }
        )
        # Execute tool calls: parallel fan-out when multiple independent calls are emitted,
        # preserving deterministic result ordering, atomic RunBudget checks & uncertain_tools guard.
        from concurrent.futures import ThreadPoolExecutor
        from agent.turn_runtime import invoke

        def _precheck_and_prepare(tc_item):
            try:
                budget.before_tool()
                if allowed_names is not None and tc_item["name"] not in allowed_names:
                    return None, {"success": False, "code": "TOOL_NOT_EXPOSED", "error": "该工具不在本轮允许列表中，未执行。"}
                if tc_item["name"] in uncertain_tools:
                    return None, {"success": False, "code": "TOOL_STILL_RUNNING", "error": "同名工具的前次操作可能仍在运行，未重复启动。"}
                return min(30.0, budget.remaining_seconds), None
            except RuntimeLimit as exc:
                return None, {"success": False, "code": exc.code, "error": str(exc)}

        batch_len = len(resp.tool_calls)
        duplicate_names = len({tc["name"] for tc in resp.tool_calls}) != batch_len
        prepared = [] if duplicate_names else [_precheck_and_prepare(tc) for tc in resp.tool_calls]
        batch_results = [None] * batch_len
        batch_elapsed = [0.0] * batch_len
        tool_steps = [trace.start("tool", f"调用工具：{tc['name']}") if trace is not None else None
                      for tc in resp.tool_calls]

        if duplicate_names:
            # A prior call may still be running. Observe it before admitting its namesake.
            for idx, tc_item in enumerate(resp.tool_calls):
                timeout_s, pre_err = _precheck_and_prepare(tc_item)
                if pre_err is not None:
                    batch_results[idx] = pre_err
                    continue
                t_start = time.time()
                result = invoke('model.tool', dispatch_tool_call, tc_item["name"], tc_item["arguments"],
                                ctx=ctx, timeout_seconds=timeout_s)
                batch_results[idx] = result
                batch_elapsed[idx] = round((time.time() - t_start) * 1000, 2)
                if result.get("may_still_run"):
                    uncertain_tools.add(tc_item["name"])
        elif batch_len > 1 and sum(1 for t, err in prepared if err is None) > 1:
            parallel_batches += 1
            # Parallel fan-out for multi-tool batch
            def _run_one(idx, tc_item, timeout_s):
                t_start = time.time()
                res = dispatch_tool_call(tc_item["name"], tc_item["arguments"], ctx=ctx, timeout_seconds=timeout_s)
                return idx, res, round((time.time() - t_start) * 1000, 2)

            with ThreadPoolExecutor(max_workers=min(4, batch_len), thread_name_prefix="react-tool") as pool:
                futs = []
                for idx, (tc_item, (timeout_s, pre_err)) in enumerate(zip(resp.tool_calls, prepared)):
                    if pre_err is not None:
                        batch_results[idx] = pre_err
                    else:
                        futs.append(pool.submit(_run_one, idx, tc_item, timeout_s))
                for fut in futs:
                    idx, res, ms = fut.result()
                    batch_results[idx] = res
                    batch_elapsed[idx] = ms
        else:
            for idx, (tc_item, (timeout_s, pre_err)) in enumerate(zip(resp.tool_calls, prepared)):
                if pre_err is not None:
                    batch_results[idx] = pre_err
                    continue
                t_start = time.time()
                batch_results[idx] = invoke(
                    'model.tool', dispatch_tool_call, tc_item["name"], tc_item["arguments"],
                    ctx=ctx, timeout_seconds=timeout_s,
                )
                batch_elapsed[idx] = round((time.time() - t_start) * 1000, 2)

        for tc, result, elapsed_ms, tool_step in zip(resp.tool_calls, batch_results, batch_elapsed, tool_steps):
            if result.get("may_still_run"):
                uncertain_tools.add(tc["name"])
            if trace is not None:
                trace.finish(tool_step, {"summary": ("工具执行成功" if result["success"] else "工具执行失败") + f"，耗时 {elapsed_ms:.0f} 毫秒。"},
                             status="done" if result["success"] else "error")
                trace.add('react', '观察工具结果', {
                    'step_number': step, 'tool': tc['name'],
                    'outcome': 'success' if result['success'] else 'failed',
                    'error_code': result.get('code'),
                    'next': 'review_before_next_decision',
                }, status='done' if result['success'] else 'error')
            tool_calls_log.append(
                {
                    "name": tc["name"],
                    "arguments": tc["arguments"],
                    "success": result["success"],
                    "code": result.get("code"),
                    "elapsed_ms": elapsed_ms,
                    "output": (
                        result.get("output")
                        if result["success"]
                        else {"error": result.get("error")}
                    ),
                }
            )
            output = tool_calls_log[-1]["output"]
            # Mid-loop dynamic tool unlock when discover_tools returns newly discovered capabilities
            if allow_dynamic_unlock and strict_set is None and tc["name"] == "discover_tools" and result["success"] and isinstance(output, dict):
                discovered = [str(n) for n in (output.get("unlocked_tools") or []) if isinstance(n, str)]
                newly_unlocked = [n for n in discovered if n not in declared_names]
                if newly_unlocked:
                    extra_schemas = registry_tools_to_openai_format(newly_unlocked)
                    for schema in extra_schemas:
                        fn_name = (schema.get("function") or {}).get("name")
                        if fn_name and fn_name not in declared_names:
                            tools.append(schema)
                            declared_names.add(fn_name)
                            if allowed_names is not None:
                                allowed_names.add(fn_name)
                            unlocked_tools_log.append(fn_name)
                    if trace is not None and unlocked_tools_log:
                        trace.add("plan", "动态解锁扩展工具", {
                            "summary": "中途动态解锁：" + "、".join(newly_unlocked[:6]),
                            "unlocked_tools": newly_unlocked,
                        })
            if not result["success"] and isinstance(output, dict):
                output = {
                    **output,
                    "recovery_hint": (
                        "该工具本次未成功返回有效数据。请勿编造数字：可尝试改用其他工具（如 live_search、"
                        "mcp_green_domain_server_ontology_reasoner、sandbox_python_calc 或调用 discover_tools 解锁所需工具），"
                        "若确实无数据则如实告知用户。"
                    ),
                }
            if tc["name"] == "travel_planning" and result["success"]:
                from agent.travel.observation import route_observation
                tool_result_text = route_observation(output)
            else:
                raw_tool_json = json.dumps(output, ensure_ascii=False, default=str)
                if (len(raw_tool_json) > 3000 and tc["name"] != "read_offload"
                        and (ctx or {}).get("user_id") not in (None, "", "anonymous")):
                    try:
                        from memory.offload_store import get_offload_store

                        tool_result_text, _ = get_offload_store().maybe_offload(
                            user_id=str((ctx or {}).get("user_id") or "anonymous"),
                            label=f"tool:{tc['name']}",
                            payload=raw_tool_json,
                            threshold_chars=3000,
                        )
                    except Exception:
                        tool_result_text = raw_tool_json[:4000]
                else:
                    tool_result_text = raw_tool_json
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc["id"],
                    "content": tool_result_text,
                }
            )
            _logger.info(
                "[P6.S.17.ReAct] step=%d tool=%s ok=%s ms=%.1f",
                step,
                tc["name"],
                result["success"],
                elapsed_ms,
            )

    # max_steps 用完,强制收尾
    if trace is not None:
        trace.add('react', '达到步骤上限，整理已有结果', {
            'decision': 'finalize', 'max_steps': max_steps,
            'observed_tool_count': len(tool_calls_log),
        }, status='partial')
    _logger.warning("[P6.S.17.ReAct] 达 max_steps=%d, 强制收尾", max_steps)
    final_step = trace.start("llm", "根据已有工具结果整理最终回答") if trace is not None else None
    try:
        resp = _stream_llm_step(
            llm_client, messages, trace_id=trace_id,
            on_delta=on_delta, cancel_event=cancel_event,
        )
        error = getattr(resp, 'error', None)
        if error or not (resp.content or '').strip():
            failure = _model_failure(error or 'empty response')
            if trace is not None: trace.finish(final_step, {"summary": failure['content']}, status="error")
            return {**failure, 'messages': messages, 'steps': max_steps,
                    'tool_calls': tool_calls_log, 'reasonings': reasonings}
        if trace is not None: trace.finish(final_step)
        final_content = resp.content or ""
        if reflect and tool_calls_log:
            try:
                from agent.reflector import reflect_and_revise
                user_msg = next((m.get("content", "") for m in reversed(messages) if m.get("role") == "user"), "")
                final_content = reflect_and_revise(
                    llm_client=llm_client,
                    user_message=user_msg,
                    draft_answer=final_content,
                    tool_calls=tool_calls_log,
                    trace=trace,
                )
            except Exception as _ref_err:
                _logger.debug("[ReAct] max_steps reflection skipped: %s", _ref_err)
        _raz = getattr(resp, "reasoning", "") or ""
        return {
            "content": final_content,
            "messages": messages,
            "steps": max_steps,
            "tool_calls": tool_calls_log,
            "reasonings": reasonings + ([_raz] if _raz else []),
            "success": not bool(getattr(resp, "error", None)),
            "unlocked_tools": list(dict.fromkeys(unlocked_tools_log)),
            "parallel_batches": parallel_batches,
        }
    except Exception as e:
        failure = _model_failure(e)
        if trace is not None: trace.finish(final_step, {"summary": failure['content']}, status="error")
        return {
            **failure,
            "messages": messages,
            "steps": max_steps,
            "tool_calls": tool_calls_log,
            "reasonings": reasonings,
        }
