"""
应用工厂
将 RequestHandler 改造为通过 RouterRegistry 分发
P5-D: _dispatch 接入 with_auth 中间件
P5-E: _dispatch 接入 APIError,异常不再泄栈
"""

import json
import logging
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from .errors import APIError
from .router import get_registry, is_auth_enabled, is_secure_mode  # Bug11: 缺 is_secure_mode import
from .routers import register_all_routes
from .middleware.rate_limit import resolve_client_ip

_log = logging.getLogger("server.app")

# 确保 src 在路径中
script_path = Path(__file__).resolve()
SRC_DIR = script_path.parent.parent
PROJECT_ROOT = SRC_DIR.parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


MAX_BODY_SIZE = 2_000_000
DEFAULT_CORS_ORIGINS = "http://localhost:3000,http://127.0.0.1:3000,http://localhost:8000"


class BoundedThreadingHTTPServer(ThreadingHTTPServer):
    """Cap accepted request threads independently of expensive chat workers."""

    daemon_threads = True
    block_on_close = False
    request_queue_size = 256

    def __init__(self, server_address, handler, *, max_request_threads=None, **kwargs):
        if max_request_threads is None:
            try:
                max_request_threads = int(os.environ.get("HTTP_MAX_REQUEST_THREADS", "64"))
            except ValueError:
                max_request_threads = 64
        self.max_request_threads = max(1, min(int(max_request_threads), 512))
        self._request_slots = threading.BoundedSemaphore(self.max_request_threads)
        self._reject_until = 0.0
        super().__init__(server_address, handler, **kwargs)

    def _acquire_request_slot(self):
        # Only the accept loop enters here. Absorb short bursts in the existing
        # listen backlog without creating waiting threads or growing the pool.
        if self._request_slots.acquire(blocking=False):
            return True
        if time.monotonic() < self._reject_until:
            return False
        if self._request_slots.acquire(timeout=0.35):
            return True
        # With stalled clients, do not pay the timeout once per queued socket.
        self._reject_until = time.monotonic() + 0.5
        return False

    def process_request(self, request, client_address):
        if not self._acquire_request_slot():
            # Reject without creating another thread or parsing an unbounded
            # request body. A stalled client must not block the accept loop.
            payload = '{"ok":false,"error":{"code":"DEPENDENCY_DOWN","message":"服务繁忙，请稍后重试。","status":503,"retry_after":2}}'.encode("utf-8")
            try:
                request.settimeout(0.1)
                # Closing a Windows socket with unread request bytes can reset
                # TCP before the client sees the 503. Drain at most a header's
                # worth, with a short deadline; never wait for a large body.
                received = b""
                deadline = time.monotonic() + 0.1
                while len(received) < 8192 and b"\r\n\r\n" not in received:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    request.settimeout(remaining)
                    chunk = request.recv(8192 - len(received))
                    if not chunk:
                        break
                    received += chunk
                request.settimeout(0.1)
                headers = ("HTTP/1.1 503 Service Unavailable\r\nContent-Type: application/json\r\n"
                           "Connection: close\r\nRetry-After: 2\r\n"
                           f"Content-Length: {len(payload)}\r\n\r\n").encode("ascii")
                request.sendall(headers + payload)
            except OSError:
                pass
            finally:
                self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._request_slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._request_slots.release()

    def shutdown(self):
        from server.chat_jobs import get_chat_job_store
        get_chat_job_store().shutdown(wait=False)
        super().shutdown()


def _is_rate_limit_enabled() -> bool:
    """P5-I.B: 限流开关(默认开;RATE_LIMIT_ENABLED=false 关闭)"""
    return os.environ.get("RATE_LIMIT_ENABLED", "true").lower() in ("1", "true", "yes", "on")


def _is_public_gateway() -> bool:
    """Only the separately launched public instance closes internal endpoints."""
    return os.environ.get("PUBLIC_GATEWAY", "false").lower() in ("1", "true", "yes", "on")


