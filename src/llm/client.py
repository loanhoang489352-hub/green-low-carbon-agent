"""
LLM客户端 - 统一管理大语言模型调用
支持 OpenAI API、本地模型、Mock模式
"""

import os
import sys

# P5-A.2: 统一 LLM 契约,client.py 也 import LLMResponse
from llm import LLMResponse
from agent.run_context import checkpoint_current_run
from agent.model_admission import native_model_call
from agent.llm_wait import sync_llm_operation
from agent.llm_stream import open_sdk_stream
from agent.llm_async import async_llm_operation
from agent.provider_runtime import (RUN_STOP_ERRORS, llm_transport_attempt,
    provider_pause, async_provider_pause, checked_llm_call, checked_async_llm_call)

# P5-B: 可观测性 — trace_id + 结构化日志 + 指标
from observability import (
    new_trace_id,
    get_logger,
    get_metrics_collector,
)

# Windows UTF-8 encoding setup - Only if not already wrapped (avoid duplicate wrapping)
if sys.platform == "win32":
    import io

    if not isinstance(sys.stdout, io.TextIOWrapper) or sys.stdout.encoding != "utf-8":
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
        sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

import time
import random
import math
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
from typing import Optional, List, Dict, Any
from pathlib import Path
from datetime import datetime
import threading

# 项目路径
script_path = Path(__file__).resolve()
project_root = script_path.parent.parent.parent


# P5-B: 模块级 logger (JSON formatter 自动注入 trace_id)
_logger = get_logger("llm.client")


# ========== P6.G: LLM_MOCK 开关(与 src/llm/__init__.py 同步) ==========
def _is_mock_mode_env() -> bool | None:
    """LLM_MOCK=true/1/yes/on → True; false/0/no/off → False; auto/未设 → None"""
    val = os.environ.get("LLM_MOCK", "auto").strip().lower()
    if val in ("true", "1", "yes", "on"):
        return True
    if val in ("false", "0", "no", "off"):
        return False
    return None


def _should_use_mock(client) -> bool:
    """P6.G: 决定 chat() 是否走 mock
    LLM_MOCK=true → 强 mock
    LLM_MOCK=false → 强真实(即使 client 没配也会失败)
    LLM_MOCK=auto → 检查常见配置字段,全 None 走 mock
    """
    mode = _is_mock_mode_env()
    if mode is True:
        return True
    if mode is False:
        return False
    # auto
    for attr in ("client", "_client", "_access_token"):
        if getattr(client, attr, None) is not None:
            return False
    return True


def _log_mock_decision(provider: str, used_mock: bool) -> None:
    _logger.info(
        "[LLM] provider=%s LLM_MOCK=%s used_mock=%s",
        provider,
        os.environ.get("LLM_MOCK", "auto"),
        used_mock,
    )


def _provider_name(cls_name: str) -> str:
    """OpenAIClient -> openai, MockLLMClient -> mock"""
    return cls_name.replace("Client", "").lower()


# P5-C: 默认 LLM 调用超时/重试参数 (可被环境变量覆盖)
def _llm_timeout() -> float:
    return float(os.environ.get("LLM_TIMEOUT_SECONDS", "30"))


def _llm_max_retries() -> int:
    return int(os.environ.get("LLM_MAX_RETRIES", "2"))


def _is_retryable_error(exc: Exception) -> bool:
    """
    判断异常是否可重试 (P5-C)

    不可重试: 4xx 客户端错误 (auth, bad request, not found)
    可重试: timeout / connection / 5xx / 429
    """
    # timeout
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return True
    # OpenAI SDK 异常层级
    exc_name = type(exc).__name__
    if exc_name in (
        "APITimeoutError",
        "APIConnectionError",
        "InternalServerError",
        "RateLimitError",
    ):
        return True
    exc_str = str(exc).lower()
    # 5xx
    if any(
        code in exc_str
        for code in [
            "500",
            "502",
            "503",
            "504",
            "internal server error",
            "bad gateway",
            "service unavailable",
        ]
    ):
        return True
    # 429
    if "429" in exc_str or "rate limit" in exc_str or "too many requests" in exc_str:
        return True
    # SSL 网络问题
    if "ssl" in exc_str or "certificate" in exc_str:
        return True
    # 4xx 不重试
    if any(code in exc_str for code in ["401", "403", "404", "400"]):
        return False
    return False  # 未知异常不重试(避免编程错误被重试 3 次)


def _classify_error(exc: Exception) -> str:
    """
    把异常归类为短字符串,填入 LLMResponse.error

    返回: "timeout" / "rate_limit" / "ssl_error" / "auth_error" / "5xx" / "exception: <msg>"
    """
    exc_str = str(exc).lower()
    exc_name = type(exc).__name__
    if isinstance(exc, TimeoutError) or exc_name == "APITimeoutError" or "timeout" in exc_str:
        return "timeout"
    if exc_name == "RateLimitError" or "429" in exc_str or "rate limit" in exc_str:
        return "rate_limit"
    if "ssl" in exc_str or "certificate" in exc_str:
        return "ssl_error"
    if any(code in exc_str for code in ["401", "403", "authentication", "unauthorized"]):
        return "auth_error"
    if any(code in exc_str for code in ["500", "502", "503", "504"]):
        return "5xx"
    return f"exception: {type(exc).__name__}: {str(exc)[:100]}"


def _is_config_error(exc: Exception) -> bool:
    """
    判断是否属于"配置/参数/依赖类"错误(认证失败、参数错误、缺 SDK 依赖等)。

    返回 True  → 不应降级 mock,应返回 error 标记的 LLMResponse,
                让上层能区分"没配 key / 配错 key / 参数错"与"真失败"
    返回 False → 网络/超时/限流/5xx 等可重试类错误,保持降级 mock
    """
    if isinstance(exc, ImportError):
        return True
    exc_str = str(exc).lower()
    if _classify_error(exc) == "auth_error":
        return True
    if "400" in exc_str or "bad request" in exc_str or "invalid request" in exc_str:
        return True
    return False


def _strip_reasoning(content: str) -> str:
    """剥离推理模型夹带的 <think>...</think> 思考块(通常为英文),只保留正式回答。

    MiniMax-M3 / DeepSeek-R1 等推理模型会把链式思考混进 content,
    不剥离会泄漏到报告/聊天回复里(表现为一大串英文)。
    """
    if not isinstance(content, str):
        return content or ""
    text = content
    while True:
        start = text.lower().find("<think>")
        if start == -1:
            break
        end = text.lower().find("</think>", start + len("<think>"))
        if end == -1:
            # 有 <think> 无闭合标签 → 丢弃其后所有内容
            text = text[:start]
            break
        text = text[:start] + text[end + len("</think>"):]
    return text.strip()


def _close_stream(stream):
    close = getattr(stream, 'close', None)
    if callable(close):
        try:
            close()
        except Exception:
            pass  # Cleanup must not replace the original stop/failure.


def _with_retry(fn, max_retries: int, base_delay: float = 1.0, label: str = "llm"):
    """
    指数退避重试包装 (P5-C)
    - 1st retry after 1s, 2nd after 2s, 3rd after 4s ...
    - 不可重试异常立即抛出
    - 超出 max_retries 抛出最后一次异常
    """
    last_exc = None
    for attempt in range(max_retries + 1):
        checkpoint_current_run()
        try:
            return fn()
        except RUN_STOP_ERRORS:
            raise
        except Exception as e:
            checkpoint_current_run()
            last_exc = e
            retryable = _is_retryable_error(e)
            if not retryable or attempt >= max_retries:
                raise
            delay = base_delay * (2**attempt)
            _logger.warning(
                "llm_retry",
                extra={
                    "event": "llm_retry",
                    "label": label,
                    "attempt": attempt + 1,
                    "max_retries": max_retries,
                    "delay_s": delay,
                    "error": str(e)[:200],
                },
            )
            provider_pause(delay)
    raise last_exc  # pragma: no cover