def _public_gateway_blocks(method: str, path: str) -> bool:
    if not _is_public_gateway():
        return False
    if os.environ.get("PUBLIC_CHAT_TRANSPORT", "sse").strip().lower() == "polling" and path in (
        "/api/chat", "/api/chat/enhanced", "/api/chat/stream", "/api/chat/stream-trace",
    ):
        # The public instance must use the bounded per-user job queue. Exposing
        # old execution endpoints would bypass its concurrency controls.
        return True
    internal = (
        "/api/metrics", "/api/tools-skills", "/api/mcp", "/api/tools",
        "/api/plugins", "/api/plugin", "/api/debug",
        "/api/jev/status", "/api/agent/react", "/api/knowledge/reload",
        "/api/feedback/negative", "/api/feedback/stats", "/api/feedback/message",
    )
    if any(path == prefix or path.startswith(prefix + "/") for prefix in internal):
        return True
    if path.startswith("/api/skills") and method.upper() != "GET":
        # 公网实例允许已鉴权用户对经审核放行的本地官方技能包执行安装/启停/回退/卸载
        # (由 skills_install 强制校验 gate==approved 且禁止 gh:/url:/未审路径);
        # 仍拦截远程目录刷新等管理写操作。
        allowed_skill_writes = {
            "/api/skills/install",
            "/api/skills/uninstall",
            "/api/skills/toggle",
            "/api/skills/update",
            "/api/skills/rollback",
            "/api/skills/user/create",
            "/api/skills/user/file",
            "/api/skills/user/upload-zip",
            "/api/skills/user/delete",
            "/api/skills/user/visibility",
        }
        return path not in allowed_skill_writes
    # Policy refresh writes shared knowledge and is a developer operation.
    return method.upper() != "GET" and (path == "/api/policy" or path.startswith("/api/policy/"))


def _audit_action_for(path: str) -> str:
    """路径 → 审计 action 标识"""
    # /api/auth/login → "auth.login"
    if path.startswith("/api/auth/login"):
        return "auth.login"
    if path.startswith("/api/auth/register"):
        return "auth.register"
    if path.startswith("/api/auth/logout"):
        return "auth.logout"
    if path == "/api/chat/jobs":
        return "chat.enhanced.started"
    if path == "/api/chat/capabilities":
        return "chat.capabilities"
    if path.startswith("/api/chat/jobs/"):
        return "chat.job.poll"
    if path.startswith("/api/chat/enhanced"):
        return "chat.enhanced"
    if path.startswith("/api/chat"):
        return "chat.basic"
    if path.startswith("/api/feedback"):
        return "feedback.submit"
    if path.startswith("/api/profile"):
        return "profile.update"
    if path.startswith("/api/onboarding"):
        return "onboarding"
    if path.startswith("/api/policy/sync"):
        return "policy.sync"
    if path.startswith("/api/knowledge/reload"):
        return "knowledge.reload"
    if path.startswith("/api/memory"):
        return "memory.read"
    if path.startswith("/api/admin/users/") and path.endswith("/deactivate"):
        return "admin.user.deactivate"
    if path.startswith("/api/admin/conversations/") and path.endswith("/delete"):
        return "admin.conversation.delete"
    return f"endpoint.{path.strip('/').replace('/', '.')}"


_AUDITED_PATHS = (
    "/api/auth/login",
    "/api/auth/register",
    "/api/auth/logout",
    "/api/chat/enhanced",
    "/api/feedback",
    "/api/profile",
    "/api/onboarding",
    "/api/policy/sync",
    "/api/knowledge/reload",
    "/api/admin/users/",          # P17: 管理员停用/恢复账号(POST)
    "/api/admin/conversations/",  # P17: 管理员删除对话(POST)
)


def _is_audit_endpoint(path: str, method: str) -> bool:
    """只对敏感端点写审计(避免 audit_log 爆炸)"""
    if method == "GET":
        return False
    if path == "/api/chat/capabilities" or path.startswith("/api/chat/jobs/"):
        return False
    if path == "/api/chat/jobs":
        return method == "POST"
    return any(path.startswith(p) for p in _AUDITED_PATHS)