class LLMClient:
    """LLM客户端基类"""

    def __init__(
        self, model: str = "gpt-4o-mini", temperature: float = 0.7, max_tokens: int = 2000
    ):
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens

    @checked_llm_call
    def chat(self, messages: List[Dict[str, str]], **kwargs) -> str:
        """发送对话请求"""
        raise NotImplementedError

    def is_available(self) -> bool:
        """检查是否可用"""
        raise NotImplementedError

    def _call_openai_sdk(
        self,
        messages: List[Dict[str, str]],
        kwargs: Dict[str, Any],
        error_label: str,
        trace_id: str,
    ) -> LLMResponse:
        """
        OpenAI-SDK 兼容客户端的通用调用路径 (P5-B + P5-C)

        适用: OpenAI / Zhipu / Ali / DeepSeek (都用 openai SDK 风格)
        P5-C 加固:
        - timeout=LLM_TIMEOUT_SECONDS (默认 30s)
        - max_retries=0 (禁用 SDK 内置重试,由外层 _with_retry 统一管)
        - 3 次重试 + 1s→2s→4s 指数退避
        - LLMResponse.error 字段填充 error 分类
        P6.S.17: 支持 tools= 参数(OpenAI function calling 协议)
        """
        provider = _provider_name(type(self).__name__)
        start = time.time()
        timeout_s = float(kwargs.get("timeout", _llm_timeout()))
        max_retries = int(kwargs.get("max_retries", _llm_max_retries()))
        # P6.S.17: tools 透传给 SDK(OpenAI function calling 格式)
        tools_param = kwargs.get("tools")
        tool_choice = kwargs.get("tool_choice", "auto")

        def _do_call():
            create_kwargs = {
                "model": self.model,
                "messages": messages,
                "temperature": kwargs.get("temperature", self.temperature),
                "max_tokens": kwargs.get("max_tokens", self.max_tokens),
                "timeout": timeout_s,
            }
            if tools_param:
                create_kwargs["tools"] = tools_param
                create_kwargs["tool_choice"] = tool_choice
            if provider == 'deepseek' and kwargs.get('thinking') in ({'type': 'disabled'}, {'type': 'enabled'}):
                create_kwargs['extra_body'] = {'thinking': kwargs['thinking']}
            def invoke(timeout):
                create_kwargs['timeout'] = timeout
                return self._client.chat.completions.create(**create_kwargs)
            return sync_llm_operation(invoke, timeout_s)

        try:
            with native_model_call():
                response = _with_retry(
                    _do_call, max_retries=max_retries, base_delay=1.0, label=error_label
                )
            latency_ms = round((time.time() - start) * 1000, 2)
            usage_dict = {
                "prompt_tokens": getattr(response.usage, "prompt_tokens", 0) or 0,
                "completion_tokens": getattr(response.usage, "completion_tokens", 0) or 0,
                "total_tokens": getattr(response.usage, "total_tokens", 0) or 0,
            }
            _logger.info(
                "llm_call",
                extra={
                    "event": "llm_call",
                    "trace_id": trace_id,
                    "provider": provider,
                    "model": response.model,
                    "latency_ms": latency_ms,
                    "prompt_tokens": usage_dict["prompt_tokens"],
                    "completion_tokens": usage_dict["completion_tokens"],
                    "total_tokens": usage_dict["total_tokens"],
                    "finish_reason": response.choices[0].finish_reason or "stop",
                    "success": True,
                },
            )
            get_metrics_collector().record(
                provider=provider,
                model=response.model,
                latency_ms=latency_ms,
                success=True,
                prompt_tokens=usage_dict["prompt_tokens"],
                completion_tokens=usage_dict["completion_tokens"],
                total_tokens=usage_dict["total_tokens"],
            )
            return LLMResponse(
                content=response.choices[0].message.content,
                model=response.model,
                usage=usage_dict,
                finish_reason=response.choices[0].finish_reason or "stop",
                latency_ms=latency_ms,
                request_id=trace_id,
                # P6.S.17: 解析 OpenAI tool_calls
                tool_calls=_parse_openai_tool_calls(response.choices[0].message),
                # DeepSeek R1/reasoner 的链式推理(content 之外)
                reasoning=getattr(response.choices[0].message, "reasoning_content", None) or "",
            )
        except RUN_STOP_ERRORS:
            raise
        except Exception as e:
            latency_ms = round((time.time() - start) * 1000, 2)
            error_class = _classify_error(e)
            _logger.warning(
                "llm_call_failed",
                extra={
                    "event": "llm_call_failed",
                    "trace_id": trace_id,
                    "provider": provider,
                    "model": self.model,
                    "latency_ms": latency_ms,
                    "error": str(e),
                    "error_class": error_class,
                    "success": False,
                },
            )
            get_metrics_collector().record(
                provider=provider,
                model=self.model,
                latency_ms=latency_ms,
                success=False,
                error=error_class,
            )
            _logger.warning(f"{error_label} API调用失败 [{error_class}]: {e}")
            # P5-C + 错误分级: 配置/参数/依赖类错误不降级 mock,返回 error 标记响应
            if _is_config_error(e):
                return LLMResponse(
                    content="",
                    model=self.model,
                    usage={"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                    finish_reason="error",
                    latency_ms=latency_ms,
                    request_id=trace_id,
                    error=f"{error_class}: {e}",
                )
            # 网络/超时/限流/5xx → 保持降级 mock(即使 fallback 到 mock,error 也填 error_class)
            mock_resp = self._mock_response(messages, trace_id=trace_id)
            mock_resp.error = error_class
            mock_resp.finish_reason = "error"
            return mock_resp

    # ---- 2026-10: 真 token 流式输出 ----

    def chat_stream(self, messages: List[Dict[str, str]], **kwargs):
        """逐个增量片段 yield 模型输出(真 token 流)。

        OpenAI-SDK 系(OpenAI/Zhipu/Ali/DeepSeek/MiniMax)走 SDK 原生 stream;
        百度自研 REST、mock、以及任何流式失败的情况都退化为"一次性下发全文",
        前端渲染逻辑不变(只是不够"逐字")。
        """
        checkpoint_current_run()
        trace_id = kwargs.pop("trace_id", None) or new_trace_id()
        sdk = getattr(self, "_client", None)
        if sdk is not None and not _should_use_mock(self):
            try:
                got_any = False
                iterator = self._call_openai_sdk_stream(messages, kwargs, trace_id)
                try:
                    for piece in iterator:
                        checkpoint_current_run()
                        got_any = True
                        yield piece
                finally:
                    iterator.close()
                checkpoint_current_run()
                if got_any:
                    return
            except RUN_STOP_ERRORS:
                raise
            except Exception as e:  # noqa: BLE001 - 任何流式问题都回退,不能吞掉回答
                _logger.warning("chat_stream 流式失败,回退非流式: %s", e)
        resp = self.chat(messages, trace_id=trace_id, **kwargs)
        text = getattr(resp, "content", None)
        if text is None and isinstance(resp, str):
            text = resp
        if text:
            checkpoint_current_run()
            yield text

    def _call_openai_sdk_stream(self, messages, kwargs, trace_id):
        """OpenAI-SDK 兼容流式调用(仅文本增量;工具调用仍走非流式路径)。"""
        provider = _provider_name(type(self).__name__)
        start = time.time()
        timeout_s = float(kwargs.get("timeout", _llm_timeout()))
        create_kwargs = {
            "model": self.model,
            "messages": messages,
            "temperature": kwargs.get("temperature", self.temperature),
            "max_tokens": kwargs.get("max_tokens", self.max_tokens),
            "timeout": timeout_s,
            "stream": True,
        }
        def create_stream():
            def create(timeout):
                create_kwargs['timeout'] = timeout
                return self._client.chat.completions.create(**create_kwargs)
            return open_sdk_stream(create, timeout_s)
        stream = None
        completed = False
        piece_count = 0
        usage_dict = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        try:
            with native_model_call():
                stream = _with_retry(create_stream,
                    max_retries=int(kwargs.get('max_retries', _llm_max_retries())),
                    base_delay=.5, label=f'{provider}流式')
            iterator = iter(stream)
            while True:
                checkpoint_current_run()
                try:
                    chunk = next(iterator)
                except StopIteration:
                    break
                checkpoint_current_run()
                chunk_usage = getattr(chunk, "usage", None)
                if chunk_usage is not None:
                    usage_dict = {
                        "prompt_tokens": getattr(chunk_usage, "prompt_tokens", 0) or 0,
                        "completion_tokens": getattr(chunk_usage, "completion_tokens", 0) or 0,
                        "total_tokens": getattr(chunk_usage, "total_tokens", 0) or 0,
                    }
                choices = getattr(chunk, "choices", None) or []
                if not choices:
                    continue
                delta = getattr(choices[0], "delta", None)
                text = getattr(delta, "content", None) if delta is not None else None
                if text:
                    piece_count += 1
                    yield text
            checkpoint_current_run()
            completed = True
        finally:
            interrupted = sys.exc_info()[0] is not None
            cleanup_checked = False
            try:
                _close_stream(stream)
                if not interrupted:
                    checkpoint_current_run()
                cleanup_checked = True
            finally:
                completed = completed and cleanup_checked
                success = completed and piece_count > 0
                latency_ms = round((time.time() - start) * 1000, 2)
                _logger.info(
                    "llm_call",
                    extra={
                        "event": "llm_call",
                        "trace_id": trace_id,
                        "provider": provider,
                        "model": self.model,
                        "latency_ms": latency_ms,
                        "stream": True,
                        "chunks": piece_count,
                        "success": success,
                        "completion_status": "complete" if success else "interrupted" if not completed else "empty",
                    },
                )
                try:
                    get_metrics_collector().record(
                        provider=provider,
                        model=self.model,
                        latency_ms=latency_ms,
                        success=success,
                        error=None if success else 'interrupted' if not completed else 'empty_stream',
                        prompt_tokens=usage_dict["prompt_tokens"],
                        completion_tokens=usage_dict["completion_tokens"],
                        total_tokens=usage_dict["total_tokens"],
                    )
                except RUN_STOP_ERRORS:
                    raise
                except Exception:
                    pass

    def chat_stream_with_tools(
        self,
        messages: List[Dict[str, str]],
        *,
        tools: Optional[List[Dict[str, Any]]] = None,
        tool_choice: str = "auto",
        on_delta=None,
        cancel_event=None,
        trace_id: Optional[str] = None,
        **kwargs,
    ) -> "LLMResponse":
        """True token streaming for both plain answers and OpenAI-format tool calls.

        Emits each text chunk via `on_delta(piece)` as soon as it arrives from the
        upstream provider and checks `cancel_event` on every chunk so cancellation
        immediately closes the upstream stream without consuming further tokens.
        """
        from agent.trace import JobCancelled

        def _check_cancel():
            checkpoint_current_run()
            if cancel_event is not None and cancel_event.is_set():
                raise JobCancelled()

        _check_cancel()
        trace_id = trace_id or new_trace_id()
        sdk = getattr(self, "_client", None)
        if sdk is None or _should_use_mock(self):
            if not tools and callable(on_delta) and hasattr(self, "chat_stream"):
                parts: List[str] = []
                it = self.chat_stream(messages, trace_id=trace_id, **kwargs)
                try:
                    for piece in it:
                        _check_cancel()
                        if piece:
                            parts.append(piece)
                            on_delta(piece)
                finally:
                    _close_stream(it)
                resp = LLMResponse(content="".join(parts), model=getattr(self, "model", ""))
                setattr(resp, "_streamed", len(parts) > 0)
                return resp
            return self.chat(messages, tools=tools, tool_choice=tool_choice, trace_id=trace_id, **kwargs)

        timeout_s = float(kwargs.get("timeout", _llm_timeout()))
        create_kwargs: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": kwargs.get("temperature", self.temperature),
            "max_tokens": kwargs.get("max_tokens", self.max_tokens),
            "timeout": timeout_s,
            "stream": True,
        }
        if tools:
            create_kwargs["tools"] = tools
            create_kwargs["tool_choice"] = tool_choice

        def create_stream():
            def create(timeout):
                create_kwargs["timeout"] = timeout
                return self._client.chat.completions.create(**create_kwargs)
            return open_sdk_stream(create, timeout_s)

        stream = None
        content_parts: List[str] = []
        reasoning_parts: List[str] = []
        tool_acc: Dict[int, Dict[str, Any]] = {}
        piece_count = 0
        try:
            with native_model_call():
                stream = _with_retry(
                    create_stream,
                    max_retries=int(kwargs.get("max_retries", _llm_max_retries())),
                    base_delay=0.5,
                    label=f"{_provider_name(type(self).__name__)}流式工具",
                )
            iterator = iter(stream)
            while True:
                _check_cancel()
                try:
                    chunk = next(iterator)
                except StopIteration:
                    break
                _check_cancel()
                choices = getattr(chunk, "choices", None) or []
                if not choices:
                    continue
                delta = getattr(choices[0], "delta", None)
                if delta is None:
                    continue
                raz = getattr(delta, "reasoning_content", None)
                if raz:
                    reasoning_parts.append(raz)
                tc_deltas = getattr(delta, "tool_calls", None) or []
                for tc in tc_deltas:
                    idx = int(getattr(tc, "index", 0) or 0)
                    slot = tool_acc.setdefault(idx, {"id": "", "name": "", "arguments": ""})
                    tc_id = getattr(tc, "id", None)
                    if tc_id:
                        slot["id"] = tc_id
                    fn = getattr(tc, "function", None)
                    if fn is not None:
                        if getattr(fn, "name", None):
                            slot["name"] += fn.name
                        if getattr(fn, "arguments", None):
                            slot["arguments"] += fn.arguments
                text = getattr(delta, "content", None)
                if text:
                    content_parts.append(text)
                    piece_count += 1
                    if callable(on_delta) and not tool_acc:
                        on_delta(text)
        finally:
            _close_stream(stream)

        parsed_tools = []
        for idx in sorted(tool_acc):
            item = tool_acc[idx]
            raw_args = item["arguments"] or "{}"
            try:
                args_obj = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
            except Exception:
                args_obj = {}
            parsed_tools.append({
                "id": item["id"] or f"call_{idx}",
                "name": item["name"],
                "arguments": args_obj if isinstance(args_obj, dict) else {},
            })
        resp = LLMResponse(
            content="".join(content_parts),
            model=getattr(self, "model", ""),
            tool_calls=parsed_tools or None,
            reasoning="".join(reasoning_parts) or None,
        )
        setattr(resp, "_streamed", piece_count > 0 and not parsed_tools)
        return resp


class OpenAIClient(LLMClient):
    """OpenAI API 客户端"""

    def __init__(
        self,
        api_key: str = None,
        model: str = "gpt-4o-mini",
        temperature: float = 0.7,
        max_tokens: int = 2000,
    ):
        super().__init__(model, temperature, max_tokens)

        # 优先从环境变量获取
        self.api_key = api_key or os.environ.get("OPENAI_API_KEY")
        self._client = None

        if self.api_key and self.api_key != "sk-your-api-key-here":
            self._init_client()

    def _init_client(self):
        """初始化OpenAI客户端"""
        try:
            from openai import OpenAI

            self._client = OpenAI(api_key=self.api_key, max_retries=0)
            print(f"[OK] OpenAI客户端初始化成功 (模型: {self.model})")
        except ImportError:
            _logger.warning("openai 包未安装,请运行: pip install openai")
            self._client = None
        except RUN_STOP_ERRORS:
            raise
        except Exception as e:
            _logger.warning(f"OpenAI客户端初始化失败: {e}")
            self._client = None

    def is_available(self) -> bool:
        """检查API是否可用"""
        return self._client is not None

    @checked_llm_call
    def chat(self, messages: List[Dict[str, str]], **kwargs) -> LLMResponse:
        """发送对话请求 (P5-A.2: 返回 LLMResponse, P5-B: 注入 trace_id + 记录 metrics)"""
        trace_id = kwargs.pop("trace_id", None) or new_trace_id()
        # P6.G: LLM_MOCK=true 强制 mock
        if _should_use_mock(self):
            _log_mock_decision("OpenAI", True)
            return self._mock_response(messages, trace_id=trace_id)
        if not self._client:
            return self._mock_response(messages, trace_id=trace_id)
        return self._call_openai_sdk(messages, kwargs, error_label="OpenAI", trace_id=trace_id)

    @checked_async_llm_call
    async def achat(
        self,
        messages: List[Dict[str, str]],
        **kwargs,
    ) -> LLMResponse:
        """P6.I: 异步 chat — 用 httpx.AsyncClient 调 OpenAI API

        适用场景:
        - 同一进程内多个并发 LLM 请求(避免 ThreadingHTTPServer 线程开销)
        - LangGraph ainvoke 流程
        - 异步 web 框架(aiohttp / FastAPI)

        与 chat() 区别:
        - async def,需 await
        - httpx.AsyncClient 替代 openai SDK
        - 超时/重试由 httpx.timeout / tenacity 统一管

        限制:
        - P6.B 已验证 server 端 10万 req/s,ThreadingHTTPServer + GIL 释放已够用
        - 30s LLM timeout 才是真瓶颈,async 不解决
        - 仅当真实有并发 LLM 调用场景时才有价值
        """
        trace_id = kwargs.pop("trace_id", None) or new_trace_id()
        # P6.G: LLM_MOCK=true 强制 mock(async 路径也支持)
        if _should_use_mock(self):
            _log_mock_decision("OpenAI-async", True)
            return self._mock_response(messages, trace_id=trace_id)
        if not self.api_key:
            return self._mock_response(messages, trace_id=trace_id)

        timeout_s = _llm_timeout()
        start = time.time()
        provider = _provider_name(type(self).__name__)
        try:
            import httpx
        except ImportError:
            _logger.warning("httpx 未安装,降级到同步 chat()")
            return self.chat(messages, **kwargs, trace_id=trace_id)

        # 构造 OpenAI 兼容 API 请求（尊重实例 base_url，不再硬编码 api.openai.com）
        base = (getattr(self, "base_url", None) or "https://api.openai.com/v1").rstrip("/")
        url = base if base.endswith("/chat/completions") else f"{base}/chat/completions"
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": kwargs.get("temperature", self.temperature),
            "max_tokens": kwargs.get("max_tokens", self.max_tokens),
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        with native_model_call():
            last_error = None
            for attempt in range(_llm_max_retries() + 1):
                try:
                    async def request(timeout):
                        async with httpx.AsyncClient(timeout=timeout) as client:
                            checkpoint_current_run()
                            resp = await client.post(url, json=payload, headers=headers)
                            checkpoint_current_run()
                            resp.raise_for_status()
                            return resp.json()
                    data = await async_llm_operation(request, timeout_s)
                    latency_ms = round((time.time() - start) * 1000, 2)
                    content = data["choices"][0]["message"]["content"]
                    usage = data.get("usage", {})
                    usage_dict = {
                        "prompt_tokens": usage.get("prompt_tokens", 0),
                        "completion_tokens": usage.get("completion_tokens", 0),
                        "total_tokens": usage.get("total_tokens", 0),
                    }
                    # P5-B: 记 metrics
                    get_metrics_collector().record(
                        provider=provider,
                        model=self.model,
                        latency_ms=latency_ms,
                        success=True,
                    )
                    _logger.info(
                        "llm_call",
                        extra={
                            "event": "llm_call",
                            "trace_id": trace_id,
                            "provider": provider,
                            "model": self.model,
                            "latency_ms": latency_ms,
                            **usage_dict,
                            "success": True,
                            "async": True,
                        },
                    )
                    return LLMResponse(
                        content=content,
                        model=self.model,
                        usage=usage_dict,
                        finish_reason=data["choices"][0].get("finish_reason", "stop"),
                        latency_ms=latency_ms,
                        request_id=trace_id,
                    )
                except RUN_STOP_ERRORS:
                    raise
                except Exception as e:
                    last_error = e
                    _logger.warning(
                        "[OpenAI-async] attempt %d failed: %s",
                        attempt + 1,
                        e,
                    )
                    if attempt < _llm_max_retries():
                        import asyncio

                        await async_provider_pause(1.0 * (2**attempt))
                    continue

            # 全部重试失败
            latency_ms = round((time.time() - start) * 1000, 2)
            error_class = _classify_error(last_error) if last_error else "unknown"
            get_metrics_collector().record(
                provider=provider,
                model=self.model,
                latency_ms=latency_ms,
                success=False,
                error=error_class,
            )
            if last_error is not None and _is_config_error(last_error):
                # 配置/参数/依赖类错误不降级 mock
                return LLMResponse(
                    content="",
                    model=self.model,
                    usage={"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                    finish_reason="error",
                    latency_ms=latency_ms,
                    request_id=trace_id,
                    error=f"async_config_error: {last_error}",
                )
            mock_resp = self._mock_response(messages, trace_id=trace_id)
            mock_resp.error = f"async_max_retries_exceeded: {last_error}"
            mock_resp.finish_reason = "error"
            return mock_resp

    def _mock_response(
        self, messages: List[Dict[str, str]], trace_id: Optional[str] = None
    ) -> LLMResponse:
        """Mock响应 (P5-A.2: 返回 LLMResponse, P5-B: 携带 trace_id + latency + 记录 metrics)"""
        start = time.time()
        provider = _provider_name(type(self).__name__)
        last_message = messages[-1]["content"] if messages else ""

        if "碳中和" in last_message:
            content = "碳中和是指通过节能减排、植树造林等方式，抵消自身产生的二氧化碳排放量，实现二氧化碳净零排放。中国承诺在2030年前碳达峰，2060年前实现碳中和。"
        elif "低碳" in last_message or "减排" in last_message:
            content = "低碳生活可以从身边小事做起：1) 尽量步行或骑行出行；2) 选择公共交通；3) 减少一次性用品使用；4) 节约用电用水。"
        elif "建议" in last_message or "推荐" in last_message:
            content = "我建议你从减少一次性塑料使用开始，比如自带购物袋和水杯。这不仅环保还能省钱！"
        else:
            content = (
                "作为绿色低碳助手，我很乐意帮助你了解更多环保知识。请问你有什么具体想了解的吗？"
            )

        latency_ms = round((time.time() - start) * 1000, 2)
        # P5-B: mock fallback 也要记 metrics
        _logger.info(
            "llm_call_mock_fallback",
            extra={
                "event": "llm_call_mock_fallback",
                "trace_id": trace_id,
                "provider": provider,
                "model": "mock",
                "latency_ms": latency_ms,
                "success": True,
                "reason": "no_api_key_or_unavailable",
            },
        )
        get_metrics_collector().record(
            provider=provider,
            model="mock",
            latency_ms=latency_ms,
            success=True,
        )
        return LLMResponse(
            content=content,
            model="mock",
            usage={"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
            finish_reason="stop",
            request_id=trace_id,
            latency_ms=latency_ms,
        )


class ZhipuClient(LLMClient):
    """智谱 AI (GLM) 客户端"""

    def __init__(
        self,
        api_key: str = None,
        model: str = "glm-4-flash",
        temperature: float = 0.7,
        max_tokens: int = 2000,
    ):
        super().__init__(model, temperature, max_tokens)
        self.api_key = api_key or os.environ.get("ZHIPU_API_KEY")
        self._client = None
        if self.api_key:
            self._init_client()

    def _init_client(self):
        try:
            import zhipuai

            self._client = zhipuai.ZhipuAI(api_key=self.api_key)
            print(f"[OK] 智谱AI客户端初始化成功 (模型: {self.model})")
        except ImportError:
            _logger.warning("zhipuai 包未安装,请运行: pip install zhipuai")
            self._client = None
        except RUN_STOP_ERRORS:
            raise
        except Exception as e:
            _logger.warning(f"智谱AI客户端初始化失败: {e}")
            self._client = None

    def is_available(self) -> bool:
        return self._client is not None

    @checked_llm_call
    def chat(self, messages: List[Dict[str, str]], **kwargs) -> LLMResponse:
        """发送对话请求 (P5-A.2: 返回 LLMResponse, P5-B: 注入 trace_id + 记录 metrics)"""
        trace_id = kwargs.pop("trace_id", None) or new_trace_id()
        # P6.G: LLM_MOCK=true 强制 mock
        if _should_use_mock(self):
            _log_mock_decision("Zhipu", True)
            return self._mock_response(messages, trace_id=trace_id)
        if not self._client:
            return self._mock_response(messages, trace_id=trace_id)
        return self._call_openai_sdk(messages, kwargs, error_label="智谱AI", trace_id=trace_id)

    def _mock_response(self, messages, trace_id: Optional[str] = None) -> LLMResponse:
        return MockLLMClient().chat(messages, trace_id=trace_id)


class BaiduClient(LLMClient):
    """百度文心一言客户端"""

    def __init__(
        self,
        api_key: str = None,
        model: str = "ernie-4.0-8k",
        temperature: float = 0.7,
        max_tokens: int = 2000,
    ):
        super().__init__(model, temperature, max_tokens)
        self.api_key = api_key or os.environ.get("BAIDU_API_KEY")
        self.secret_key = os.environ.get("BAIDU_SECRET_KEY")
        self._access_token = None
        self._client = None
        if self.api_key and self.secret_key:
            self._init_client()

    def _init_client(self):
        try:
            import requests

            auth_url = (
                f"https://aip.baidubce.com/oauth/2.0/token"
                f"?grant_type=client_credentials"
                f"&client_id={self.api_key}"
                f"&client_secret={self.secret_key}"
            )
            def authenticate(timeout):
                response = requests.get(auth_url, timeout=timeout)
                return response.ok, response.json().get('access_token') if response.ok else None
            ok, token = sync_llm_operation(authenticate, _llm_timeout())
            if ok:
                self._access_token = token
                print(f"[OK] 百度文心一言客户端初始化成功 (模型: {self.model})")
        except RUN_STOP_ERRORS:
            raise
        except Exception as e:
            _logger.warning(f"百度文心一言客户端初始化失败: {e}")

    def is_available(self) -> bool:
        return self._access_token is not None

    @checked_llm_call
    def chat(self, messages: List[Dict[str, str]], **kwargs) -> LLMResponse:
        """发送对话请求 (P5-A.2: 返回 LLMResponse, P5-B: 注入 trace_id + 记录 metrics, P5-C: timeout + retry)"""
        trace_id = kwargs.pop("trace_id", None) or new_trace_id()
        provider = _provider_name(type(self).__name__)
        start = time.time()
        timeout_s = float(kwargs.get("timeout", _llm_timeout()))
        max_retries = max(0, int(kwargs.get("max_retries", _llm_max_retries())))

        # P6.G: LLM_MOCK=true 强制 mock
        if _should_use_mock(self):
            _log_mock_decision("Baidu", True)
            return self._mock_response(messages, trace_id=trace_id)
        if not self._access_token:
            return self._mock_response(messages, trace_id=trace_id)

        def _do_request():
            import requests

            url = (
                f"https://aip.baidubce.com/rpc/2.0/ai_custom/v1/"
                f"wenxinworkshop/chat/completions?access_token={self._access_token}"
            )
            payload = {
                "messages": messages,
                "temperature": kwargs.get("temperature", self.temperature),
                "max_tokens": kwargs.get("max_tokens", self.max_tokens),
            }
            return sync_llm_operation(lambda timeout: requests.post(url, json=payload, timeout=timeout), timeout_s)

        try:
            with native_model_call():
                response = _with_retry(
                    _do_request, max_retries=max_retries, base_delay=1.0, label="百度文心一言"
                )
            latency_ms = round((time.time() - start) * 1000, 2)
            if response.ok:
                result = response.json()
                content = result.get("result", "")
                usage = result.get("usage", {}) or {}
                usage_dict = {
                    "prompt_tokens": usage.get("prompt_tokens", 0) or 0,
                    "completion_tokens": usage.get("completion_tokens", 0) or 0,
                    "total_tokens": usage.get("total_tokens", 0) or 0,
                }
                finish_reason = result.get("finish_reason", "stop") or "stop"
                _logger.info(
                    "llm_call",
                    extra={
                        "event": "llm_call",
                        "trace_id": trace_id,
                        "provider": provider,
                        "model": self.model,
                        "latency_ms": latency_ms,
                        "prompt_tokens": usage_dict["prompt_tokens"],
                        "completion_tokens": usage_dict["completion_tokens"],
                        "total_tokens": usage_dict["total_tokens"],
                        "finish_reason": finish_reason,
                        "success": True,
                    },
                )
                get_metrics_collector().record(
                    provider=provider,
                    model=self.model,
                    latency_ms=latency_ms,
                    success=True,
                    prompt_tokens=usage_dict["prompt_tokens"],
                    completion_tokens=usage_dict["completion_tokens"],
                    total_tokens=usage_dict["total_tokens"],
                )
                return LLMResponse(
                    content=content,
                    model=self.model,
                    usage=usage_dict,
                    finish_reason=finish_reason,
                    latency_ms=latency_ms,
                    request_id=trace_id,
                )
            # 4xx/5xx
            error_class = f"http_{response.status_code}"
            _logger.warning(
                "llm_call_failed",
                extra={
                    "event": "llm_call_failed",
                    "trace_id": trace_id,
                    "provider": provider,
                    "model": self.model,
                    "latency_ms": latency_ms,
                    "error": error_class,
                    "success": False,
                },
            )
            get_metrics_collector().record(
                provider=provider,
                model=self.model,
                latency_ms=latency_ms,
                success=False,
                error=error_class,
            )
            if response.status_code in (400, 401, 403):
                # 认证/参数错误不降级 mock
                return LLMResponse(
                    content="",
                    model=self.model,
                    usage={"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                    finish_reason="error",
                    latency_ms=latency_ms,
                    request_id=trace_id,
                    error=error_class,
                )
            # 5xx/限流等可重试类 → 保持降级 mock
            mock_resp = self._mock_response(messages, trace_id=trace_id)
            mock_resp.error = error_class
            mock_resp.finish_reason = "error"
            return mock_resp
        except RUN_STOP_ERRORS:
            raise
        except Exception as e:
            latency_ms = round((time.time() - start) * 1000, 2)
            error_class = _classify_error(e)
            _logger.warning(
                "llm_call_failed",
                extra={
                    "event": "llm_call_failed",
                    "trace_id": trace_id,
                    "provider": provider,
                    "model": self.model,
                    "latency_ms": latency_ms,
                    "error": str(e),
                    "error_class": error_class,
                    "success": False,
                },
            )
            get_metrics_collector().record(
                provider=provider,
                model=self.model,
                latency_ms=latency_ms,
                success=False,
                error=error_class,
            )
            _logger.warning(f"百度文心一言 API调用失败 [{error_class}]: {e}")
            if _is_config_error(e):
                # 配置/参数/依赖类错误不降级 mock
                return LLMResponse(
                    content="",
                    model=self.model,
                    usage={"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                    finish_reason="error",
                    latency_ms=latency_ms,
                    request_id=trace_id,
                    error=f"{error_class}: {e}",
                )
            mock_resp = self._mock_response(messages, trace_id=trace_id)
            mock_resp.error = error_class
            mock_resp.finish_reason = "error"
            return mock_resp

    def _mock_response(self, messages, trace_id: Optional[str] = None) -> LLMResponse:
        return MockLLMClient().chat(messages, trace_id=trace_id)


class AliClient(LLMClient):
    """阿里通义千问客户端"""

    def __init__(
        self,
        api_key: str = None,
        model: str = "qwen-plus",
        temperature: float = 0.7,
        max_tokens: int = 2000,
    ):
        super().__init__(model, temperature, max_tokens)
        self.api_key = api_key or os.environ.get("ALI_API_KEY")
        self._client = None
        if self.api_key:
            self._init_client()

    def _init_client(self):
        try:
            from openai import OpenAI

            self._client = OpenAI(
                api_key=self.api_key,
                base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
                max_retries=0,
            )
            print(f"[OK] 阿里通义千问客户端初始化成功 (模型: {self.model})")
        except ImportError:
            _logger.warning("openai 包未安装,请运行: pip install openai")
            self._client = None
        except RUN_STOP_ERRORS:
            raise
        except Exception as e:
            _logger.warning(f"阿里通义千问客户端初始化失败: {e}")
            self._client = None

    def is_available(self) -> bool:
        return self._client is not None

    @checked_llm_call
    def chat(self, messages: List[Dict[str, str]], **kwargs) -> LLMResponse:
        """发送对话请求 (P5-A.2: 返回 LLMResponse, P5-B: 注入 trace_id + 记录 metrics)"""
        trace_id = kwargs.pop("trace_id", None) or new_trace_id()
        # P6.G: LLM_MOCK=true 强制 mock
        if _should_use_mock(self):
            _log_mock_decision("Ali", True)
            return self._mock_response(messages, trace_id=trace_id)
        if not self._client:
            return self._mock_response(messages, trace_id=trace_id)
        return self._call_openai_sdk(
            messages, kwargs, error_label="阿里通义千问", trace_id=trace_id
        )

    def _mock_response(self, messages, trace_id: Optional[str] = None) -> LLMResponse:
        return MockLLMClient().chat(messages, trace_id=trace_id)


class MiniMaxClient(LLMClient):
    """MiniMax 海螺AI客户端"""

    def __init__(
        self,
        api_key: str = None,
        model: str = "MiniMax-M3",
        temperature: float = 0.7,
        max_tokens: int = 2000,
    ):
        super().__init__(model, temperature, max_tokens)
        self.api_key = api_key or os.environ.get("MINIMAX_API_KEY")
        self.group_id = os.environ.get("MINIMAX_GROUP_ID")
        self._client = None
        self._rate_limit_delay = 1.0  # 频率限制后的等待时间（秒）
        self._max_retries = 3  # 最大重试次数
        if self.api_key:
            self._init_client()

    def _init_client(self):
        try:
            from openai import OpenAI

            # P5-C: SSL 跳过由 INSECURE_SKIP_VERIFY 控制(默认 False)
            # 通过 http_client=httpx.Client(verify=False) 局部生效,不再污染全局环境变量
            import os

            insecure = os.environ.get("INSECURE_SKIP_VERIFY", "").lower() in (
                "1",
                "true",
                "yes",
                "on",
            )
            kwargs = {
                "api_key": self.api_key,
                "base_url": "https://api.minimax.cn/v1",
                "max_retries": 0,  # 禁用 SDK 内置重试,由 MiniMax 自有循环管
            }
            if insecure:
                import httpx

                kwargs["http_client"] = httpx.Client(verify=False)
                _logger.warning("MiniMax 客户端 SSL 验证已禁用 (INSECURE_SKIP_VERIFY=true)")

            self._client = OpenAI(**kwargs)
            print(f"[OK] MiniMax客户端初始化成功 (模型: {self.model})")
        except ImportError:
            _logger.warning("openai 包未安装,请运行: pip install openai")
            self._client = None
        except RUN_STOP_ERRORS:
            raise
        except Exception as e:
            _logger.warning(f"MiniMax客户端初始化失败: {e}")
            self._client = None

    def is_available(self) -> bool:
        return self._client is not None

    @checked_llm_call
    def chat(self, messages: List[Dict[str, str]], **kwargs) -> LLMResponse:
        """发送对话请求 (P5-A.2: 返回 LLMResponse,带指数退避重试; P5-B: 注入 trace_id + metrics; P5-C: timeout)"""
        trace_id = kwargs.pop("trace_id", None) or new_trace_id()
        provider = _provider_name(type(self).__name__)
        start = time.time()
        timeout_s = float(kwargs.get("timeout", _llm_timeout()))
        max_attempts = max(1, int(kwargs.get("max_retries", self._max_retries - 1)) + 1)

        # P6.G: LLM_MOCK=true 强制 mock
        if _should_use_mock(self):
            _log_mock_decision("MiniMax", True)
            return self._mock_response(messages, trace_id=trace_id)
        if not self._client:
            return self._mock_response(messages, trace_id=trace_id)

        with native_model_call():
            last_error = None

            for attempt in range(max_attempts):
                try:
                    request_options = {}
                    if kwargs.get('thinking') in ({'type': 'disabled'}, {'type': 'adaptive'}):
                        request_options['extra_body'] = {'thinking': kwargs['thinking']}
                    if kwargs.get('reasoning_effort') in ('low', 'medium', 'high', 'xhigh', 'max'):
                        request_options['reasoning_effort'] = kwargs['reasoning_effort']
                    def invoke(timeout):
                        return self._client.chat.completions.create(
                            model=self.model,
                            messages=messages,
                            temperature=kwargs.get("temperature", self.temperature),
                            max_tokens=kwargs.get("max_tokens", self.max_tokens),
                            timeout=timeout,
                            **request_options,
                            # SDK retries remain disabled in the existing factory.
                        )
                    response = sync_llm_operation(invoke, timeout_s)
                    latency_ms = round((time.time() - start) * 1000, 2)
                    usage_dict = {
                        "prompt_tokens": getattr(response.usage, "prompt_tokens", 0) or 0,
                        "completion_tokens": getattr(response.usage, "completion_tokens", 0) or 0,
                        "total_tokens": getattr(response.usage, "total_tokens", 0) or 0,
                    }
                    _logger.info(
                        "llm_call",
                        extra={
                            "event": "llm_call",
                            "trace_id": trace_id,
                            "provider": provider,
                            "model": response.model,
                            "latency_ms": latency_ms,
                            "prompt_tokens": usage_dict["prompt_tokens"],
                            "completion_tokens": usage_dict["completion_tokens"],
                            "total_tokens": usage_dict["total_tokens"],
                            "finish_reason": response.choices[0].finish_reason or "stop",
                            "success": True,
                            "attempts": attempt + 1,
                        },
                    )
                    get_metrics_collector().record(
                        provider=provider,
                        model=response.model,
                        latency_ms=latency_ms,
                        success=True,
                        prompt_tokens=usage_dict["prompt_tokens"],
                        completion_tokens=usage_dict["completion_tokens"],
                        total_tokens=usage_dict["total_tokens"],
                    )
                    return LLMResponse(
                        content=_strip_reasoning(response.choices[0].message.content),
                        model=response.model,
                        usage=usage_dict,
                        finish_reason=response.choices[0].finish_reason or "stop",
                        latency_ms=latency_ms,
                        request_id=trace_id,
                    )

                except RUN_STOP_ERRORS:
                    raise
                except Exception as e:
                    last_error = e

                    # P17: 瞬时错误(连接/超时/5xx/429/SSL)也指数退避重试,不只限流;
                    # 鉴权/参数类(4xx)不可重试,交给下方 _is_config_error 处理。
                    if _is_retryable_error(e):
                        if attempt + 1 >= max_attempts:
                            break
                        wait_time = self._rate_limit_delay * (2**attempt)  # 指数退避
                        print(
                            f"MiniMax API 请求失败({_classify_error(e)})，等待 {wait_time:.1f} 秒后重试 (尝试 {attempt + 1}/{max_attempts})"
                        )
                        provider_pause(wait_time)
                        continue
                    else:
                        # 其他错误，直接返回 mock
                        latency_ms = round((time.time() - start) * 1000, 2)
                        error_class = _classify_error(e)
                        _logger.warning(
                            "llm_call_failed",
                            extra={
                                "event": "llm_call_failed",
                                "trace_id": trace_id,
                                "provider": provider,
                                "model": self.model,
                                "latency_ms": latency_ms,
                                "error": str(e),
                                "error_class": error_class,
                                "success": False,
                                "attempts": attempt + 1,
                            },
                        )
                        get_metrics_collector().record(
                            provider=provider,
                            model=self.model,
                            latency_ms=latency_ms,
                            success=False,
                            error=error_class,
                        )
                        print(f"MiniMax API 调用失败 [{error_class}]: {e}")
                        if _is_config_error(e):
                            # 配置/参数/依赖类错误不降级 mock
                            return LLMResponse(
                                content="",
                                model=self.model,
                                usage={"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                                finish_reason="error",
                                latency_ms=latency_ms,
                                request_id=trace_id,
                                error=f"{error_class}: {e}",
                            )
                        mock_resp = self._mock_response(messages, trace_id=trace_id)
                        mock_resp.error = error_class
                        mock_resp.finish_reason = "error"
                        return mock_resp

            # 所有重试都失败
            latency_ms = round((time.time() - start) * 1000, 2)
            error_class = _classify_error(last_error) if last_error else "max_retries_exceeded"
            _logger.warning(
                "llm_call_failed",
                extra={
                    "event": "llm_call_failed",
                    "trace_id": trace_id,
                    "provider": provider,
                    "model": self.model,
                    "latency_ms": latency_ms,
                    "error": f"max attempts {max_attempts} exhausted: {last_error}",
                    "error_class": error_class,
                    "success": False,
                    "attempts": max_attempts,
                },
            )
            get_metrics_collector().record(
                provider=provider,
                model=self.model,
                latency_ms=latency_ms,
                success=False,
                error=error_class,
            )
            print(f"MiniMax API 尝试 {max_attempts} 次后仍失败 [{error_class}]: {last_error}")
            if last_error is not None and _is_config_error(last_error):
                # 配置/参数/依赖类错误不降级 mock
                return LLMResponse(
                    content="",
                    model=self.model,
                    usage={"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                    finish_reason="error",
                    latency_ms=latency_ms,
                    request_id=trace_id,
                    error=f"{error_class}: {last_error}",
                )
            mock_resp = self._mock_response(messages, trace_id=trace_id)
            mock_resp.error = error_class
            mock_resp.finish_reason = "error"
            return mock_resp

    def _mock_response(self, messages, trace_id: Optional[str] = None) -> LLMResponse:
        return MockLLMClient().chat(messages, trace_id=trace_id)


class DeepSeekClient(LLMClient):
    """DeepSeek 客户端"""

    def __init__(
        self,
        api_key: str = None,
        model: str = "deepseek-chat",
        temperature: float = 0.7,
        max_tokens: int = 2000,
    ):
        super().__init__(model, temperature, max_tokens)
        self.api_key = api_key or os.environ.get("DEEPSEEK_API_KEY")
        self._client = None
        if self.api_key:
            self._init_client()

    def _init_client(self):
        try:
            from openai import OpenAI

            self._client = OpenAI(
                api_key=self.api_key, base_url="https://api.deepseek.com", max_retries=0
            )
            print(f"[OK] DeepSeek客户端初始化成功 (模型: {self.model})")
        except ImportError:
            _logger.warning("openai 包未安装,请运行: pip install openai")
            self._client = None
        except RUN_STOP_ERRORS:
            raise
        except Exception as e:
            _logger.warning(f"DeepSeek客户端初始化失败: {e}")
            self._client = None

    def is_available(self) -> bool:
        return self._client is not None

    @checked_llm_call
    def chat(self, messages: List[Dict[str, str]], **kwargs) -> LLMResponse:
        """发送对话请求 (P5-A.2: 返回 LLMResponse, P5-B: 注入 trace_id + 记录 metrics)"""
        trace_id = kwargs.pop("trace_id", None) or new_trace_id()
        # P6.G: LLM_MOCK=true 强制 mock
        if _should_use_mock(self):
            _log_mock_decision("DeepSeek", True)
            return self._mock_response(messages, trace_id=trace_id)
        if not self._client:
            return self._mock_response(messages, trace_id=trace_id)
        return self._call_openai_sdk(messages, kwargs, error_label="DeepSeek", trace_id=trace_id)

    def _mock_response(self, messages, trace_id: Optional[str] = None) -> LLMResponse:
        return MockLLMClient().chat(messages, trace_id=trace_id)


class MockLLMClient(LLMClient):
    """Mock LLM客户端（用于测试）"""

    def is_available(self) -> bool:
        return True

    def chat_stream(self, messages: List[Dict[str, str]], **kwargs):
        """Mock 流:把整段回答切成小片 yield,便于测试验证 delta 事件逐片到达。"""
        resp = self.chat(messages, **kwargs)
        text = getattr(resp, "content", None) or ""
        for start in range(0, len(text), 8):
            checkpoint_current_run()
            yield text[start:start + 8]

    @checked_llm_call
    def chat(self, messages: List[Dict[str, str]], **kwargs) -> LLMResponse:
        """返回Mock响应 (P5-A.2: 统一返回 LLMResponse, P5-B: 注入 trace_id + 记录 metrics)"""
        trace_id = kwargs.get("trace_id") or new_trace_id()
        provider = _provider_name(type(self).__name__)
        start = time.time()
        last_message = messages[-1]["content"] if messages else ""

        if "碳" in last_message:
            content = "碳中和是指通过植树造林、节能减排等方式，抵消自身产生的二氧化碳排放，实现二氧化碳'净零排放'。"
        elif "建议" in last_message or "推荐" in last_message:
            content = "推荐你尝试以下低碳行动：1) 短距离出行选择步行或骑行；2) 购物时自带环保袋；3) 减少食物浪费。"
        else:
            content = "好的，让我来回答你的问题..."

        latency_ms = round((time.time() - start) * 1000, 2)
        _logger.info(
            "llm_call",
            extra={
                "event": "llm_call",
                "trace_id": trace_id,
                "provider": provider,
                "model": "mock",
                "latency_ms": latency_ms,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
                "finish_reason": "stop",
                "success": True,
            },
        )
        get_metrics_collector().record(
            provider=provider,
            model="mock",
            latency_ms=latency_ms,
            success=True,
        )
        return LLMResponse(
            content=content,
            model="mock",
            usage={"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
            finish_reason="stop",
            latency_ms=latency_ms,
            request_id=trace_id,
        )


# ========== 贝叶斯模型路由器 ==========


class BetaDistribution:
    """Beta分布实现，用于贝叶斯推断的成功率建模"""

    def __init__(self, alpha: float = 1.0, beta: float = 1.0):
        self.alpha = alpha  # 成功次数 + 1（Beta(1,1) 为均匀先验）
        self.beta = beta  # 失败次数 + 1

    def sample(self) -> float:
        """从Beta分布中采样（使用Gamma函数近似）"""
        if self.alpha < 1:
            self.alpha = 1.0
        if self.beta < 1:
            self.beta = 1.0
        try:
            import numpy as np

            return float(np.random.beta(self.alpha, self.beta))
        except ImportError:
            return self._approx_sample()

    def _approx_sample(self) -> float:
        """无NumPy时的近似采样（使用均值-方差高斯混合 + 边界裁剪）"""
        mean = self.alpha / (self.alpha + self.beta)
        std = math.sqrt(
            (self.alpha * self.beta)
            / ((self.alpha + self.beta) ** 2 * (self.alpha + self.beta + 1))
        )
        # 加入足够的随机性（标准差至少0.15，确保有探索），再用均匀噪声增强
        sample_val = mean + random.gauss(0, max(std, 0.15)) + random.uniform(-0.1, 0.1)
        return max(0.005, min(0.995, sample_val))

    def mean(self) -> float:
        """Beta分布的均值"""
        return self.alpha / (self.alpha + self.beta)

    def variance(self) -> float:
        """Beta分布的方差"""
        denom = (self.alpha + self.beta) ** 2 * (self.alpha + self.beta + 1)
        return (self.alpha * self.beta) / denom if denom > 0 else 0.0

    def update(self, success: bool, cost_ms: float = None, confidence: float = 1.0):
        """
        根据观测结果更新Beta分布参数

        Args:
            success: 请求是否成功
            cost_ms: 保留未使用(位置参数兼容: ModelStats.record_call 以位置
                     参数传入 latency_ms,函数体不消费;勿删,否则调用崩)
            confidence: 响应置信度（0-1），由LLM输出质量评估
        """
        if success:
            self.alpha += confidence
        else:
            self.beta += 1.0

    def to_dict(self) -> Dict:
        return {"alpha": self.alpha, "beta": self.beta, "mean": round(self.mean(), 4)}


class ModelStats:
    """单个模型的统计信息"""

    def __init__(self, model_name: str, provider: str):
        self.model_name = model_name
        self.provider = provider
        self.success_dist = BetaDistribution(1.0, 1.0)
        self.total_calls = 0
        self.success_calls = 0
        self.failed_calls = 0
        self.total_cost_ms = 0.0
        self.avg_latency_ms = 0.0
        self.history: List[Dict] = []
        self._lock = threading.Lock()

    def record_call(self, success: bool, latency_ms: float, response: str = ""):
        """记录一次调用"""
        with self._lock:
            self.total_calls += 1
            self.total_cost_ms += latency_ms
            self.avg_latency_ms = self.total_cost_ms / self.total_calls

            # 评估响应质量（简单启发式）
            quality = self._assess_quality(response, success)
            self.success_dist.update(success, latency_ms, quality)

            if success:
                self.success_calls += 1
            else:
                self.failed_calls += 1

            self.history.append(
                {
                    "timestamp": datetime.now().isoformat(),
                    "success": success,
                    "latency_ms": round(latency_ms, 1),
                    "quality": quality,
                }
            )
            # 保留最近100条历史
            if len(self.history) > 100:
                self.history = self.history[-100:]

    def _assess_quality(self, response: str, success: bool) -> float:
        """评估响应质量（0-1）"""
        if not success:
            return 0.1
        if not response:
            return 0.3

        quality = 0.6  # 基础分（提高默认分，减少对探索的干扰）

        # 有实质内容加分
        if len(response) > 50:
            quality += 0.1
        if len(response) > 200:
            quality += 0.1

        # 检查是否Mock响应（轻微降权，不完全排除）
        mock_indicators = ["好的，让我来回答", "[模拟]", "[Mock]", "mock response"]
        mock_count = sum(1 for ind in mock_indicators if ind in response)
        quality -= mock_count * 0.05  # 每个指标只扣0.05

        # 是否有中文（加分，因为项目面向中文用户）
        has_chinese = any("\u4e00" <= c <= "\u9fff" for c in response)
        if has_chinese:
            quality += 0.1

        return max(0.1, min(1.0, quality))

    def success_rate(self) -> float:
        if self.total_calls == 0:
            return 0.0
        return self.success_calls / self.total_calls

    def to_dict(self) -> Dict:
        return {
            "model": self.model_name,
            "provider": self.provider,
            "total_calls": self.total_calls,
            "success_calls": self.success_calls,
            "failed_calls": self.failed_calls,
            "success_rate": round(self.success_rate(), 4),
            "avg_latency_ms": round(self.avg_latency_ms, 1),
            "success_dist": self.success_dist.to_dict(),
            "last_call": self.history[-1] if self.history else None,
        }


class BayesianModelRouter:
    """
    贝叶斯模型路由器

    使用Beta-Bernoulli多臂老虎机框架对多个LLM模型进行概率建模，
    支持Thompson Sampling和UCB两种选择策略，自动学习最优模型。

    核心思想：
    - 每个模型的成功率建模为Beta分布
    - 每次调用后根据结果更新后验分布
    - 选择时从各模型的后验分布中采样，选择采样值最高的模型
    """

    STRATEGY_THOMPSON = "thompson"  # Thompson Sampling - 探索/利用平衡
    STRATEGY_UCB = "ucb"  # Upper Confidence Bound - 乐观估计
    STRATEGY_GREEDY = "greedy"  # 简单贪心 - 始终选最高均值
    STRATEGY_RANDOM = "random"  # 随机探索

    def __init__(
        self,
        strategy: str = STRATEGY_THOMPSON,
        exploration_weight: float = 2.0,
        min_samples: int = 3,
        auto_add_clients: bool = True,
    ):
        self.strategy = strategy
        self.exploration_weight = exploration_weight  # UCB的探索系数
        self.min_samples = min_samples  # 最少采样次数后才考虑选择
        self.auto_add = auto_add_clients

        self._models: Dict[str, ModelStats] = {}
        self._clients: Dict[str, LLMClient] = {}
        # RLock: get_recommendation() 嵌套调用 get_best_model(),普通 Lock 会同线程死锁
        self._lock = threading.RLock()
        self._total_decisions = 0

        if auto_add_clients:
            self._register_default_clients()

    def _register_default_clients(self):
        """注册默认的LLM客户端"""
        default_providers = {
            "openai": ("gpt-4o-mini", OpenAIClient),
            "deepseek": ("deepseek-chat", DeepSeekClient),
            "zhipu": ("glm-4-flash", ZhipuClient),
            "minimax": ("MiniMax-M3", MiniMaxClient),
            "ali": ("qwen-plus", AliClient),
        }

        for name, (model, client_cls) in default_providers.items():
            try:
                client = client_cls()
                self.register_model(name, client, model)
            except RUN_STOP_ERRORS:
                raise
            except Exception as e:
                print(f"[BayesianRouter] 注册 {name} 失败: {e}")

    def register_model(self, model_id: str, client: LLMClient, model_name: str = None):
        """注册一个模型到路由器"""
        with self._lock:
            if model_id not in self._models:
                self._models[model_id] = ModelStats(model_name or model_id, model_id)
            self._clients[model_id] = client

    def unregister_model(self, model_id: str):
        """从路由器移除一个模型"""
        with self._lock:
            self._models.pop(model_id, None)
            self._clients.pop(model_id, None)

    def select_model(self) -> str:
        """
        根据当前策略选择最优模型

        Returns:
            被选中的模型ID
        """
        with self._lock:
            available = [mid for mid in self._models if self._models[mid].total_calls > 0]
            if not available:
                return list(self._models.keys())[0] if self._models else "openai"

            if self.strategy == self.STRATEGY_THOMPSON:
                return self._select_thompson(available)
            elif self.strategy == self.STRATEGY_UCB:
                return self._select_ucb(available)
            elif self.strategy == self.STRATEGY_GREEDY:
                return self._select_greedy(available)
            else:
                return self._select_random(available)

    def _select_thompson(self, available: List[str]) -> str:
        """Thompson Sampling: 从每个模型的Beta分布中采样，选择最高的"""
        scores = {}
        for mid in available:
            dist = self._models[mid].success_dist
            score = dist.sample()
            # 在采样值上叠加轻微的均匀噪声，增加探索多样性
            noise = random.uniform(-0.05, 0.05)
            scores[mid] = score + noise

        best = max(scores, key=scores.get)
        self._log_decision("Thompson", scores, best)
        return best

    def _select_ucb(self, available: List[str]) -> str:
        """
        UCB (Upper Confidence Bound):
        score = mean + sqrt(2 * ln(N) / n_i)
        其中 N=总调用数，n_i=模型i的调用数
        """
        N = sum(self._models[mid].total_calls for mid in available)
        scores = {}

        for mid in available:
            stats = self._models[mid]
            mean = stats.success_dist.mean()
            n = stats.total_calls

            if n < self.min_samples:
                # 样本不足时给予探索奖励
                exploration_bonus = self.exploration_weight * math.sqrt(math.log(N + 1) / n)
            else:
                exploration_bonus = self.exploration_weight * math.sqrt(math.log(N + 1) / n)

            scores[mid] = mean + exploration_bonus

        best = max(scores, key=scores.get)
        self._log_decision("UCB", scores, best)
        return best

    def _select_greedy(self, available: List[str]) -> str:
        """贪心选择：始终选均值最高的"""
        scores = {mid: self._models[mid].success_dist.mean() for mid in available}
        best = max(scores, key=scores.get)
        self._log_decision("Greedy", scores, best)
        return best

    def _select_random(self, available: List[str]) -> str:
        """随机选择（用于冷启动探索）"""
        best = random.choice(available)
        self._log_decision("Random", {mid: 1.0 for mid in available}, best)
        return best

    def _log_decision(self, strategy: str, scores: Dict[str, float], chosen: str):
        self._total_decisions += 1
        if self._total_decisions % 20 == 0:
            debug_info = ", ".join(
                f"{mid}:{v:.3f}" for mid, v in sorted(scores.items(), key=lambda x: -x[1])
            )
            print(
                f"[BayesianRouter] #{self._total_decisions} [{strategy}] 选择: {chosen} | 评分: {debug_info}"
            )

    def record_result(self, model_id: str, success: bool, latency_ms: float, response: str = ""):
        """记录某模型的调用结果，用于更新后验分布"""
        with self._lock:
            if model_id in self._models:
                self._models[model_id].record_call(success, latency_ms, response)

    @checked_llm_call
    def chat(
        self,
        messages: List[Dict[str, str]],
        model_id: str = None,
        force_model: str = None,
        **kwargs,
    ) -> LLMResponse:
        """
        贝叶斯路由的chat接口 (P5-A.2: 返回 LLMResponse)

        Args:
            messages: 对话消息
            model_id: 可选，指定模型ID
            force_model: 可选，强制使用某模型（绕过贝叶斯选择）
            **kwargs: 传递给LLM的参数

        Returns:
            LLMResponse
        """
        if force_model:
            target = force_model
        elif model_id:
            target = model_id
        else:
            target = self.select_model()

        if target not in self._clients:
            # fallback
            available_clients = list(self._clients.keys())
            if not available_clients:
                # P5-B: 记录到 metrics
                get_metrics_collector().record(
                    provider="bayesian",
                    model="router",
                    latency_ms=0.0,
                    success=False,
                    error="no_available_clients",
                )
                return LLMResponse(
                    content="[BayesianRouter] 没有任何可用的LLM客户端",
                    model="bayesian-router",
                    usage={"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                    finish_reason="error",
                    error="no_available_clients",
                    request_id=new_trace_id(),
                )
            target = random.choice(available_clients)

        client = self._clients[target]
        trace_id = new_trace_id()
        start = time.time()

        try:
            # 透传 trace_id 到子 client(若有)
            kwargs_with_tid = {**kwargs, "trace_id": trace_id}
            response = client.chat(messages, **kwargs_with_tid)
            latency_ms = round((time.time() - start) * 1000, 2)
            success = self._is_valid_response(response)
            self.record_result(
                target,
                success,
                latency_ms,
                response.content if hasattr(response, "content") else str(response),
            )
            # 若子 client 已经填了 latency,router 的测量值覆盖(更准,含路由开销)
            try:
                response.latency_ms = latency_ms
                # 保留 router 生成的 trace_id(若子 client 没用就用 router 的)
                if not response.request_id:
                    response.request_id = trace_id
            except RUN_STOP_ERRORS:
                raise
            except Exception:
                pass
            _logger.info(
                "bayesian_route",
                extra={
                    "event": "bayesian_route",
                    "trace_id": trace_id,
                    "provider": "bayesian",
                    "model": target,
                    "latency_ms": latency_ms,
                    "success": success,
                },
            )
            return response
        except RUN_STOP_ERRORS:
            raise
        except Exception as e:
            latency_ms = round((time.time() - start) * 1000, 2)
            self.record_result(target, False, latency_ms, "")
            get_metrics_collector().record(
                provider="bayesian",
                model=target,
                latency_ms=latency_ms,
                success=False,
                error=str(e),
            )
            _logger.warning(
                "bayesian_route_failed",
                extra={
                    "event": "bayesian_route_failed",
                    "trace_id": trace_id,
                    "provider": "bayesian",
                    "model": target,
                    "latency_ms": latency_ms,
                    "error": str(e),
                    "success": False,
                },
            )
            print(f"[BayesianRouter] 模型 {target} 调用异常: {e}")
            return LLMResponse(
                content=f"[错误] 调用失败: {e}",
                model=target,
                usage={"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                finish_reason="error",
                error=str(e),
                latency_ms=latency_ms,
                request_id=trace_id,
            )

    def _is_valid_response(self, response) -> bool:
        """判断响应是否有效 (P5-A.2: 兼容 LLMResponse)"""
        if not response:
            return False
        content = response.content if hasattr(response, "content") else str(response)
        if not content:
            return False
        if hasattr(response, "error") and response.error:
            return False
        invalid_patterns = ["[错误]", "调用失败", "rate limit", "timeout", "exception", "Error"]
        return not any(p.lower() in content.lower() for p in invalid_patterns)

    def get_all_stats(self) -> Dict[str, Any]:
        """获取所有模型的统计信息"""
        with self._lock:
            return {mid: stats.to_dict() for mid, stats in self._models.items()}

    def get_best_model(self) -> str:
        """获取当前最优模型（按均值）"""
        with self._lock:
            if not self._models:
                return "openai"
            return max(self._models, key=lambda m: self._models[m].success_dist.mean())

    def get_recommendation(self) -> Dict[str, Any]:
        """获取模型推荐和理由"""
        with self._lock:
            best = self.get_best_model()
            best_stats = self._models.get(best)
            if not best_stats:
                return {"recommended": "openai", "reason": "默认推荐"}

            reason_parts = []
            rate = best_stats.success_rate()
            if rate > 0.8:
                reason_parts.append(f"成功率高({rate:.0%})")
            elif rate > 0.5:
                reason_parts.append(f"成功率中等({rate:.0%})")
            else:
                reason_parts.append("作为主要候选")

            if best_stats.avg_latency_ms > 0:
                reason_parts.append(f"平均延迟{best_stats.avg_latency_ms:.0f}ms")

            return {
                "recommended": best,
                "reason": "、".join(reason_parts),
                "stats": best_stats.to_dict(),
            }

    def set_strategy(self, strategy: str):
        """动态切换选择策略"""
        valid = {
            self.STRATEGY_THOMPSON,
            self.STRATEGY_UCB,
            self.STRATEGY_GREEDY,
            self.STRATEGY_RANDOM,
        }
        if strategy not in valid:
            print(f"[BayesianRouter] 无效策略: {strategy}，可用: {valid}")
            return
        self.strategy = strategy
        print(f"[BayesianRouter] 策略切换为: {strategy}")

    def summary(self) -> str:
        """生成路由器的可读摘要"""
        with self._lock:
            lines = [
                f"[BayesianRouter 摘要] 策略: {self.strategy} | 总决策: {self._total_decisions}"
            ]
            if not self._models:
                return "\n".join(lines) + "\n  (无注册模型)"

            for mid, stats in sorted(self._models.items(), key=lambda x: -x[1].success_dist.mean()):
                mean = stats.success_dist.mean()
                lines.append(
                    f"  {mid}: 调用{stats.total_calls}次 | "
                    f"成功率{stats.success_rate():.1%} | "
                    f"Beta({stats.success_dist.alpha:.1f},{stats.success_dist.beta:.1f}) | "
                    f"延迟{stats.avg_latency_ms:.0f}ms"
                )
            return "\n".join(lines)


class BayesianLLMClient(LLMClient):
    """
    贝叶斯LLM客户端 - 封装 BayesianModelRouter，提供与普通客户端一致的接口

    用法:
        client = BayesianLLMClient()          # 默认 Thompson Sampling
        client = BayesianLLMClient(strategy="ucb")  # 使用 UCB 策略

        # 注册自定义模型
        client.router.register_model("my-gpt4", OpenAIClient(model="gpt-4"), "gpt-4")

        # 正常使用
        response = client.chat([{"role": "user", "content": "你好"}])

        # 查看统计
        print(client.router.summary())
        print(client.router.get_recommendation())
    """

    def __init__(
        self,
        strategy: str = BayesianModelRouter.STRATEGY_THOMPSON,
        exploration_weight: float = 2.0,
        min_samples: int = 3,
        **kwargs,
    ):
        super().__init__(**kwargs)
        self.router = BayesianModelRouter(
            strategy=strategy,
            exploration_weight=exploration_weight,
            min_samples=min_samples,
            auto_add_clients=True,
        )
        print(f"[OK] 贝叶斯LLM客户端初始化成功 (策略: {strategy})")

    @checked_llm_call
    def chat(self, messages: List[Dict[str, str]], **kwargs) -> LLMResponse:
        """P5-A.2: 透传 router.chat() 的 LLMResponse"""
        return self.router.chat(messages, **kwargs)

    def is_available(self) -> bool:
        return len(self.router._clients) > 0

    def set_strategy(self, strategy: str):
        self.router.set_strategy(strategy)

    def get_stats(self) -> Dict:
        return self.router.get_all_stats()

    def summary(self) -> str:
        return self.router.summary()


def create_llm_client(provider: str = "openai", **kwargs) -> LLMClient:
    """
    工厂函数：创建LLM客户端

    Args:
        provider: 提供商 (openai, zhipu, baidu, ali, deepseek, mock, bayesian)
        **kwargs: 其他参数

    Returns:
        LLMClient实例
    """
    if provider == "bayesian":
        strategy = kwargs.pop("strategy", BayesianModelRouter.STRATEGY_THOMPSON)
        exploration_weight = kwargs.pop("exploration_weight", 2.0)
        min_samples = kwargs.pop("min_samples", 3)
        return BayesianLLMClient(
            strategy=strategy,
            exploration_weight=exploration_weight,
            min_samples=min_samples,
            model=kwargs.get("model", "multi"),
            temperature=kwargs.get("temperature", 0.7),
            max_tokens=kwargs.get("max_tokens", 2000),
        )
    elif provider == "openai":
        return OpenAIClient(**kwargs)
    elif provider == "minimax":
        return MiniMaxClient(**kwargs)
    elif provider == "zhipu":
        return ZhipuClient(**kwargs)
    elif provider == "baidu":
        return BaiduClient(**kwargs)
    elif provider == "ali":
        return AliClient(**kwargs)
    elif provider == "deepseek":
        return DeepSeekClient(**kwargs)
    elif provider == "local":
        _logger.warning("本地模型支持待实现,使用 Mock 客户端")
        return MockLLMClient(**kwargs)
    else:
        _logger.warning(f"未知的LLM provider: {provider},使用Mock客户端")
        return MockLLMClient(**kwargs)


# 全局LLM客户端实例
_llm_client: Optional[LLMClient] = None
_llm_client_lock = threading.Lock()

# P17: per-user LLM 客户端缓存(user_id -> client)与请求级用户上下文
from contextvars import ContextVar  # noqa: E402

_current_user_ctx: ContextVar = ContextVar("llm_current_user_id", default=None)
_user_llm_clients: Dict[str, LLMClient] = {}
_user_clients_lock = threading.Lock()


def set_llm_user(user_id: Optional[str]) -> None:
    """设置当前请求的 LLM 用户上下文(get_llm_client 会据此解析 per-user key)。

    在请求入口(router/chat)设置一次,ContextVar 线程/协程隔离,不跨请求泄漏。
    """
    _current_user_ctx.set(user_id)


def _get_global_client() -> LLMClient:
    """全局客户端(无用户上下文时使用,读 owner 的 .env key)"""
    global _llm_client
    if _llm_client is None:
        with _llm_client_lock:
            if _llm_client is None:
                provider = os.environ.get("API_PROVIDER", os.environ.get("LLM_PROVIDER", "openai"))
                model = os.environ.get("API_MODEL", os.environ.get("LLM_MODEL", "gpt-4o-mini"))
                temperature = float(os.environ.get("LLM_TEMPERATURE", "0.7"))
                # 关键修复:不传通用 api_key,让各 provider 客户端读各自的 <PROVIDER>_API_KEY。
                _llm_client = create_llm_client(
                    provider=provider, model=model, temperature=temperature
                )
    return _llm_client


def _get_user_client(user_id: str) -> Optional[LLMClient]:
    """按 user_id 解析 per-user 客户端;无 key 返 None(严格阻断,不 fallback owner)"""
    from llm.user_keys import get_key

    info = get_key(user_id)
    if not info:
        return None
    api_key, provider, model = info
    with _user_clients_lock:
        cached = _user_llm_clients.get(user_id)
    if cached is not None:
        return cached
    temperature = float(os.environ.get("LLM_TEMPERATURE", "0.7"))
    if not model:
        from llm.user_keys import PROVIDER_DEFAULT_MODELS
        model = PROVIDER_DEFAULT_MODELS.get(provider, "gpt-4o-mini")
    client = create_llm_client(
        provider=provider, api_key=api_key, model=model, temperature=temperature
    )
    with _user_clients_lock:
        _user_llm_clients[user_id] = client
    return client


def get_llm_client(user_id: Optional[str] = None) -> Optional[LLMClient]:
    """获取 LLM 客户端(线程安全)。

    P17:
      - user_id 显式传入,或当前上下文(set_llm_user 设置)→ per-user key;无 key 返 None。
      - 无用户上下文 → 全局 owner 客户端(系统/内部调用)。
    """
    uid = user_id if user_id is not None else _current_user_ctx.get()
    if uid:
        return _get_user_client(str(uid))
    return _get_global_client()


def reset_user_llm_client(user_id: str) -> None:
    """清除某用户的缓存客户端(其 key 变更后调用)"""
    with _user_clients_lock:
        _user_llm_clients.pop(user_id, None)


def get_bayesian_client(
    strategy: str = BayesianModelRouter.STRATEGY_THOMPSON, **kwargs
) -> BayesianLLMClient:
    """
    获取贝叶斯路由LLM客户端（便捷函数）

    Args:
        strategy: 选择策略 (thompson, ucb, greedy, random)
        **kwargs: 其他参数传递给 BayesianModelRouter

    Returns:
        BayesianLLMClient实例
    """
    return BayesianLLMClient(
        strategy=strategy,
        exploration_weight=kwargs.get("exploration_weight", 2.0),
        min_samples=kwargs.get("min_samples", 3),
    )


def reset_llm_client():
    """重置LLM客户端（重新初始化）"""
    global _llm_client
    with _llm_client_lock:
        _llm_client = None


# ========== Prompt 模板 ==========

SYSTEM_PROMPT = """你是一个专业、友好的绿色低碳智能助手，名叫"绿宝"。

你的主要职责是：
1. 回答用户关于绿色低碳生活的问题
2. 提供个性化的低碳行动建议
3. 科普环保知识和政策
4. 鼓励和引导用户采取环保行动

回答原则：
- 用词专业但易懂，避免过多术语
- 根据用户的知识水平调整解释深度
- 每次回答尽量提供具体的行动建议
- 语气友善、正向，激励用户而非说教
- 先用1-2句给结论，再给最多3条建议；默认约150-350字，用户要求详细说明时再展开
- 用简短标题、列表或对比表组织回答，不重复问题、不反复总结、不逐项复述已有路线卡片
- 涉及数字只引用工具或知识库结果，注明来源和估算条件；缺少参数时追问，不编造数字

记住：你是一个助手，帮助用户更好地理解和实践低碳生活。"""


def build_chat_prompt(
    user_message: str,
    user_profile: Dict[str, Any] = None,
    rag_context: str = None,
    conversation_history: List[Dict] = None,
    working_memory: str = None,
    current_location: Dict[str, Any] = None,
    wiki_context: Dict[str, Any] = None,
    recent_memories=None,
    task_context=None,
    conversation_id=None,
    user_id=None,
    retrieved_knowledge=None,
    application_instructions=None,
) -> List[Dict[str, str]]:
    """
    构建聊天Prompt

    Args:
        user_message: 用户消息
        user_profile: 用户画像
        rag_context: RAG检索到的上下文
        conversation_history: 对话历史
        working_memory: P4-H 工作记忆 prompt 片段(由 working.snapshot_for_prompt 生成)

    Returns:
        消息列表
    """
    from agent.behavior import behavior_guardrails
    messages = [{"role": "system", "content": SYSTEM_PROMPT + behavior_guardrails()}]
    # Code-owned policy only. HTTP/model data is never mapped to this argument.
    if application_instructions:
        messages.append({'role': 'system', 'content': str(application_instructions)[:2000]})

    # 添加用户画像上下文
    if user_profile:
        profile_context = _build_profile_context(user_profile)
        if profile_context:
            messages.append({"role": "system", "content": f"[用户画像]\n{profile_context}"})
        from user_profile.theory_profile import prompt_context as behavior_profile_context
        behavior_context = behavior_profile_context(user_profile, user_message)
        if behavior_context:
            messages.append({'role': 'system', 'content': '[与当前目标相关的已确认画像数据]\n' + behavior_context})
        from user_profile.theory_profile import stage_guidance
        guidance = stage_guidance(user_profile, user_message)
        if guidance:
            messages.append({'role': 'system', 'content': guidance})
        else:
            try:
                from agent.behavior_closure import closure_enabled, select_behavior_scaffold
                if closure_enabled():
                    st = (user_profile.get("eco_profile") or {}).get("behavior_stage") or "意向"
                    scaf = select_behavior_scaffold(stage=st)
                    if scaf.get("prompt_directive"):
                        messages.append({"role": "system", "content": "[行动支架指引] " + scaf["prompt_directive"]})
            except Exception:
                pass
        from user_profile.theory_profile import explanation_choice
        length = {'brief':'short','detailed':'long','layered':'medium'}.get(explanation_choice(user_profile,user_message)) or (user_profile.get("preferences") or {}).get("response_length")
        if length in ("short", "medium", "long"):
            messages.append({"role": "system", "content": {
                "short": "用户偏好简短回答：先给结论，只保留必要步骤。",
                "medium": "用户偏好重点加步骤：简明说明原因和可执行步骤。",
                "long": "用户偏好详细解释：给出依据、步骤和关键限制。",
            }[length]})

    if current_location:
        messages.append({"role": "system", "content": "[定位线索] " + str(current_location) +
                         "。画像或IP城市不代表实时位置；默认城市不代表用户位置。精确出发点需要近期浏览器坐标或用户选点。"})

    # Wiki is account-scoped persistent context, independent of public knowledge.
    from user_profile.wiki_context import prepare_wiki_context, wiki_prompt_message
    if wiki_context is None and user_profile:
        wiki_context = prepare_wiki_context(user_id or user_profile.get('user_id'), user_message, user_profile)
    wiki_message = wiki_prompt_message(wiki_context)
    from agent.context_pack import build_context_pack
    from user_profile.domains import profile_memory_context
    sources = []
    for item in retrieved_knowledge or []:
        if not isinstance(item, dict):
            continue
        # The body and its evidence travel together. In particular, an itinerary
        # supplies retrieved_knowledge without the optional legacy rag_context.
        # Copy only public evidence fields, never provider/debug/account metadata.
        metadata = dict(item['metadata']) if isinstance(item.get('metadata'), dict) else {}
        metadata.update({key: value for key, value in item.items()
                         if key != 'metadata' and value is not None})
        record = {key: metadata[key] for key in (
            'title', 'source', 'source_url', 'evidence_status', 'content',
            'unit', 'factor_unit', 'boundary', 'formula', 'assumptions',
            'year', 'reporting_year', 'version', 'geography', 'reference_scope',
            'geography_transfer', 'requested_geography', 'historical_reference',
            'carbon_boundary', 'carbon_factor_unit', 'carbon_factor_source',
            'carbon_factor_version', 'carbon_reference_scope', 'carbon_formula',
            'carbon_assumptions',
        ) if key in metadata}
        record['evidence_status'] = record.get('evidence_status') or 'unverified'
        sources.append(record)
    knowledge = {'content': rag_context or '', 'sources': sources} if sources else rag_context
    eff_uid = user_id or (user_profile or {}).get('user_id', 'anonymous')
    eff_task = task_context
    if eff_task is None and eff_uid and eff_uid != 'anonymous' and conversation_id:
        try:
            from memory.session_state import SessionStateStore
            eff_task = SessionStateStore().get(eff_uid, conversation_id)
        except Exception:
            eff_task = None
    pack = build_context_pack(user_id=eff_uid,
                              conversation_id=conversation_id, task=eff_task,
                              profile=profile_memory_context(user_profile or {}),
                              working_memory=working_memory, memories=recent_memories,
                              wiki=wiki_message, knowledge=knowledge)
    messages.extend(pack.messages())

    # One shared contract; use modern 4800-token / 6-turn budget in live prompts (idempotent if pre-compacted).
    if conversation_history:
        from agent.context_compactor import prepare_history, MODERN_HISTORY_BUDGET_TOKENS, MODERN_KEEP_TURNS
        messages.extend(prepare_history(
            conversation_history,
            current_user_message=user_message,
            keep_turns=MODERN_KEEP_TURNS,
            budget_tokens=MODERN_HISTORY_BUDGET_TOKENS,
            query=user_message,
        ))

    # 添加当前用户消息
    messages.append({"role": "user", "content": user_message})

    return messages


def _build_profile_context(profile: Dict[str, Any]) -> str:
    """构建用户画像上下文"""
    parts = []

    # 基础信息
    basic = profile.get("basic_info", {})
    if basic:
        parts.append(f"用户年龄段: {basic.get('age_group', '未知')}")
        parts.append(f"所在地区: {basic.get('region', '未知')}")

    # 环保画像
    eco = profile.get("eco_profile", {})
    if eco:
        level_map = {
            "beginner": "入门（刚开始了解环保）",
            "intermediate": "了解（有基础环保知识）",
            "advanced": "精通（深度环保实践者）",
        }
        level = level_map.get(eco.get("knowledge_level", ""), eco.get("knowledge_level", "未知"))
        parts.append(f"环保认知水平: {level}")

        stage = eco.get("behavior_stage", "意向")
        parts.append(f"历史全局阶段记录: {stage}（不能推定当前具体行为阶段；以目标级已确认自述为准）")

        interests = eco.get("primary_interests", [])
        if interests:
            parts.append(f"关注领域: {', '.join(interests[:3])}")

    # 沟通风格
    comm = profile.get("communication_style", "balanced")
    style_map = {"professional": "专业详细", "simple": "简单易懂", "balanced": "适中"}
    style = style_map.get(comm, comm) if isinstance(comm, str) else "适中"
    parts.append(f"沟通偏好: {style}风格")

    return "\n".join(parts) if parts else ""


# ========== P6.S.17: tool calling 支持 ==========


def _parse_openai_tool_calls(message) -> List[Dict[str, Any]]:
    """从 OpenAI ChatCompletionMessage 提取 tool_calls(标准化格式)"""
    raw = getattr(message, "tool_calls", None) or []
    out: List[Dict[str, Any]] = []
    for tc in raw:
        fn = getattr(tc, "function", None)
        if not fn:
            continue
        out.append(
            {
                "id": getattr(tc, "id", "") or "",
                "name": getattr(fn, "name", "") or "",
                "arguments": getattr(fn, "arguments", "") or "",
            }
        )
    return out


def registry_tools_to_openai_format(tool_names: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    """
    P6.S.17: 把 ToolRegistry 的 tool 转成 OpenAI function calling 格式
    让 LLM 知道有哪些工具可用 + JSON schema

    用法:
        tools = registry_tools_to_openai_format()  # 全部
        tools = registry_tools_to_openai_format(["travel_planning"])  # 选
        resp = llm.chat(messages, tools=tools, tool_choice="auto")
    """
    try:
        from agent.tools import get_registry

        reg = get_registry()
    except Exception:
        return []
    names = reg.list_all() if tool_names is None else tool_names
    out: List[Dict[str, Any]] = []
    for name in names:
        inst = reg.get(name)
        if not inst:
            continue
        meta = reg.get_metadata(name)
        desc = (meta.description if meta else None) or getattr(inst, "description", "")
        try:
            params = inst.parameters
        except Exception:
            params = []
        properties: Dict[str, Any] = {}
        required: List[str] = []
        for p in params or []:
            pname = p.get("name")
            if not pname:
                continue
            ptype = p.get("type", "string")
            js_type = {
                "string": "string",
                "int": "integer",
                "integer": "integer",
                "float": "number",
                "number": "number",
                "bool": "boolean",
                "boolean": "boolean",
                "list": "array",
                "array": "array",
                "dict": "object",
                "object": "object",
            }.get(ptype, "string")
            properties[pname] = {
                "type": js_type,
                "description": p.get("description", ""),
            }
            if js_type == "array":
                properties[pname]["items"] = p.get("items") or {}
            if p.get("required"):
                required.append(pname)
        schema = {"type": "object", "properties": properties}
        if required:
            schema["required"] = required
        out.append(
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": (desc or f"Tool: {name}")[:1024],
                    "parameters": schema,
                },
            }
        )
    return out


if __name__ == "__main__":
    print("=" * 60)
    print("LLM客户端测试")
    print("=" * 60)

    # 1. 普通客户端测试
    print("\n[1] 普通LLM客户端")
    client = get_llm_client()
    print(f"LLM客户端状态: {'可用' if client.is_available() else '不可用（使用Mock）'}")

    messages = [{"role": "user", "content": "什么是碳中和？"}]

    response = client.chat(messages)
    print(f"\n测试回复:\n{response.content}")

    # 2. 贝叶斯客户端测试
    print("\n" + "=" * 60)
    print("[2] 贝叶斯LLM客户端 (Thompson Sampling)")

    # 方式一：工厂函数
    bayes_client = create_llm_client("bayesian", strategy="thompson")

    # 方式二：直接创建
    # bayes_client = get_bayesian_client(strategy=BayesianModelRouter.STRATEGY_THOMPSON)

    print(f"贝叶斯客户端状态: {'可用' if bayes_client.is_available() else '不可用'}")
    print(f"已注册模型: {list(bayes_client.router._models.keys())}")

    # 模拟多轮调用
    print("\n--- 模拟10轮调用 ---")
    test_questions = [
        "什么是碳中和？",
        "低碳生活有什么建议？",
        "为什么要垃圾分类？",
        "推荐一些环保行动",
        "什么是碳中和？",
        "低碳出行有哪些方式？",
        "为什么要节约用水？",
        "什么是碳达峰？",
        "推荐绿色能源",
        "什么是碳交易？",
    ]

    for i, q in enumerate(test_questions):
        msg = [{"role": "user", "content": q}]
        resp = bayes_client.chat(msg)
        chosen = bayes_client.router.get_recommendation()["recommended"]
        # P5-A.2: resp 是 LLMResponse
        resp_text = resp.content if hasattr(resp, "content") else str(resp)
        print(f"  [{i + 1}] Q: {q[:20]}... → 模型: {chosen} → {resp_text[:40]}...")

    print("\n--- 统计摘要 ---")
    print(bayes_client.summary())

    rec = bayes_client.router.get_recommendation()
    print(f"\n推荐模型: {rec['recommended']}")
    print(f"推荐理由: {rec['reason']}")

    # 3. 切换策略测试
    print("\n" + "=" * 60)
    print("[3] 策略切换测试")
    for strat in ["thompson", "ucb", "greedy", "random"]:
        bayes_client.set_strategy(strat)
        selected = bayes_client.router.select_model()
        print(f"  策略 {strat} → 选择模型: {selected}")

    # 4. 所有模型详细统计
    print("\n" + "=" * 60)
    print("[4] 所有模型详细统计")
    stats = bayes_client.get_stats()
    for model_id, s in stats.items():
        print(f"\n  模型: {s['model']} ({s['provider']})")
        print(
            f"    调用次数: {s['total_calls']} | 成功: {s['success_calls']} | 失败: {s['failed_calls']}"
        )
        print(f"    成功率: {s['success_rate']:.1%} | 平均延迟: {s['avg_latency_ms']:.1f}ms")
        print(
            f"    Beta分布: alpha={s['success_dist']['alpha']:.2f}, beta={s['success_dist']['beta']:.2f}, mean={s['success_dist']['mean']:.4f}"
        )

    print("\n" + "=" * 60)
    print("测试完成！")
    print("=" * 60)