class RoutedRequestHandler(BaseHTTPRequestHandler):
    """通过 RouterRegistry 分发的请求处理器"""

    project_root = PROJECT_ROOT

    def setup(self):
        try:
            timeout = float(os.environ.get("HTTP_REQUEST_TIMEOUT_SECONDS", "15"))
        except ValueError:
            timeout = 15.0
        self.request.settimeout(max(1.0, min(timeout, 120.0)))
        super().setup()

    def _cors_origin(self) -> str:
        allowed = os.environ.get("CORS_ORIGINS", DEFAULT_CORS_ORIGINS)
        origins = [o.strip() for o in allowed.split(",") if o.strip()]
        if not origins:
            return "http://127.0.0.1:8000"
        return ",".join(origins)

    def send_json(self, data, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        if status in (429, 503) and isinstance(data, dict):
            error = data.get("error") if isinstance(data.get("error"), dict) else {}
            retry_after = error.get("retry_after", data.get("retry_after", 2))
            self.send_header("Retry-After", str(retry_after))
        # 任务 7 阶段 4: 禁 API 缓存(否则浏览器会缓存 /api/pet/* 旧响应)
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
        self.send_header("Pragma", "no-cache")
        self.send_header("Expires", "0")
        self.send_header("Access-Control-Allow-Origin", self._cors_origin())
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        # 任务16: 响应头带 X-Trace-Id,客户端可贴给运维关联日志
        try:
            from observability.trace import get_trace_id

            tid = get_trace_id()
            if tid and tid != "-":
                self.send_header("X-Trace-Id", tid)
        except Exception:
            pass
        self.end_headers()
        self.wfile.write(json.dumps(data, ensure_ascii=False, default=str).encode("utf-8"))

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", self._cors_origin())
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def _read_body(self) -> str:
        content_length = int(self.headers.get("Content-Length", 0))
        if content_length > MAX_BODY_SIZE:
            raise APIError("BODY_TOO_LARGE", f"Body too large (max {MAX_BODY_SIZE})")
        if content_length < 0:
            raise APIError("BAD_REQUEST", "Invalid Content-Length")
        return self.rfile.read(content_length).decode("utf-8", errors="replace") if content_length else ""

    def _dispatch(self, method: str):
        parsed = urlparse(self.path)
        path = parsed.path
        body = ""
        data: dict = {}
        # 任务16: 每个 HTTP 请求入口设 trace_id,响应头返回 X-Trace-Id 供客户端关联
        from observability.trace import new_trace_id, set_trace_id, reset_trace_id

        trace_token = set_trace_id(new_trace_id())
        if _public_gateway_blocks(method, path):
            ae = APIError("NOT_FOUND")
            self.send_json(ae.to_dict(), status=ae.status)
            reset_trace_id(trace_token)
            return
        try:
            body = self._read_body() if method == "POST" else ""
            if body:
                try:
                    data = json.loads(body)
                except Exception as e:
                    raise APIError("BAD_REQUEST", f"Invalid JSON: {e}")
        except APIError as ae:
            self.send_json(ae.to_dict(), status=ae.status)
            return

        # P5-I.B: IP 限流(早于鉴权,防暴力破解)
        if _is_rate_limit_enabled():
            from server.middleware.rate_limit import get_rate_limiter

            allowed, retry_after = get_rate_limiter().check(self)
            if not allowed:
                # 限流也写一条审计
                try:
                    from server.middleware.audit import record_audit

                    record_audit(
                        action="ratelimit.exceeded",
                        target=f"{method} {path}",
                        ip=resolve_client_ip(self),
                        user_agent=self.headers.get("User-Agent")
                        if hasattr(self, "headers")
                        else None,
                        status_code=429,
                        detail=f"retry_after={retry_after}",
                    )
                except Exception:
                    pass
                self.send_json(
                    {
                        "code": "RATE_LIMITED",
                        "message": "请求过于频繁",
                        "retry_after": retry_after,
                    },
                    status=429,
                )
                return

        registry = get_registry()
        route = registry.find(method, path)
        if route is None:
            ae = APIError("NOT_FOUND", f"Not Found: {method} {path}")
            self.send_json(ae.to_dict(), status=ae.status)
            return

        # 任务2 P2-2: SECURE_SENSITIVE_ROUTES 强模式 — 老 e2e 走 public,新客户端走 secure
        # 已通过 _dispatch 后面的 auth_required 检查,这里只标记敏感路由前缀
        sensitive_prefixes = (
            "/api/chat",
            "/api/feedback",
            "/api/memory",
            "/api/recommendations",
            "/api/personalization",
        )
        if route.auth_required and not is_secure_mode():
            # 显式 secure 模式默认 True 时,fallback 静态 False 路由仍生效
            pass  # 让现有 dispatch 逻辑走(保留兼容)

        # P5-D: 鉴权中间件
        auth_failed = False
        identity = None
        if route.auth_required and (is_auth_enabled() or _is_public_gateway()):
            try:
                from auth.account_manager import AccountManager

                if not hasattr(self.__class__, "_auth_account_mgr"):
                    self.__class__._auth_account_mgr = AccountManager()
                mgr = self.__class__._auth_account_mgr
                identity = mgr.verify_token(self.headers, data)
            except Exception:
                identity = None
            if identity is None:
                auth_failed = True
                # 鉴权失败也写审计
                try:
                    from server.middleware.audit import record_audit

                    record_audit(
                        action="auth.unauthorized",
                        target=f"{method} {path}",
                        ip=resolve_client_ip(self),
                        user_agent=self.headers.get("User-Agent")
                        if hasattr(self, "headers")
                        else None,
                        status_code=401,
                    )
                except Exception:
                    pass
                # P6.H: 根据 Accept-Language 头选 locale
                accept_lang = (
                    self.headers.get("Accept-Language") if hasattr(self, "headers") else None
                )
                try:
                    from i18n import get_locale_from_header, set_locale

                    set_locale(get_locale_from_header(accept_lang))
                except Exception:
                    pass
                ae = APIError("UNAUTHORIZED")  # 不传 message,自动按 locale 翻译
                self.send_json(ae.to_dict(), status=ae.status)
                return
            self.current_user = identity

        # P17: 管理员路由 — 需 is_admin 角色(管理后台)。identity 为 None 说明
        # 要么 auth 未启用(测试态),要么已在上面的 auth 块被拦截;这里一律拒绝。
        if route.admin_required:
            if not identity or not identity.get("is_admin"):
                try:
                    from server.middleware.audit import record_audit

                    record_audit(
                        action="admin.forbidden",
                        target=f"{method} {path}",
                        ip=resolve_client_ip(self),
                        user_agent=self.headers.get("User-Agent")
                        if hasattr(self, "headers")
                        else None,
                        status_code=403,
                    )
                except Exception:
                    pass
                ae = APIError("FORBIDDEN", "需要管理员权限")
                self.send_json(ae.to_dict(), status=ae.status)
                return

        # These public endpoints can also accept a token. Anonymous report links
        # remain shareable, while authenticated callers receive an owner check.
        if not route.auth_required and (
            path == "/api/geolocate" or path.startswith("/api/reports/by-user/")
        ):
            self.current_user = {}
            if self.headers.get("Authorization") or self.headers.get("X-Session-Id"):
                try:
                    from auth.account_manager import AccountManager
                    if not hasattr(self.__class__, "_auth_account_mgr"):
                        self.__class__._auth_account_mgr = AccountManager()
                    identity = self.__class__._auth_account_mgr.verify_token(self.headers, data)
                    self.current_user = identity or {}
                except Exception:
                    identity = None

        # P5-E: 业务异常走 APIError,未知异常兜底 INTERNAL
        # P6.S.20: 端点延迟埋点(从 dispatch 开始到完成)
        import time

        _t0 = time.time()
        try:
            # P6.S.23 + Bug8 fix: dispatch 兼容 1 参 / 2 参 handler
            # 老代码 `route.handler(self, data)` 会让只接受 1 参的 handler
            # (如 system.py 的 health/index/ready) 抛 TypeError → 整站 500
            # 用 inspect.signature 检测 handler 形参个数,只传必要的参数
            import inspect
            try:
                sig = inspect.signature(route.handler)
                param_count = len([
                    p for p in sig.parameters.values()
                    if p.kind in (p.POSITIONAL_OR_KEYWORD, p.POSITIONAL_ONLY)
                ])
            except (TypeError, ValueError):
                param_count = 1  # 兜底:只传 handler

            if param_count >= 2:
                # POST/PUT/PATCH 等有 body 的请求 — 传 data
                route.handler(self, data if isinstance(data, dict) else {})
            else:
                # GET 等无 body 的请求 — 只传 handler
                route.handler(self)
            # P6.S.20: 记端点延迟
            try:
                from observability.metrics import get_metrics_collector

                get_metrics_collector().record_endpoint_latency(
                    path,
                    round((time.time() - _t0) * 1000, 2),
                )
            except Exception:
                pass
            # P5-I.B: 成功后审计(仅敏感端点)
            if _is_audit_endpoint(path, method):
                try:
                    from server.middleware.audit import record_audit

                    record_audit(
                        action=_audit_action_for(path),
                        user_id=(identity or {}).get("user_id"),
                        target=path,
                        ip=resolve_client_ip(self),
                        user_agent=self.headers.get("User-Agent")
                        if hasattr(self, "headers")
                        else None,
                        status_code=200,
                    )
                except Exception:
                    pass
        except APIError as ae:
            self.send_json(ae.to_dict(), status=ae.status)
            if method == "GET" and path.startswith("/api/chat/jobs/"):
                return
            # 审计
            try:
                from server.middleware.audit import record_audit

                record_audit(
                    action=_audit_action_for(path),
                    user_id=(identity or {}).get("user_id"),
                    target=path,
                    ip=resolve_client_ip(self),
                    user_agent=self.headers.get("User-Agent") if hasattr(self, "headers") else None,
                    status_code=ae.status,
                    detail=str(ae.message)[:200] if hasattr(ae, "message") else None,
                )
            except Exception:
                pass
        except Exception as e:
            _log.exception(
                "Unhandled exception in handler %s %s",
                method,
                path,
                extra={
                    "path": path,
                    "method": method,
                    "trace_id": getattr(self, "current_user", {}).get("trace_id", "-")
                    if False
                    else "-",
                },
            )
            ae = APIError("INTERNAL", "服务暂时不可用")
            self.send_json(ae.to_dict(), status=ae.status)
            if method == "GET" and path.startswith("/api/chat/jobs/"):
                return
            # 异常审计
            try:
                from server.middleware.audit import record_audit

                record_audit(
                    action=_audit_action_for(path),
                    user_id=(identity or {}).get("user_id"),
                    target=path,
                    ip=resolve_client_ip(self),
                    user_agent=self.headers.get("User-Agent") if hasattr(self, "headers") else None,
                    status_code=500,
                    detail=f"unhandled: {type(e).__name__}",
                )
            except Exception:
                pass
        finally:
            # 任务16: 清理 trace_id 上下文(避免污染下一个请求)
            try:
                reset_trace_id(trace_token)
            except Exception:
                pass

    def do_GET(self):
        _inflight_begin()
        try:
            self._dispatch("GET")
        finally:
            _inflight_end()

    def do_POST(self):
        _inflight_begin()
        try:
            self._dispatch("POST")
        finally:
            _inflight_end()

    def log_message(self, format, *args):
        print(f"[HTTP] {args[0]}")


# ========== P5-J: 优雅退出 — inflight 计数器 ==========

import threading as _threading_mod

_INFLIGHT_COUNT = 0
_INFLIGHT_LOCK = _threading_mod.Lock()


def _inflight_begin() -> None:
    """请求开始(inflight + 1)"""
    global _INFLIGHT_COUNT
    with _INFLIGHT_LOCK:
        _INFLIGHT_COUNT += 1


def _inflight_end() -> None:
    """请求结束(inflight - 1)"""
    global _INFLIGHT_COUNT
    with _INFLIGHT_LOCK:
        _INFLIGHT_COUNT -= 1


def get_inflight_count() -> int:
    """当前在处理的请求数"""
    with _INFLIGHT_LOCK:
        return _INFLIGHT_COUNT


def wait_for_inflight_drain(timeout_s: float = 10.0, poll_interval_s: float = 0.1) -> bool:
    """
    P5-J: 等待 inflight 请求处理完毕(给 SIGTERM 优雅退出用)

    返回: True = 全部完成 / False = 超时仍有未完成
    """
    import time

    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if get_inflight_count() == 0:
            return True
        time.sleep(poll_interval_s)
    return get_inflight_count() == 0


def create_handler():
    """工厂:返回带全局代理的 RequestHandler 子类"""

    class HandlerWithGlobals(RoutedRequestHandler):
        @property
        def agent(self):
            from main import get_agent

            return get_agent()

        @property
        def policy_updater(self):
            from main import get_policy_updater

            return get_policy_updater()

        @property
        def feedback_manager(self):
            from main import get_feedback_manager

            return get_feedback_manager()

        @property
        def account_manager(self):
            from main import get_account_manager

            return get_account_manager()

    return HandlerWithGlobals


def init_app():
    """初始化应用:注册所有路由 + 启动订阅 + 启动调度器

    启动骨架(P4-A):
    1. 注册反馈事件订阅(feedback → 画像回流)
    2. 注册 RAG 知识更新订阅(KNOWLEDGE_UPDATED → RAG 重建)
    3. 启动 APScheduler 后台调度
    4. 初始化所有 SQLite Schema(幂等)
    5. P6.S.15: 注册所有 tools + skills(之前从未注册,Registry 是空的)
    """
    from paths import ensure_data_dirs
    from db_schema import init_all_schemas

    ensure_data_dirs()
    init_all_schemas()
    from agent.routing.demand import initialize_dialogue_wal
    initialize_dialogue_wal()

    registry = get_registry()
    register_all_routes(registry)

    # P6.S.15: 注册所有 tools + skills
    _register_all_tools_and_skills()

    # P6.S.16: 启动 MCP 客户端连接(异步后台线程)
    _start_mcp_registry()

    _register_event_subscribers()
    try:
        from user_profile.live_sync import start
        start()
    except Exception as exc:
        import logging
        logging.getLogger(__name__).warning("Wiki projection using foreground fallback (%s)", type(exc).__name__)
    _start_scheduler_safe()

    # P17: 可选 OpenTelemetry 导出(默认 no-op;配置 OTEL_EXPORTER_OTLP_ENDPOINT 才启用)
    try:
        from observability.otel import init_otel

        init_otel()
    except Exception:
        pass

    return create_handler()


def _register_all_tools_and_skills() -> None:
    """P6.S.15: 把所有 Tool 和 Skill 注册到全局 Registry

    之前 builtin.py 里的 LowCarbonTravelSkill / WeatherTool / CarbonCalcTool /
    PublicTransitTool / PolicyQueryTool / ProfileUpdateTool 都定义了但
    从未注册到 ToolRegistry,导致 Registry 始终空。SkillExecutor 也找不到
    任何 skill。

    启动时一次注册,以后所有代码可通过 get_registry() / get_skill_executor() 访问。
    """
    try:
        from agent.tools import get_registry as get_tool_registry
        tool_reg = get_tool_registry()

        # (节能 3 工具已迁至 plugins/core_tools.py)

        from agent.skills import get_skill_executor
        skill_exec = get_skill_executor()

        import logging

        # (内置 Skill 已迁至 plugins/core_skills.py)

        # 插件式: 自动发现项目根 plugins/ 目录,插件经 api 注册工具/技能/路由
        try:
            from plugin_system.loader import load_plugins, PluginAPI

            api = PluginAPI(
                tool_registry=tool_reg,
                skill_executor=skill_exec,
                router_registry=get_registry(),
                agent_getter=None,
            )
            plugin_result = load_plugins(api)
            logging.getLogger(__name__).info(
                "[plugins] 加载结果: loaded=%s errors=%s",
                plugin_result.get("loaded") or [],
                plugin_result.get("errors") or [],
            )
        except Exception as e:
            logging.getLogger(__name__).warning("[plugins] 插件系统加载失败(非致命): %s", e)

        logging.getLogger(__name__).info(
            "[P6.S.15] tools/skills 注册完成: %d tools, %d skills",
            len(tool_reg.list_all()),
            len(skill_exec.list_all()),
        )
    except Exception as e:
        import logging

        logging.getLogger(__name__).warning("[P6.S.15] tools/skills 注册失败(非致命): %s", e)

    # 技能市场:加载已安装的技能包(装完即生效,不用重启)
    try:
        from skill_market import store as market_store
        from skill_market.loader import get_package_loader

        market_store.init_schema()
        market_result = get_package_loader().apply_all()
        logging.getLogger(__name__).info(
            "[skill-market] 已加载技能包: loaded=%s errors=%s",
            market_result.get("loaded") or [],
            market_result.get("errors") or [],
        )
    except Exception as e:
        import logging

        logging.getLogger(__name__).warning("[skill-market] 技能包加载失败(非致命): %s", e)

    # 上一进程遗留的流式运行标记为 interrupted(可续写,不丢半截正文)
    try:
        from server.stream_runs import mark_orphaned_runs_interrupted

        orphaned = mark_orphaned_runs_interrupted()
        if orphaned:
            logging.getLogger(__name__).info(
                "[stream-runs] %d 个中断运行已标记为可续写", orphaned
            )
    except Exception as e:
        import logging

        logging.getLogger(__name__).warning("[stream-runs] 孤儿运行标记失败(非致命): %s", e)


def _start_mcp_registry() -> None:
    """P6.S.16: 启动 MCP 客户端注册表(后台线程)

    读 config/mcp_servers.yaml,连接所有启用的 MCP server,
    把它们的 tool 注册到本地 ToolRegistry(零依赖,纯 stdlib)。

    失败不阻塞主流程(可降级为无 MCP 模式运行)。
    """
    try:
        from mcp import get_mcp_registry

        reg = get_mcp_registry()
        # 从 src/server/app.py 找 project_root(回退到 cwd 父目录)
        from pathlib import Path

        # app.py 在 src/server/app.py,project_root 是 src 的父目录
        here = Path(__file__).resolve()
        project_root = here.parent.parent.parent  # src/server -> src -> project_root
        # 尝试多个可能位置
        for candidate in [
            project_root / "config" / "mcp_servers.yaml",
            project_root / "mcp_servers.yaml",
            Path("config") / "mcp_servers.yaml",
            Path("mcp_servers.yaml"),
        ]:
            if candidate.exists():
                reg.connect_all_blocking(str(candidate))
                import logging

                logging.getLogger(__name__).info(
                    "[P6.S.16] MCP registry 启动: config=%s",
                    candidate,
                )
                return
        # 没找到 config 文件,降级
        import logging

        logging.getLogger(__name__).info(
            "[P6.S.16] 未找到 config/mcp_servers.yaml, MCP 集成降级(无外部 server)",
        )
    except Exception as e:
        import logging

        logging.getLogger(__name__).warning(
            "[P6.S.16] MCP registry 启动失败(非致命): %s",
            e,
        )


def _register_event_subscribers() -> None:
    """注册事件订阅者(失败不应阻塞启动)"""
    try:
        from feedback.profile_subscriber import register_feedback_subscribers

        register_feedback_subscribers()
    except Exception as e:
        import logging

        logging.getLogger(__name__).warning("[App] 反馈订阅注册失败: %s", e)
    try:
        from rag.rag_subscriber import register_rag_subscribers

        register_rag_subscribers()
    except Exception as e:
        import logging

        logging.getLogger(__name__).warning("[App] RAG 订阅注册失败: %s", e)


def _start_scheduler_safe() -> None:
    """启动调度器(失败不应阻塞启动)"""
    try:
        from scheduler import start_scheduler

        start_scheduler()
    except Exception as e:
        import logging

        logging.getLogger(__name__).warning("[App] 调度器启动失败: %s", e)


def shutdown_app(timeout_s: float = 10.0) -> None:
    """
    P5-J: 关闭应用
    1) 等待 inflight 请求处理完毕(≤ timeout_s)
    2) 停止调度器(wait=False,不阻塞)
    3) 记录结构化日志

    参数:
        timeout_s: 等待 inflight 清零的最大秒数
    """
    import logging

    logger = logging.getLogger(__name__)

    # 1) 等待 inflight 排空
    remaining = get_inflight_count()
    if remaining > 0:
        logger.info(
            "[App] 收到关闭信号,等待 %d 个 inflight 请求完成 (timeout=%.1fs)",
            remaining,
            timeout_s,
        )
        drained = wait_for_inflight_drain(timeout_s=timeout_s)
        remaining_after = get_inflight_count()
        if drained:
            logger.info("[App] inflight 已全部完成")
        else:
            logger.warning(
                "[App] 等待超时,仍有 %d 个请求未完成,强制退出",
                remaining_after,
            )

    from user_profile.live_sync import stop
    stop()

    # 2) 停止调度器
    try:
        from scheduler import stop_scheduler

        stop_scheduler(wait=False)
        logger.info("[App] 调度器已停止")
    except Exception as e:
        logger.warning("[App] 调度器停止异常: %s", e)

    # 任务7: 释放 ChromaDB PersistentClient 句柄(允许 SQLite WAL checkpoint)
    try:
        from rag.rag_engine import get_rag_engine

        engine = get_rag_engine()
        if engine and engine._vector_store is not None:
            try:
                if (
                    hasattr(engine._vector_store, "_client")
                    and engine._vector_store._client is not None
                ):
                    engine._vector_store._client = None
                logger.info("[App] ChromaDB 客户端句柄已释放")
            except Exception as e:
                logger.warning("[App] ChromaDB 句柄释放异常: %s", e)
    except Exception as e:
        logger.debug("[App] RAG 引擎未初始化,跳过 ChromaDB 释放: %s", e)

    # 任务7: 刷新 SQLite WAL 到主库文件(避免 shutdown 时丢数据)
    try:
        from db.connection import get_all_connections

        for conn in get_all_connections():
            try:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            except Exception:
                pass
        logger.info("[App] SQLite WAL checkpoint 完成")
    except Exception as e:
        logger.debug("[App] SQLite WAL checkpoint 跳过: %s", e)
