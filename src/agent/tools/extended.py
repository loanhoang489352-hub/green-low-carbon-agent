"""
扩展工具集
A. 知识库检索工具
B. 碳足迹查询统计工具
C. 出行规划工具（高德真实路径 API；失败时不生成替代路线）
D. 报告导出工具
"""

import os
import sys
import json
import time
import ssl
import math
import re
import html as _html
import threading
import urllib.parse  # P6.S.26 fix: 提前 import,内层 _gaode_route 也复用
import urllib.request
import urllib.error
from datetime import datetime
from typing import Callable, Dict, Any, List, Optional
from pathlib import Path

_ORIG_URLOPEN = urllib.request.urlopen
_TRAVEL_CACHE_INIT_LOCK = threading.Lock()


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Block automatic urllib redirects so safe_egress_request validates every hop first."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

# Windows UTF-8
if sys.platform == "win32":
    import io

    if not isinstance(sys.stdout, io.TextIOWrapper) or sys.stdout.encoding != "utf-8":
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
        sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

from agent.tools.base import BaseTool, ToolResult
from agent.travel.carbon import assess_route_carbon, transit_carbon_segments, provider_distance_km, has_transport_activity
from agent.provider_runtime import RUN_STOP_ERRORS, provider_attempt, provider_pause
from observability import get_logger  # P6.S.26 fix: 结构化日志 + 自动 trace_id

_logger = get_logger(__name__)

try:
    from config_loader import get_default_city

    _DEFAULT_CITY = get_default_city()
except Exception:
    _DEFAULT_CITY = "北京"


# ============ A. 知识库检索工具 ============


class KnowledgeRetrievalTool(BaseTool):
    """知识库检索工具 — 直接调用 RAG Engine"""

    @property
    def name(self) -> str:
        return "knowledge_retrieval"

    @property
    def description(self) -> str:
        return "在知识库中检索与用户问题相关的内容，返回参考知识用于回答。适用于政策查询、环保知识、生活技巧等问题。"

    @property
    def parameters(self) -> List[Dict[str, Any]]:
        return [
            {
                "name": "query",
                "type": "string",
                "description": "用户的问题或查询关键词",
                "required": True,
            },
            {
                "name": "top_k",
                "type": "integer",
                "description": "返回结果数量，默认3",
                "required": False,
                "default": 3,
            },
        ]

    def execute(self, **kwargs) -> ToolResult:
        start = time.time()
        query = kwargs.get("query", "")
        top_k = kwargs.get("top_k", 3)

        if not query:
            return ToolResult(
                success=False, error="查询内容不能为空", execution_time=time.time() - start
            )

        try:
            from rag.rag_engine import get_rag_engine
            from paths import KNOWLEDGE_BASE_DIR

            rag_engine = get_rag_engine()
            if not rag_engine.initialize(str(KNOWLEDGE_BASE_DIR)):
                raise RuntimeError("知识库引擎未能初始化")

            results = rag_engine.retrieve(query, top_k=top_k)

            if not results:
                return ToolResult(
                    success=True,
                    data={"query": query, "results": [], "message": "未找到相关内容"},
                    execution_time=time.time() - start,
                )

            formatted = []
            for r in results:
                snippet = (
                    r.get_evidence_window(query, max_length=560)
                    if hasattr(r, "get_evidence_window")
                    else (r.content[:560] if len(r.content) > 560 else r.content)
                )
                formatted.append(
                    {
                        "title": r.metadata.get("title", "") if r.metadata else "",
                        "source": r.metadata.get("source", "") if r.metadata else "",
                        "source_url": r.metadata.get("source_url", "") if r.metadata else "",
                        "evidence_status": r.metadata.get("evidence_status", "unverified") if r.metadata else "unverified",
                        "storage_class": r.metadata.get("storage_class", "vector_text") if r.metadata else "vector_text",
                        "content": snippet,
                        "score": r.score if hasattr(r, "score") else 0,
                    }
                )

            ontology_paths = []
            try:
                from knowledge.enterprise_ontology import query_ontology_reasoning

                ont = query_ontology_reasoning(query, limit=4)
                ontology_paths = ont.get("paths") or []
            except Exception:
                ontology_paths = []

            return ToolResult(
                success=True,
                data={
                    "query": query,
                    "results": formatted,
                    "count": len(formatted),
                    "ontology_reasoning_paths": ontology_paths,
                },
                execution_time=time.time() - start,
            )
        except Exception as e:
            return ToolResult(
                success=False, error=f"知识检索失败: {str(e)}", execution_time=time.time() - start
            )


# ============ A2. 联网实时资讯工具(Tavily) ============


class LiveSearchTool(BaseTool):
    """联网搜索最新资讯 — 兜住本地知识库的时效性缺口(2026-10 内测; 2027 零信任+免费降级升级)。

    - 所有出站请求与 3xx 重定向均经 `utils.egress_guard.validate_egress_url` / `safe_egress_request` 校验。
    - Tavily 遇到 HTTP 429 最多重试 1 次(`max_429_retries=1`),随后自动降级到零 Key DuckDuckGo HTML/Lite。
    - 缺失 `TAVILY_API_KEY` 时同样自动尝试零 Key DuckDuckGo 降级(除非禁用/离线)。
    - 对中国官方政策/电网/铁路权威域名加权排序,并标注 `authority_tier` (`tier_a_official` / `general_web`)。
    - 进程内 TTL 缓存采用严格过期边界(`now >= expires_at` 不得复用)。
    - 全部提供方失败或返回空结果时返回 `degraded=True` 与 `verification_status="待核验"`,绝不编造结论。
    """

    # 外部网络调用 + 会消耗配额,按高风险工具对待。
    risk = "high"

    _ENDPOINT = "https://api.tavily.com/search"
    _DDG_ENDPOINT = "https://html.duckduckgo.com/html/"
    _ALLOWED_HOSTS = ("api.tavily.com", "html.duckduckgo.com", "lite.duckduckgo.com")
    _OFFICIAL_DOMAINS = (
        "ndrc.gov.cn",
        "mee.gov.cn",
        "nea.gov.cn",
        "stats.gov.cn",
        "gov.cn",
        "12306.cn",
        "sgcc.com.cn",
        "csg.cn",
    )
    # 这一步在聊天主链路上(模型回答前),所以超时要短:Tavily 正常 <1s,
    # 失败就降级回免费搜索或本地 RAG,不值得让用户干等。
    _TIMEOUT_SECONDS = 5
    _DEFAULT_CACHE_TTL = 900.0

    def __init__(
        self,
        *,
        cache_ttl_seconds: float = _DEFAULT_CACHE_TTL,
        now_fn: Optional[Callable[[], float]] = None,
        max_429_retries: int = 1,
        resolver: Optional[Callable[..., Any]] = None,
    ):
        self._cache: Dict[tuple, tuple] = {}
        self._cache_lock = threading.Lock()
        self._cache_ttl_seconds = max(0.0, float(cache_ttl_seconds))
        self._now_fn = now_fn or time.time
        self._max_429_retries = max(0, int(max_429_retries))
        self._resolver = resolver

    def _now(self) -> float:
        return float(self._now_fn())

    def clear_cache(self) -> None:
        with self._cache_lock:
            self._cache.clear()

    @property
    def name(self) -> str:
        return "live_search"

    @property
    def description(self) -> str:
        return (
            "联网搜索**最新**的政策、新闻、动态,返回真实 URL 与发布日期。"
            "适用于「最近有什么新政策」「最新动态」「今年/本月」等对时效性有要求的问题;"
            "历史常识、方法论、本地知识库已有内容请用 knowledge_retrieval。"
        )

    @property
    def parameters(self) -> List[Dict[str, Any]]:
        return [
            {
                "name": "query",
                "type": "string",
                "description": "搜索关键词,建议包含主题 + 时间限定,如「绿色低碳 政策 2026」",
                "required": True,
            },
            {
                "name": "max_results",
                "type": "integer",
                "description": "返回条数,默认 5,上限 10",
                "required": False,
                "default": 5,
            },
            {
                "name": "topic",
                "type": "string",
                "description": "general(默认)或 news(时效性新闻)",
                "required": False,
                "default": "general",
            },
            {
                "name": "days",
                "type": "integer",
                "description": "只看最近 N 天(topic=news 时更有效),默认不限",
                "required": False,
            },
        ]

    @staticmethod
    def has_key() -> bool:
        return bool((os.environ.get("TAVILY_API_KEY") or "").strip())

    @classmethod
    def _extract_domain(cls, url: str) -> str:
        try:
            host = (urllib.parse.urlsplit(url).hostname or "").strip().rstrip(".").lower()
            return host
        except Exception:
            return ""

    @classmethod
    def _classify_authority_tier(cls, domain: str) -> str:
        d = (domain or "").strip().rstrip(".").lower()
        if not d:
            return "general_web"
        for official in cls._OFFICIAL_DOMAINS:
            if d == official or d.endswith("." + official):
                return "tier_a_official"
        return "general_web"

    @classmethod
    def _normalize_and_rank_results(cls, raw_items: List[Dict[str, Any]], max_results: int) -> List[Dict[str, Any]]:
        normalized: List[Dict[str, Any]] = []
        seen_urls = set()
        for idx, item in enumerate(raw_items or []):
            if not isinstance(item, dict):
                continue
            url = (item.get("url") or "").strip()
            if not url or not url.startswith(("http://", "https://")) or url in seen_urls:
                # 没有可点开的原文链接就不算"最新资讯"证据,丢弃。
                continue
            seen_urls.add(url)
            domain = cls._extract_domain(url)
            tier = cls._classify_authority_tier(domain)
            text = (item.get("content") or item.get("snippet") or "").strip()[:400]
            normalized.append({
                "title": (item.get("title") or "").strip(),
                "url": url,
                "published_date": (item.get("published_date") or "").strip(),
                "content": text,
                "snippet": text,
                "domain": domain,
                "authority_tier": tier,
                "score": item.get("score"),
                "_orig_idx": idx,
            })

        # Authoritative Chinese official/utility/rail domains boosted first; preserve relative order within tier.
        normalized.sort(
            key=lambda r: (
                0 if r["authority_tier"] == "tier_a_official" else 1,
                r["_orig_idx"],
            )
        )
        out = []
        for r in normalized[:max_results]:
            r.pop("_orig_idx", None)
            out.append(r)
        return out

    def _egress_http_request(
        self,
        url: str,
        *,
        method: str = "GET",
        data: Optional[bytes] = None,
        headers: Optional[Dict[str, str]] = None,
        allowed_hosts: Optional[tuple] = None,
    ) -> tuple:
        """Execute outbound HTTP via utils.egress_guard.safe_egress_request (0 attempts to blocked/private redirects)."""
        from utils.egress_guard import safe_egress_request, validate_egress_url

        hosts = allowed_hosts or self._ALLOWED_HOSTS
        resolver = self._resolver
        # Explicit pre-flight check via validate_egress_url
        validate_egress_url(url, allowed_hosts=hosts, resolver=resolver)

        insecure = os.environ.get("INSECURE_SKIP_VERIFY", "").lower() in {"1", "true", "yes"}
        context = ssl._create_unverified_context() if insecure else None
        req_headers = dict(headers or {})

        def _opener(target):
            req = urllib.request.Request(
                target.url,
                data=data,
                method=method,
                headers=req_headers,
            )
            open_kwargs: Dict[str, Any] = {"timeout": self._TIMEOUT_SECONDS}
            if urllib.request.urlopen is _ORIG_URLOPEN:
                handlers = [_NoRedirectHandler()]
                if context is not None:
                    handlers.append(urllib.request.HTTPSHandler(context=context))
                opener = urllib.request.build_opener(*handlers)
                try:
                    with opener.open(req, timeout=self._TIMEOUT_SECONDS) as resp:
                        status = getattr(resp, "status", None) or getattr(resp, "code", 200)
                        resp_headers = dict(resp.headers.items()) if getattr(resp, "headers", None) else {}
                        return int(status), resp_headers, resp.read()
                except urllib.error.HTTPError as exc:
                    if exc.code in (301, 302, 303, 307, 308):
                        resp_headers = dict(exc.headers.items()) if exc.headers else {}
                        return int(exc.code), resp_headers, b""
                    raise
            else:
                if context is not None:
                    open_kwargs["context"] = context
                try:
                    with urllib.request.urlopen(req, **open_kwargs) as resp:
                        status = getattr(resp, "status", None) or getattr(resp, "code", 200)
                        resp_headers = dict(resp.headers.items()) if getattr(resp, "headers", None) else {}
                        return int(status), resp_headers, resp.read()
                except urllib.error.HTTPError as exc:
                    if exc.code in (301, 302, 303, 307, 308):
                        resp_headers = dict(exc.headers.items()) if exc.headers else {}
                        return int(exc.code), resp_headers, b""
                    raise

        return safe_egress_request(
            url,
            opener=_opener,
            allowed_hosts=hosts,
            resolver=resolver,
            max_redirects=3,
        )

    @classmethod
    def _parse_ddg_html(cls, html_text: str, max_results: int = 5) -> List[Dict[str, Any]]:
        """Parse DuckDuckGo HTML/Lite results into structured dicts."""
        if not html_text:
            return []
        results: List[Dict[str, Any]] = []
        # Match result links (DuckDuckGo HTML uses class="result__a", Lite uses class="result-link")
        link_pattern = re.compile(
            r'<a[^>]+class="[^"]*(?:result__a|result-link)[^"]*"[^>]+href="([^"]+)"[^>]*>(.*?)</a>',
            re.IGNORECASE | re.DOTALL,
        )
        snippet_pattern = re.compile(
            r'<(?:a|div|td)[^>]+class="[^"]*(?:result__snippet|result-snippet)[^"]*"[^>]*>(.*?)</(?:a|div|td)>',
            re.IGNORECASE | re.DOTALL,
        )
        links = link_pattern.findall(html_text)
        snippets = snippet_pattern.findall(html_text)
        tag_re = re.compile(r"<[^>]+>")

        for idx, (raw_href, raw_title) in enumerate(links):
            href = _html.unescape(raw_href).strip()
            if "uddg=" in href:
                parsed = urllib.parse.urlsplit(href)
                qs = urllib.parse.parse_qs(parsed.query)
                if qs.get("uddg"):
                    href = qs["uddg"][0].strip()
            if href.startswith("//"):
                href = "https:" + href
            if not href.startswith(("http://", "https://")):
                continue
            title = _html.unescape(tag_re.sub("", raw_title)).strip()
            raw_snip = snippets[idx] if idx < len(snippets) else ""
            snippet = _html.unescape(tag_re.sub("", raw_snip)).strip()
            results.append({
                "title": title,
                "url": href,
                "content": snippet,
                "snippet": snippet,
                "published_date": "",
                "score": None,
            })
            if len(results) >= max_results * 2:
                break
        return results

    def _search_duckduckgo(self, query: str, max_results: int = 5) -> List[Dict[str, Any]]:
        """Free keyless fallback using DuckDuckGo HTML endpoint with egress guard."""
        url = f"{self._DDG_ENDPOINT}?{urllib.parse.urlencode({'q': query})}"
        status, _, body, _ = self._egress_http_request(
            url,
            method="GET",
            headers={
                "User-Agent": "green-agent/1.0",
                "Accept": "text/html,application/xhtml+xml",
            },
            allowed_hosts=("html.duckduckgo.com", "lite.duckduckgo.com"),
        )
        if status >= 400:
            raise urllib.error.HTTPError(url, status, f"DuckDuckGo HTTP {status}", {}, None)
        html_text = body.decode("utf-8", errors="replace") if isinstance(body, (bytes, bytearray)) else str(body)
        return self._parse_ddg_html(html_text, max_results=max_results)

    def execute(self, **kwargs) -> ToolResult:
        start = time.time()
        query = (kwargs.get("query") or "").strip()
        if not query:
            return ToolResult(success=False, error="查询内容不能为空",
                              execution_time=time.time() - start)

        try:
            max_results = int(kwargs.get("max_results") or 5)
        except (TypeError, ValueError):
            max_results = 5
        max_results = max(1, min(max_results, 10))
        topic = kwargs.get("topic") if kwargs.get("topic") in ("general", "news") else "general"
        days = 0
        try:
            days = max(0, int(kwargs.get("days") or 0))
        except (TypeError, ValueError):
            days = 0

        api_key = (os.environ.get("TAVILY_API_KEY") or "").strip()
        cache_key = (query.lower(), max_results, topic, days, bool(api_key))

        # Check in-memory TTL cache with strict expiry boundary: now >= expires_at MUST NOT reuse
        if self._cache_ttl_seconds > 0:
            now = self._now()
            with self._cache_lock:
                hit = self._cache.get(cache_key)
                if hit is not None:
                    expires_at, cached_data, cached_meta = hit
                    if now < expires_at:
                        out_data = dict(cached_data)
                        out_data["cache_hit"] = True
                        return ToolResult(
                            success=True,
                            data=out_data,
                            metadata=dict(cached_meta, cache_hit=True),
                            execution_time=time.time() - start,
                        )
                    self._cache.pop(cache_key, None)

        free_fallback_enabled = (
            os.environ.get("LIVE_SEARCH_FREE_FALLBACK", "true").strip().lower()
            not in ("0", "false", "no", "off")
        )
        # Keep missing-key degradation deterministic when running offline without explicit free-fallback override
        provider_used = ""
        fallback_reason = ""
        raw_items: List[Dict[str, Any]] = []
        tavily_error: Optional[Exception] = None

        if api_key:
            payload: Dict[str, Any] = {
                "query": query,
                "max_results": max_results,
                "topic": topic,
                # basic 每次 1 credit;advanced 翻倍,内测阶段没必要。
                "search_depth": "basic",
                "include_answer": False,
            }
            if days > 0:
                payload["days"] = days

            try:
                data = self._post_json(
                    payload,
                    api_key,
                    max_429_retries=self._max_429_retries,
                )
                raw_items = data.get("results") or []
                provider_used = "tavily"
            except Exception as exc:
                tavily_error = exc
                is_429 = isinstance(exc, urllib.error.HTTPError) and exc.code == 429
                _logger.warning("LiveSearch Tavily 调用失败 (429=%s): %s", is_429, exc)
                if is_429 and free_fallback_enabled:
                    fallback_reason = "tavily_429_fallback"
                    try:
                        raw_items = self._search_duckduckgo(query, max_results=max_results)
                        if raw_items:
                            provider_used = "duckduckgo_html"
                    except Exception as ddg_exc:
                        _logger.warning("LiveSearch DuckDuckGo 降级失败: %s", ddg_exc)
        else:
            fallback_reason = "missing_tavily_key"
            if free_fallback_enabled:
                try:
                    raw_items = self._search_duckduckgo(query, max_results=max_results)
                    if raw_items:
                        provider_used = "duckduckgo_html"
                except Exception as ddg_exc:
                    _logger.warning("LiveSearch 零Key DuckDuckGo 降级失败: %s", ddg_exc)

        results = self._normalize_and_rank_results(raw_items, max_results=max_results)

        if not results:
            if not api_key:
                err_msg = "未配置 TAVILY_API_KEY,且免费公开检索降级未返回可用结果,本次未能联网检索最新资讯(已退回本地知识库,状态:待核验)。"
            elif tavily_error is not None:
                err_msg = f"联网检索失败({tavily_error.__class__.__name__}),已退回本地知识库(状态:待核验)。"
            else:
                err_msg = "联网检索没有返回可用结果(状态:待核验)。"
            return ToolResult(
                success=False,
                data={
                    "query": query,
                    "results": [],
                    "count": 0,
                    "degraded": True,
                    "verification_status": "待核验",
                    **({"fallback_reason": fallback_reason} if fallback_reason else {}),
                },
                error=err_msg,
                execution_time=time.time() - start,
            )

        has_official = any(r.get("authority_tier") == "tier_a_official" for r in results)
        result_data: Dict[str, Any] = {
            "query": query,
            "results": results,
            "count": len(results),
            "provider": provider_used or "tavily",
            "topic": topic,
            "degraded": False,
            "verification_status": "官方来源可核验" if has_official else "公开来源待交叉核验",
            "cache_hit": False,
        }
        if fallback_reason:
            result_data["fallback_reason"] = fallback_reason
        result_meta = {
            "source": "Tavily Search API" if result_data["provider"] == "tavily" else "DuckDuckGo HTML Fallback"
        }

        if self._cache_ttl_seconds > 0:
            expires_at = self._now() + self._cache_ttl_seconds
            with self._cache_lock:
                if len(self._cache) >= 128:
                    self._cache.pop(next(iter(self._cache)))
                self._cache[cache_key] = (expires_at, dict(result_data), dict(result_meta))

        return ToolResult(
            success=True,
            data=result_data,
            error=None,
            metadata=result_meta,
            execution_time=time.time() - start,
        )

    def _post_json(
        self,
        payload: Dict[str, Any],
        api_key: str,
        attempts: int = 2,
        max_429_retries: int = 1,
    ) -> Dict:
        """POST 到搜索 API,经 egress_guard 校验并带有限重试(429 最多重试 max_429_retries 次);失败抛异常交给调用方降级。"""
        last_error: Optional[Exception] = None
        body = json.dumps(payload).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": "green-agent/1.0",
        }
        retries_429 = 0
        max_attempts = max(1, int(attempts))
        attempt = 0
        while attempt < max_attempts:
            attempt += 1
            try:
                status, _, raw, _ = self._egress_http_request(
                    self._ENDPOINT,
                    method="POST",
                    data=body,
                    headers=headers,
                    allowed_hosts=("api.tavily.com",),
                )
                if status == 429:
                    raise urllib.error.HTTPError(self._ENDPOINT, 429, "Too Many Requests", {}, None)
                if status >= 400:
                    raise urllib.error.HTTPError(self._ENDPOINT, status, f"HTTP {status}", {}, None)
                text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw)
                return json.loads(text)
            except urllib.error.HTTPError as exc:
                last_error = exc
                if exc.code == 429:
                    if retries_429 < max_429_retries:
                        retries_429 += 1
                        time.sleep(0.2 * retries_429)
                        # Ensure we can perform the bounded 429 retry even if attempts == 1
                        if attempt >= max_attempts:
                            max_attempts = attempt + 1
                        continue
                    raise
                if attempt < max_attempts:
                    time.sleep(0.2 * attempt)
            except Exception as exc:
                last_error = exc
                # Do not retry SSRF/egress blocks
                if exc.__class__.__name__ == "EgressBlockedError":
                    raise
                if attempt < max_attempts:
                    time.sleep(0.2 * attempt)
        raise last_error or OSError("search provider request failed")


# ============ B. 碳足迹查询统计工具 ============


class CarbonBehaviorQuantificationTool(BaseTool):
    """Calculate from sourced factors; does not register completion or grant points."""

    @property
    def name(self):
        return "carbon_behavior_quantification"

    @property
    def description(self):
        return ("量化行为碳排放或相对明确基线的避免排放。电量消耗用electricity_consumption，"
                "节电用electricity；节电必须提供saved_kwh或baseline_kwh+actual_kwh，"
                "以及baseline_description与period。只明确计划节电saved_kwh但缺基线或周期时，"
                "planning_estimate仍可给出条件成立时的量级，不外推年度。公交、地铁、自驾仅有公里数时，planning_estimate返回"
                "有历史因子和假设的情景粗估，可回答大约多少；不是实际排放记录或核证减排。不会保存行为或发积分。")

    @property
    def parameters(self):
        return [
            {"name": "behavior_type", "type": "string", "required": True,
             "description": "electricity_consumption/electricity/walk/bike/bus/diet/consumption等"},
            {"name": "amount", "type": "number", "required": True,
             "description": "有限非负活动量，电力kWh、出行km；不能从打卡次数猜节电度数"},
            {"name": "details", "type": "object", "required": False,
             "description": "按用户明确提供的信息填写region、saved_kwh或baseline_kwh和actual_kwh、baseline_description、period。计划用evidence_level=planned；boundary=electricity_lifecycle指定生命周期。不得捏造基线或数据。"},
        ]

    def execute(self, **kwargs):
        from carbon.accounting import quantify_behavior
        started = time.time()
        try:
            result = quantify_behavior(kwargs.get("behavior_type", ""), kwargs.get("amount"),
                                       kwargs.get("details"))
            details = kwargs.get("details") or {}
            modes = {"bus": "公交", "metro": "地铁", "drive": "自驾", "taxi": "出租车", "transit": "公交+地铁"}
            if result["behavior_type"] in modes:
                scenario = assess_route_carbon(modes[result["behavior_type"]], kwargs.get("amount"),
                                              details.get("city") or details.get("region"))
                if scenario.get("carbon_status") == "estimated_scenario":
                    result["planning_estimate"] = scenario
                    result["notes"].append("可使用planning_estimate回答情景粗估；该数值不会填入实际排放或减排账本。")
            elif (result["behavior_type"] == "electricity" and result["status"] == "unquantified"
                  and "saved_kwh" in details):
                # The accounting path has already validated this explicit input.
                # A conditional plan can show its scale without inventing a
                # missing baseline, reporting period or completed reduction.
                factor = result["factor"]
                saved = float(details["saved_kwh"])
                result["planning_estimate"] = {
                    "carbon_kg": round(saved * factor["value"], 8),
                    "carbon_status": "estimated_scenario", "carbon_unit": result["unit"],
                    "carbon_boundary": factor["boundary"], "carbon_factor": factor["value"],
                    "carbon_factor_unit": factor["factor_unit"], "carbon_factor_source": factor["source_url"],
                    "carbon_factor_version": factor["version"], "factor": factor,
                    "carbon_formula": "明确填写的计划节电kWh × 适用电力因子",
                    "planned_saved_kwh": saved, "period": result.get("period"),
                    "carbon_assumptions": [
                        "假设填写的节电度数能够被真实省下，仅展示这一数量对应的条件情景，不证明已经节省。",
                        "基线或周期信息不完整，不外推月度/年度，也不填入实际减排账本。",
                        "采用因子注明的历史统计年度和地区；CO2与生命周期CO2e分别核算，不相加。",
                    ],
                    "carbon_note": "条件节电情景粗估；缺少基线或周期，非实测和非核证减排",
                }
                result["notes"].append("已提供的节电度数可用planning_estimate回答条件情景；实际及避免排放账本保持未量化。")
            return ToolResult(success=True, data=result, execution_time=time.time()-started)
        except (ValueError, TypeError) as exc:
            return ToolResult(success=False, error=str(exc), execution_time=time.time()-started)


class CarbonFootprintTool(BaseTool):
    """Query the authenticated user's persistent, separately typed carbon records."""

    @property
    def name(self):
        return "carbon_footprint_query"

    @property
    def description(self):
        return "查询用户已记录活动与碳估算，按CO2/CO2e分开实际排放和相对基线的避免排放，展示未量化及历史口径不明记录。"

    @property
    def parameters(self):
        return [
            {"name": "user_id", "type": "string", "required": True, "description": "由当前会话身份提供"},
            {"name": "period", "type": "string", "required": False, "default": "month",
             "description": "week/month/year/all"},
            {"name": "category", "type": "string", "required": False, "default": "all",
             "description": "分类筛选，all表示全部"},
        ]

    def execute(self, **kwargs):
        started = time.time()
        user_id = kwargs.get("user_id", "")
        if not user_id:
            return ToolResult(success=False, error="user_id不能为空")
        period = kwargs.get("period", "month")
        category = kwargs.get("category", "all")
        days = {"week": 7, "month": 30, "year": 365, "all": 9999}.get(period, 30)
        try:
            from user_profile.persistence import get_behavior_persistence
            report = get_behavior_persistence().get_carbon_report(user_id, days, category=category)
            data = {"user_id": user_id, "period": period, **report,
                    "total_emission_kg": report["actual_emission_kg"].get("CO2"),
                    "total_reduction_kg": report["avoided_emission_kg"].get("CO2"),
                    "net_emission_kg": None, "grade": None, "comparison": None}
            return ToolResult(success=True, data=data, execution_time=time.time()-started)
        except Exception as exc:
            return ToolResult(success=False, error=f"碳足迹查询失败: {exc}", execution_time=time.time()-started)


# ============ C. 出行规划工具（高德真实路径 API） ============


class TravelPlanningTool(BaseTool):
    """出行规划工具 — 查询真实路线并标注碳排证据状态。"""

    @property
    def name(self) -> str:
        return "travel_planning"

    @property
    def description(self) -> str:
        return ("规划低碳出行方案，输入出发地和目的地，返回公交/地铁/骑行/自驾真实路线；"
                "有距离即可给出透明的历史因子碳排情景粗估，展示公式与假设；不能当作实际或核证减排。"
                "出发地填'当前位置/这里'时，仅使用已授权的有效浏览器定位；没有精确定位则需提供具体出发地点。家的地址不能由当前位置推断。")

    @property
    def parameters(self) -> List[Dict[str, Any]]:
        return [
            {"name": "origin", "type": "string", "description": "出发地(可填'当前位置/这里'，需有效授权定位；我家需具体地址)", "required": True},
            {"name": "destination", "type": "string", "description": "目的地", "required": True},
            {
                "name": "mode",
                "type": "string",
                "description": "偏好方式：transit(公交地铁)/cycling(骑行)/walking(步行)/driving(自驾)/all，默认all",
                "required": False,
                "default": "all",
            },
        ]

    def execute(self, **kwargs) -> ToolResult:
        start = time.time()
        origin = kwargs.get("origin", "")
        destination = kwargs.get("destination", "")
        mode = kwargs.get("mode", "all")
        user_id = kwargs.get("user_id", "")
        city = kwargs.get("city", "")  # 用户真实城市(实时定位/画像解析),用作 geocode 消歧
        location = kwargs.get("location", None)  # 用户真实定位 dict(含 lat/lng/city),精确消歧/起点
        if location is None:
            location = {}

        # The registry shares tools between users. Provider diagnostics belong
        # to this call, just like location and endpoint city evidence.
        provider_status = {"allow_access_combinations": mode == "all" and kwargs.get('include_access_combinations', True) is True}

        if (not isinstance(origin, str) or not origin.strip()
                or not isinstance(destination, str) or not destination.strip()
                or not isinstance(mode, str) or mode not in {"all", "transit", "cycling", "walking", "driving"}):
            return ToolResult(
                success=False, error="请提供文字形式的出发地和目的地，并选择公交、骑行、步行、自驾或全部方式。",
                data={"code": "INVALID_TRAVEL_REQUEST", "routes": []}, execution_time=time.time() - start
            )
        origin, destination = origin.strip(), destination.strip()

        # A fallback city is useful to disambiguate a named destination, but is
        # not evidence for a person's current departure point. "Home" also
        # needs an explicit saved address; GPS only establishes current place.
        current_aliases = ("当前位置", "当前地点", "这里", "这儿", "出发地", "出发", "current location", "here")
        if origin.strip().lower() in ("我家", "家", "home"):
            return ToolResult(success=False, error="请填写家的具体地址；当前位置与家庭地址可能不同。",
                              data={"code": "HOME_ADDRESS_REQUIRED", "routes": []}, execution_time=time.time() - start)
        if origin.strip().lower() in current_aliases:
            from utils.geolocate import can_route_current_location, normalize_browser_location
            if location.get("source") in ("browser", "gps"):
                try:
                    location = normalize_browser_location(location).to_dict()
                except ValueError:
                    location = {}
            if not can_route_current_location(location):
                return ToolResult(success=False,
                    error="尚未获得可用于路线规划的当前位置。请点击“使用当前位置”授权定位，或填写具体出发地点；城市/IP定位只能确定大致城市。",
                    data={"code": "PRECISE_LOCATION_REQUIRED", "routes": [], "location_source": location.get("source", "unknown")},
                    execution_time=time.time() - start)

        # 解析 geocode 城市提示:city > location.city > 画像 region > 默认城市。
        # 用于消歧"国贸"这类无城市名的 POI,避免被 geocode 到远处(如新疆)。
        geocode_city = (city or "").strip()
        if not geocode_city and location:
            geocode_city = (location.get("city") or "").strip()
        if not geocode_city and user_id:
            try:
                from utils.geolocate import best_location
                geo = best_location(handler=None, user_id=user_id)
                if geo and geo.city:
                    geocode_city = geo.city
            except RUN_STOP_ERRORS:
                raise
            except Exception:
                geocode_city = ""
        if not geocode_city:
            geocode_city = _DEFAULT_CITY
        # Keep the location request-local. Tool instances are shared by the
        # registry; storing GPS on self can mix two users' concurrent routes.

        api_key = os.environ.get("GAODE_API_KEY", "")
        if not api_key:
            _logger.warning(
                "TravelPlanning 未配置 GAODE_API_KEY origin=%r destination=%r",
                origin, destination,
            )
            return ToolResult(
                success=False,
                error="真实路线服务尚未配置，无法生成可验证的出行方案。请配置高德 Web 服务 API Key 后重试。",
                data={"code": "ROUTE_PROVIDER_NOT_CONFIGURED", "routes": [],
                      "source": "高德地图 Web 服务 API"},
                execution_time=time.time() - start,
            )
        else:
            try:
                result = self._gaode_route(
                    origin, destination, api_key, geocode_city=geocode_city,
                    user_location=location or {}, provider_status=provider_status, mode=mode,
                )
            except TypeError:
                # Backward compatibility with test monkeypatches of _gaode_route without mode param
                result = self._gaode_route(
                    origin, destination, api_key, geocode_city=geocode_city,
                    user_location=location or {}, provider_status=provider_status,
                )
            if not result:
                _logger.warning(
                    "TravelPlanning 高德查询失败 origin=%r destination=%r api_key_configured=%s",
                    origin, destination, bool(api_key),
                )
                code = "ROUTE_PROVIDER_RATE_LIMITED" if provider_status.get("rate_limited") else "ROUTE_UNAVAILABLE"
                detail = ("路线服务达到调用限制" if provider_status.get("rate_limited") else
                          "没有取得可验证的路线，请核对起终点或稍后重试")
                return ToolResult(success=False, error=detail,
                    data={"code": code, "routes": [], "source": "高德地图 Web 服务 API",
                          "provider_detail": provider_status.get("info", "")[:120]},
                    execution_time=time.time() - start)

        # 获取出发地天气(影响骑行/步行评分)
        weather_info = self._fetch_weather_at(
            result.get("origin_coord"), result.get("origin_city") or geocode_city or _DEFAULT_CITY
        )
        result["weather"] = weather_info
        from agent.travel.mobility import scope, apply_eligibility
        travel_scope = scope(result.get('origin_city'), result.get('destination_city'))
        result['route_scope'] = travel_scope
        mode_types = {
            "transit": {"公交+地铁", "公交", "地铁", "公共交通（含铁路）"}, "cycling": {"骑行"},
            "walking": {"步行"}, "driving": {"自驾"}, "all": None,
        }
        allowed = mode_types.get(mode)
        if allowed is not None:
            result["routes"] = [r for r in result["routes"] if r.get("type") in allowed]
        if not result["routes"]:
            if provider_status.get("rate_limited"):
                return ToolResult(success=False, error="路线服务达到调用限制，请稍后重试。",
                    data={**result, "code": "ROUTE_PROVIDER_RATE_LIMITED",
                          "provider_detail": provider_status.get("info", "")[:120]},
                    execution_time=time.time() - start)
            return ToolResult(success=False, error="所选出行方式没有取得真实路线。",
                data={**result, "code": "MODE_ROUTE_UNAVAILABLE"},
                execution_time=time.time() - start)

        # 多因素评分: 碳排 + 费用 + 时长 + 天气 (支持用户信念权重 + 个人步行/作用域约束)
        weights = kwargs.get("weights") or {
            "carbon": 0.4,
            "cost": 0.2,
            "duration": 0.2,
            "weather": 0.2,
        }
        apply_eligibility(result['routes'], travel_scope, mode)
        from agent.travel.outdoor import restriction
        outdoor_reason = restriction((weather_info or {}).get("outdoor"))
        if outdoor_reason:
            for route in result["routes"]:
                if route.get("type") in ("骑行", "步行"):
                    route.update(recommendation_eligible=False, exclusion_reason=outdoor_reason)
        # Apply optional personal walking limit & scoped exclusions from ScopedBeliefStore
        excluded_modes = set(kwargs.get("excluded_modes") or ())
        max_walk_km = kwargs.get("max_walk_km")
        if excluded_modes or max_walk_km is not None:
            from agent.decision.scorer import _TRAVEL_TYPE_TO_TARGET, _extract_walk_km
            for route in result['routes']:
                tgt = _TRAVEL_TYPE_TO_TARGET.get(str(route.get('type') or ''), '')
                if tgt and tgt in excluded_modes:
                    route['recommendation_eligible'] = False
                    route['exclusion_reason'] = f'scoped_constraint:{tgt}'
                elif max_walk_km is not None:
                    wkm = _extract_walk_km(route)
                    if wkm is not None and wkm > float(max_walk_km):
                        route['recommendation_eligible'] = False
                        route['exclusion_reason'] = f'exceeds_max_walk_km({wkm:.2f}>{float(max_walk_km):.2f})'
        # Verified derived options remain preview-only while availability and
        # station interchange time are unobserved; never score them as originals.
        originals = [r for r in result['routes'] if not r.get('composition')]
        result["recommended"] = self._recommend_route(originals, weather_info, weights)
        result['mobility'] = {'scope': travel_scope, 'combination_count': sum(bool(r.get('composition')) for r in result['routes']),
                              'candidate_scope': 'queried_provider_modes_not_exhaustive',
                              'missing_services': ['航班未接入，高铁余票与票价须指定日期另查 12306'] if travel_scope in ('cross_province','intercity') else []}
        result["weights"] = weights

        # 真实高德路径用此 source;估算降级路径已在上方设置自己的 source,setdefault 不覆盖
        result.setdefault("source", "高德地图 Web 服务 API")
        carbon_known = sum(r.get("carbon_kg") is not None for r in result["routes"])
        result["data_quality"] = {
            "route_geometry": "provider_observed_or_separately_derived_segments" if result['mobility']['combination_count'] else "provider_observed",
            "distance_duration": "provider_observed_with_partial_combination_subtotals" if result['mobility']['combination_count'] else "provider_observed",
            "fare": "provider_observed_or_unknown",
            "carbon": "boundary_limited_or_historical_reference_scenario",
            "carbon_routes_available": carbon_known,
            "carbon_routes_total": len(result["routes"]),
            "weather": "Open-Meteo observed" if weather_info else "unavailable",
        }
        return ToolResult(success=True, data=result, execution_time=time.time() - start)

    def _get_cache_lock(self) -> threading.Lock:
        lock = getattr(self, "_cache_lock", None)
        if lock is None:
            with _TRAVEL_CACHE_INIT_LOCK:
                lock = getattr(self, "_cache_lock", None)
                if lock is None:
                    lock = threading.Lock()
                    self._cache_lock = lock
        return lock

    @staticmethod
    def _record_rate_limit(payload: Any, provider_status: Optional[Dict]) -> None:
        if not isinstance(payload, dict) or provider_status is None:
            return
        info = str(
            payload.get("info")
            or payload.get("errmsg")
            or payload.get("errdetail")
            or ""
        )
        if info and (any(k in info.upper() for k in ("CUQPS", "LIMIT", "QUOTA")) or "限流" in info):
            provider_status.update(rate_limited=True, info=info)

    def _gaode_route(
        self, origin: str, destination: str, api_key: str, geocode_city: Optional[str] = None,
        user_location: Optional[Dict] = None, provider_status: Optional[Dict] = None,
        mode: str = "all",
    ) -> Optional[Dict]:
        """调用高德公交路线 API

        geocode_city: geocode 时的城市提示(来自用户真实定位/画像),用于消歧"国贸"这类
        无城市名的 POI,避免被解析到远处。默认 _DEFAULT_CITY。
        mode: 当 mode != "all" 时仅调用对应模式的高德端点,节省配额与延迟。
        """
        geocode_city = geocode_city or _DEFAULT_CITY
        mode = mode if mode in {"all", "transit", "cycling", "walking", "driving"} else "all"
        try:
            import urllib.request

            # Nationwide matches preserve explicit remote cities. Locality is
            # resolved from endpoint evidence, never distance from the user.
            def city_name(value):
                return str(value or "").removesuffix("市")

            def explicit_city(address, place):
                name = city_name((place or {}).get("city"))
                return bool(name and name in address)

            def lookup(address, scope=None):
                value = self._gaode_geocode(address, api_key, city=scope,
                    details=True, provider_status=provider_status)
                if isinstance(value, str):  # compatibility with existing adapters
                    value = {"location": value}
                return value if isinstance(value, dict) and self._valid_route_coord(value.get("location")) else None

            _BROAD_LEVELS = {"省", "市", "区县", "乡镇", "村庄", "未知"}
            _STRONG_LANDMARK_HINTS = (
                "外滩", "东方明珠", "天安门", "故宫", "西湖", "兵马俑", "迪士尼",
                "广州塔", "小蛮腰", "洪崖洞", "宽窄巷子", "黄鹤楼", "夫子庙", "鼓浪屿",
                "机场", "火车站", "高铁站", "虹桥", "浦东", "大兴", "首都机场",
            )

            def _is_strong_place_match(address, item):
                if not isinstance(item, dict):
                    return False
                addr = str(address or "").strip()
                fa = str(item.get("formatted_address") or "").strip()
                lvl = str(item.get("level") or "").strip()
                if lvl in _BROAD_LEVELS:
                    return False
                if fa and addr and (fa.endswith(addr) or addr in fa):
                    return True
                if any(h in addr for h in _STRONG_LANDMARK_HINTS):
                    return True
                return False

            def _is_exact_local_match(address, item):
                if not isinstance(item, dict):
                    return False
                addr = str(address or "").strip()
                fa = str(item.get("formatted_address") or "").strip()
                lvl = str(item.get("level") or "").strip()
                if lvl in _BROAD_LEVELS:
                    return False
                if fa and addr:
                    return fa.endswith(addr)
                return False

            def scoped(address, place, scope, *, is_destination: bool = False):
                if explicit_city(address, place) or not scope:
                    return place
                if place and city_name(place.get("city")) == city_name(scope):
                    return place
                candidate = lookup(address, scope)
                # The provider may still return a result outside its city
                # hint. Do not adopt a conflicting city as a local match.
                if not (candidate and (not candidate.get("city") or city_name(candidate.get("city")) == city_name(scope))):
                    return place
                # Prevent cross-city anchor drift: if unscoped destination already resolved
                # a specific well-known place in another city with a strong name match,
                # do not blindly overwrite it with a weak local fallback in origin_city.
                if (
                    is_destination
                    and place
                    and place.get("city")
                    and city_name(place.get("city")) != city_name(scope)
                    and _is_strong_place_match(address, place)
                    and not _is_exact_local_match(address, candidate)
                ):
                    return place
                return candidate

            user_loc = user_location or {}
            u_lng = user_loc.get("lng")
            u_lat = user_loc.get("lat")

            # GPS establishes only the explicitly requested current origin.
            origin_is_self = origin.strip().lower() in ("当前位置", "当前地点", "这里", "这儿", "出发地", "出发", "current location", "here")
            if origin_is_self and u_lng and u_lat:
                origin_place = {"location": f"{u_lng},{u_lat}", "city": user_loc.get("city") or geocode_city}
                dest_place = lookup(destination)
            else:
                try:
                    import contextvars
                    from concurrent.futures import ThreadPoolExecutor
                    with ThreadPoolExecutor(max_workers=2) as _geo_pool:
                        _fo = _geo_pool.submit(contextvars.copy_context().run, lookup, origin)
                        _fd = _geo_pool.submit(contextvars.copy_context().run, lookup, destination)
                        origin_place = _fo.result()
                        dest_place = _fd.result()
                except Exception:
                    origin_place = lookup(origin)
                    dest_place = lookup(destination)
            destination_explicit = explicit_city(destination, dest_place)
            if not origin_is_self:
                # A named remote destination does not imply departure there.
                # Use its locality only when both national matches agree.
                same_city = bool(origin_place and dest_place and origin_place.get("city")
                                 and city_name(origin_place.get("city")) == city_name(dest_place.get("city")))
                origin_scope = dest_place.get("city") if destination_explicit and same_city else geocode_city
                origin_place = scoped(origin, origin_place, origin_scope)
            origin_city = (origin_place or {}).get("city") or geocode_city
            dest_place = scoped(destination, dest_place, origin_city, is_destination=True)
            destination_city = (dest_place or {}).get("city") or origin_city
            origin_coord = (origin_place or {}).get("location")
            dest_coord = (dest_place or {}).get("location")

            if not self._valid_route_coord(origin_coord) or not self._valid_route_coord(dest_coord):
                # P6.S.26 fix: 显式记录 geocode 失败,便于排查
                _logger.warning(
                    "TravelPlanning geocode failed origin=%r dest=%r origin_coord=%r dest_coord=%r",
                    origin, destination, origin_coord, dest_coord,
                )
                return None

            want_transit = mode in ("all", "transit")
            want_cycling = mode in ("all", "cycling")
            want_driving = mode in ("all", "driving")
            want_walking = mode in ("all", "walking")

            formatted_routes = []
            if want_transit:
                # 公交路线
                # fix(双重编码): 坐标直接交 urlencode 统一编码。原实现先 quote(coord) 再 urlencode,
                # 导致逗号被二次编码成 %252C,高德解析不出坐标 → status!=1 → 误判"高德不可用"而降级估算。
                url = "https://restapi.amap.com/v3/direction/transit/integrated"
                params = {
                    "key": api_key,
                    "origin": origin_coord,
                    "destination": dest_coord,
                    "city": (origin_place or {}).get("citycode") or origin_city,
                    "cityd": (dest_place or {}).get("citycode") or destination_city,
                    "extensions": "all",
                }
                url += "?" + urllib.parse.urlencode(params)

                try:
                    data = self._read_json(url)
                except RUN_STOP_ERRORS:
                    raise
                except Exception as exc:
                    _logger.warning("TravelPlanning transit route unavailable: %s", exc)
                    data = {}
                if data and data.get("status") != "1":
                    self._record_rate_limit(data, provider_status)
                route = data.get("route") or {}
                transits = route.get("transits", []) if isinstance(route, dict) else []
                transits = transits if isinstance(transits, list) else []

                from agent.travel.mobility import describe_transit
                for t in transits[:3]:
                    try:
                        if not isinstance(t, dict):
                            continue
                        duration = self._provider_duration_minutes(t.get("duration"))
                        segments = self._normalise_transit_segments(t.get("segments"))
                        if duration is None or segments is None:
                            continue
                        t = {**t, "segments": segments}
                        includes_railway = any(seg.get("railway") for seg in segments)
                        line_info = []
                        # P6.S.24 + Bug1 fix: polyline 真数据在嵌套层(bus.buslines[].polyline / walking.steps[].polyline)
                        polyline_parts = []
                        for seg in t.get("segments", []):
                            # Walking precedes the ride within an AMap segment. Both
                            # can exist; never skip it because bus is also present.
                            if seg.get("walking") and seg["walking"].get("steps"):
                                walk_distance = sum(float(s.get("distance", 0) or 0) for s in seg["walking"]["steps"])
                                line_info.append(f"步行{walk_distance:g}米")
                                for step in seg["walking"]["steps"]:
                                    if step.get("polyline"):
                                        polyline_parts.append(step["polyline"])
                            if seg.get("bus") and seg["bus"].get("buslines"):
                                line_info.append(f"公交{seg['bus']['buslines'][0]['name']}")
                                # buslines are alternatives for this segment, not
                                # successive rides. Choose one consistently with steps.
                                for bl in seg["bus"]["buslines"][:1]:
                                    if bl.get("polyline"):
                                        polyline_parts.append(bl["polyline"])
                            elif seg.get("metro"):
                                line_info.append(f"地铁{seg['metro']['name']}")
                                # metro 也可能有 buslines 嵌套
                                if seg["metro"].get("buslines"):
                                    for bl in seg["metro"]["buslines"][:1]:
                                        if bl.get("polyline"):
                                            polyline_parts.append(bl["polyline"])
                            railway = seg.get("railway") or {}
                            if railway:
                                line_info.append(str(railway.get("name") or railway.get("trip") or "铁路接驳"))

                        # P6.S.15: 详细分段步骤(步行X米 → 乘X线(站→站,N站) → ...),供 LLM/前端给出"具体怎么走"
                        steps = []
                        for seg in t.get("segments", []):
                            walk = seg.get("walking") or {}
                            w_steps = walk.get("steps") or []
                            if w_steps:
                                dist = sum(float(s.get("distance", 0) or 0) for s in w_steps)
                                instr = w_steps[0].get("instruction", "") or ""
                                steps.append(f"步行{int(dist)}米" + (f"({instr})" if instr else ""))
                            bus = seg.get("bus") or {}
                            for bl in (bus.get("buslines", []) or [])[:1]:
                                name = bl.get("name", "公交")
                                dep = (bl.get("departure_stop") or {}).get("name", "")
                                arr = (bl.get("arrival_stop") or {}).get("name", "")
                                via = bl.get("via_num", 0)
                                try:
                                    via_n = int(via)
                                except (TypeError, ValueError):
                                    via_n = 0
                                steps.append(f"乘坐{name}({dep}→{arr}{',' + str(via_n) + '站' if via_n else ''})")
                            metro = seg.get("metro") or {}
                            if metro and metro.get("name"):
                                dep = (metro.get("departure_stop") or {}).get("name", "")
                                arr = (metro.get("arrival_stop") or {}).get("name", "")
                                via = metro.get("via_num", 0)
                                try:
                                    via_n = int(via)
                                except (TypeError, ValueError):
                                    via_n = 0
                                steps.append(f"乘坐{metro['name']}({dep}→{arr}{',' + str(via_n) + '站' if via_n else ''})")
                            railway = seg.get("railway") or {}
                            if railway:
                                name = railway.get("name") or railway.get("trip") or "铁路"
                                departure = railway.get("departure_stop") or {}
                                arrival = railway.get("arrival_stop") or {}
                                dep = departure.get("name", "") if isinstance(departure, dict) else ""
                                arr = arrival.get("name", "") if isinstance(arrival, dict) else ""
                                steps.append(f"乘坐{name}({dep}→{arr})；班次与票务请以官方渠道为准")

                        # Bug1 + Bug19 fix: 高德返回的 cost 可能是 [] / {} / "3.0" 多种类型
                        # 优先从顶层 cost 读取,若为空数组则从 segments 累加 cost(公交+地铁通常每段都有 cost)
                        cost_raw = t.get("cost", 0)
                        cost_yuan = 0
                        if isinstance(cost_raw, (list, dict)):
                            # 顶层 cost 空,尝试从 segments 累加
                            seg_cost = 0.0
                            for seg in t.get("segments", []):
                                if isinstance(seg.get("cost"), (int, float, str)):
                                    try:
                                        seg_cost += float(seg["cost"])
                                    except (TypeError, ValueError):
                                        pass
                                # buslines/metro 内部 buslines 仅取首条备选,避免重复累加备选线路票价
                                for line_key in ("bus", "metro"):
                                    line = seg.get(line_key, {})
                                    if isinstance(line.get("cost"), (int, float, str)):
                                        try:
                                            seg_cost += float(line["cost"])
                                        except (TypeError, ValueError):
                                            pass
                                    for bl in (line.get("buslines", []) or [])[:1]:
                                        bc = bl.get("cost")
                                        if isinstance(bc, (int, float, str)):
                                            try:
                                                seg_cost += float(bc)
                                            except (TypeError, ValueError):
                                                pass
                            cost_yuan = round(seg_cost, 1) if seg_cost > 0 else 0
                        else:
                            try:
                                cost_yuan = round(float(cost_raw), 1)
                            except (TypeError, ValueError):
                                cost_yuan = 0

                        # P6.S.26 fix: 保留 1 位小数,避免 <1km 段显示 0.0km
                        # duration 高德返秒,distance 高德返米
                        activity_distance = provider_distance_km(t.get("distance"))
                        if activity_distance is None:
                            continue
                        distance = round(activity_distance, 1)
                        # P6.S.24: 拼接 polyline(各段用 ; 分隔,前端解码)
                        polyline = ";".join(polyline_parts) if polyline_parts else None

                        formatted_routes.append(
                            {
                                "type": "公共交通（含铁路）" if includes_railway else "公交+地铁",
                                "includes_railway": includes_railway,
                                "line": " → ".join(line_info) if line_info else "公交",
                                "steps": steps,            # P6.S.15: 详细分段步骤(步行/乘X线/换乘)
                                "duration_min": duration,
                                "distance_km": distance,
                                "route_distance_raw_km": activity_distance,
                                "journey_legs": describe_transit(segments),
                                **assess_route_carbon("公共交通（含铁路）" if includes_railway else "公交+地铁", activity_distance, origin_city,
                                                      transit_carbon_segments(t.get("segments"))),
                                "cost_yuan": cost_yuan if math.isfinite(cost_yuan) and cost_yuan > 0 else None,
                                "polyline": polyline,    # Bug1 fix: 嵌套层提取
                                "geometry_segments": polyline_parts,
                                "from": origin,
                                "to": destination,
                                "route_source": "高德公交换乘路径规划 API",
                                "fare_source": "高德返回票价" if math.isfinite(cost_yuan) and cost_yuan > 0 else "unavailable",
                            }
                        )
                    except (AttributeError, KeyError, TypeError, ValueError, OverflowError) as exc:
                        _logger.warning("TravelPlanning skipped malformed transit candidate: %s", type(exc).__name__)

            all_routes = formatted_routes

            # 骑行路线
            if want_cycling:
                cycling_url = "https://restapi.amap.com/v4/direction/bicycling"
                cycling_params = {
                    "key": api_key,
                    "origin": origin_coord,           # 只经 urlencode 编码一次,避免逗号二次编码成 %252C
                    "destination": dest_coord,
                }
                cycling_url += "?" + urllib.parse.urlencode(cycling_params)

                cycling_result = None
                try:
                    cycling_data = self._read_json(cycling_url)
                    if str(cycling_data.get("errcode")) == "0" and cycling_data.get("data"):
                        paths = cycling_data["data"].get("paths", [])
                        if paths:
                            p = paths[0]
                            cycling_distance = provider_distance_km(p.get("distance"))
                            cycling_duration = self._provider_duration_minutes(p.get("duration"))
                            if cycling_distance is None or cycling_duration is None:
                                raise ValueError("Cycling provider did not return a valid route distance")
                            # P6.S.26 fix: 距离/时长保留 1 位小数
                            cycling_result = {
                                "type": "骑行",
                                "distance_km": round(cycling_distance, 1),
                                "route_distance_raw_km": cycling_distance,
                                "duration_min": cycling_duration,
                                **assess_route_carbon("骑行"),
                                "cost_yuan": 0,
                                "polyline": ";".join(s.get("polyline", "") for s in p.get("steps", []) if s.get("polyline")),
                                "geometry_segments": [s["polyline"] for s in p.get("steps", []) if s.get("polyline")],
                                "steps": [s.get("instruction") for s in p.get("steps", []) if s.get("instruction")],
                                "route_source": "高德骑行路径规划 API",
                                "from": origin,
                                "to": destination,
                            }
                    else:
                        self._record_rate_limit(cycling_data, provider_status)
                except RUN_STOP_ERRORS:
                    raise
                except Exception:
                    # 跨城骑行(>50km)通常没有数据,不报错
                    pass
                if cycling_result:
                    all_routes.append(cycling_result)

            if want_driving:
                driving = self._gaode_simple_route(
                    "https://restapi.amap.com/v3/direction/driving", origin_coord,
                    dest_coord, api_key, "自驾",
                    params={"extensions": "base", "strategy": "10"},
                    provider_status=provider_status,
                )
                if driving:
                    driving.update(assess_route_carbon("自驾", driving["route_distance_raw_km"], origin_city))
                    all_routes.append(driving)
            if want_walking:
                walking = self._gaode_simple_route(
                    "https://restapi.amap.com/v3/direction/walking", origin_coord,
                    dest_coord, api_key, "步行",
                    provider_status=provider_status,
                )
                if walking and walking["distance_km"] <= 10:
                    all_routes.append(walking)

            from agent.travel.mobility import scope, access_enabled, build_access_options
            if (scope(origin_city, destination_city) == 'local' and access_enabled()
                    and (provider_status or {}).get('allow_access_combinations')):
                base = next((r for r in formatted_routes if not r.get('includes_railway')), None)
                if base:
                    def access_query(start, end):
                        import urllib.parse
                        query = 'https://restapi.amap.com/v4/direction/bicycling?' + urllib.parse.urlencode(
                            {'key': api_key, 'origin': start, 'destination': end})
                        try:
                            response = self._read_json(query, attempts=1)
                            paths = (response.get('data') or {}).get('paths') or []
                            if str(response.get('errcode')) != '0' or not paths:
                                return None
                            p = paths[0]
                            dist = provider_distance_km(p.get('distance'))
                            dur = self._provider_duration_minutes(p.get('duration'))
                            if dist is None or dur is None:return None
                            geometry = [s['polyline'] for s in p.get('steps',[]) if isinstance(s.get('polyline'),str) and s['polyline']]
                            return {'distance_km': dist, 'route_distance_raw_km': dist, 'duration_min': dur,
                                    'query_origin': start, 'query_destination': end,
                                    'geometry_segments': geometry,
                                    'steps': [s['instruction'] for s in p.get('steps',[]) if isinstance(s.get('instruction'),str)]}
                        except RUN_STOP_ERRORS:
                            raise
                        except Exception as error:
                            _logger.warning('Access cycling unavailable: %s', type(error).__name__)
                            return None
                    all_routes.extend(build_access_options(base, access_query))

            navigation_modes = {"自驾": "car", "公交+地铁": "bus", "公交": "bus",
                                "地铁": "bus", "公共交通（含铁路）": "bus", "骑行": "ride", "步行": "walk"}
            for item in all_routes:
                nav = {
                    "from": f"{origin_coord},{origin}", "to": f"{dest_coord},{destination}",
                    "mode": navigation_modes.get(item.get("type"), "car"),
                    "policy": "1", "src": "green-agent", "coordinate": "gaode",
                    "callnative": "1",
                }
                item["navigation_url"] = "https://uri.amap.com/navigation?" + urllib.parse.urlencode(nav)

            # P6.S.24: 在 response 顶层附上 origin/dest 坐标,供前端 Leaflet marker 用
            def _coord_to_latlng(coord_str):
                """高德坐标 'lng,lat' → {lat, lng}"""
                if not coord_str or "," not in coord_str:
                    return None
                try:
                    lng, lat = coord_str.split(",", 1)
                    return {"lat": float(lat), "lng": float(lng)}
                except (ValueError, TypeError):
                    return None

            return {
                "origin": origin,
                "destination": destination,
                "origin_city": origin_city,
                "destination_city": destination_city,
                "origin_coord": _coord_to_latlng(origin_coord),
                "destination_coord": _coord_to_latlng(dest_coord),
                "routes": all_routes,
            }

        except RUN_STOP_ERRORS:
            raise
        except Exception as e:
            # P6.S.26 fix: 用结构化 logger 替代 print,带 trace_id + 上下文
            # (原 print 无 trace_id 串不到 LLM 调用,排查极困难)
            _logger.error(
                "TravelPlanning 出行规划失败 origin=%r destination=%r api_key_configured=%s error=%s: %s",
                origin, destination, bool(api_key), type(e).__name__, e,
                exc_info=True,
            )
            return None

    def _gaode_geocode(
        self, address: str, api_key: str, city: Optional[str] = None,
        *, details: bool = False, provider_status: Optional[Dict] = None,
    ):
        """Resolve coordinates and optional endpoint city evidence per call (with thread-safe TTL cache)."""
        cache_lock = self._get_cache_lock()
        g_key = (str(address or "").strip(), str(city or "").strip())
        now = time.time()
        with cache_lock:
            g_cache = getattr(self, "_geocode_ttl_cache", None)
            if g_cache is None:
                g_cache = {}
                self._geocode_ttl_cache = g_cache
            g_hit = g_cache.get(g_key)
            if g_hit is not None:
                expires_at, cached_details = g_hit
                if now < expires_at:
                    return dict(cached_details) if details else cached_details["location"]
                g_cache.pop(g_key, None)

        try:
            import urllib.request

            url = "https://restapi.amap.com/v3/geocode/geo"
            params = {"key": api_key, "address": address}
            if city:
                params["city"] = city
            url += "?" + urllib.parse.urlencode(params)

            data = self._read_json(url)

            if data.get("status") == "1" and data.get("geocodes"):
                place = data["geocodes"][0]
                if not self._valid_route_coord(place.get("location")):
                    _logger.warning("TravelPlanning geocode returned an invalid coordinate")
                    return None
                resolved_details = {
                    key: place[key]
                    for key in ("location", "city", "citycode", "adcode", "formatted_address", "level")
                    if isinstance(place.get(key), str) and place[key]
                }
                with cache_lock:
                    if len(g_cache) >= 256:
                        g_cache.pop(next(iter(g_cache)))
                    g_cache[g_key] = (time.time() + 3600.0, resolved_details)
                if details:
                    return dict(resolved_details)
                return place["location"]
            # P6.S.26 fix: 高德明确返 status=0 时也记 warning(配额/拼写错误)
            info = data.get("info", "")
            # Provider status stays within this call, including retry results.
            self._record_rate_limit(data, provider_status)
            _logger.warning(
                "TravelPlanning geocode status!=1 address=%r city=%r response_status=%s info=%s",
                address, city, data.get("status"), info,
            )
        except RUN_STOP_ERRORS:
            raise
        except Exception as e:
            # P6.S.26 fix: 结构化日志替代静默 pass
            _logger.warning(
                "TravelPlanning geocode exception address=%r city=%r error=%s: %s",
                address, city, type(e).__name__, e,
            )
        return None

    @staticmethod
    def _valid_route_coord(value):
        try:
            lng, lat = (float(v) for v in value.split(","))
            return math.isfinite(lng) and math.isfinite(lat) and -180 <= lng <= 180 and -90 <= lat <= 90
        except (AttributeError, TypeError, ValueError):
            return False

    @staticmethod
    def _provider_duration_minutes(value):
        if value is None or isinstance(value, bool):
            return None
        try:
            seconds = float(value)
            return round(seconds / 60, 1) if math.isfinite(seconds) and seconds >= 0 else None
        except (TypeError, ValueError, OverflowError):
            return None

    @staticmethod
    def _normalise_transit_segments(value):
        if value is None:
            return []
        if not isinstance(value, list):
            return None
        segments = []
        for raw in value:
            if not isinstance(raw, dict):
                return None
            segment = dict(raw)
            for key in ("walking", "bus", "metro", "railway", "taxi"):
                part = segment.get(key) if has_transport_activity(segment.get(key)) else {}
                if not isinstance(part, dict):
                    return None
                segment[key] = part
                for nested in ("steps", "buslines"):
                    if nested in part and (not isinstance(part[nested], list)
                            or any(not isinstance(item, dict) for item in part[nested])):
                        return None
            segments.append(segment)
        return segments

    def _gaode_simple_route(self, endpoint, origin, destination, api_key,
                            route_type, params=None, provider_status=None):
        """Read a walking/driving path directly from Amap; never infer it from another mode."""
        try:
            import urllib.request
            query = {"key": api_key, "origin": origin, "destination": destination}
            query.update(params or {})
            payload = self._read_json(endpoint + "?" + urllib.parse.urlencode(query))
            if payload.get("status") != "1":
                self._record_rate_limit(payload, provider_status)
                return None
            path = ((payload.get("route") or {}).get("paths") or [None])[0]
            if not path:
                return None
            steps = path.get("steps") or []
            activity_distance = provider_distance_km(path.get("distance"))
            duration = self._provider_duration_minutes(path.get("duration"))
            if activity_distance is None or duration is None:
                return None
            distance = round(activity_distance, 1)
            return {
                "type": route_type, "line": "全程" + route_type,
                "distance_km": distance,
                "route_distance_raw_km": activity_distance,
                "duration_min": duration,
                **assess_route_carbon(route_type, activity_distance),
                "cost_yuan": None,
                "polyline": ";".join(s.get("polyline", "") for s in steps if s.get("polyline")),
                "geometry_segments": [s["polyline"] for s in steps if s.get("polyline")],
                "steps": [s.get("instruction") for s in steps if s.get("instruction")],
                "route_source": "高德" + route_type + "路径规划 API",
                "cost_note": "未取得可核验费用，不展示估算金额",
            }
        except RUN_STOP_ERRORS:
            raise
        except Exception as exc:
            _logger.warning("TravelPlanning %s route unavailable: %s", route_type, exc)
            return None

    @staticmethod
    def _read_json(url: str, attempts: int = 2) -> Dict:
        """Read provider JSON with bounded retries; never substitute local data."""
        import urllib.request
        from utils.amap_http import urlopen as amap_urlopen

        last_error = None
        insecure = os.environ.get("INSECURE_SKIP_VERIFY", "").lower() in {"1", "true", "yes"}
        context = ssl._create_unverified_context() if insecure else None
        for attempt in range(attempts):
            try:
                request = urllib.request.Request(url, headers={"User-Agent": "green-agent/1.0"})
                kwargs = {}
                if context is not None:
                    kwargs["context"] = context
                with provider_attempt(8) as timeout:
                    with amap_urlopen(request, timeout=timeout, **kwargs) as response:
                        return json.loads(response.read().decode("utf-8"))
            except RUN_STOP_ERRORS:
                raise
            except Exception as exc:
                last_error = exc
                if attempt + 1 < attempts:
                    provider_pause(0.2 * (attempt + 1))
        raise last_error or OSError("provider request failed")

    def _fetch_weather_at(self, coord: Optional[Dict], city: str) -> Optional[Dict]:
        """Use the resolved origin coordinate, avoiding a second ambiguous city lookup."""
        if not coord:
            return self._fetch_weather(city)
        cache_lock = self._get_cache_lock()
        _w_key = (round(float(coord["lat"]), 2), round(float(coord["lng"]), 2))
        with cache_lock:
            _w_cache = getattr(self, "_weather_ttl_cache", None)
            if _w_cache is None:
                _w_cache = {}
                self._weather_ttl_cache = _w_cache
            _w_hit = _w_cache.get(_w_key)
            if _w_hit and (time.time() - _w_hit[0]) <= 600.0:
                return dict(_w_hit[1], city=city, coordinate=coord)
        try:
            import urllib.request
            url = ("https://api.open-meteo.com/v1/forecast?latitude=" +
                   urllib.parse.quote(str(coord["lat"])) + "&longitude=" +
                   urllib.parse.quote(str(coord["lng"])) + "&current_weather=true")
            with provider_attempt(5) as timeout:
                with urllib.request.urlopen(url, timeout=timeout) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
            cw = data.get("current_weather") or {}
            from utils.web_search import WebSearcher
            code = cw.get("weathercode", 0)
            _w_val = {"city": city, "temp_c": cw.get("temperature"),
                      "wind_kmh": cw.get("windspeed"), "weathercode": code,
                      "description": WebSearcher._WEATHER_CODE_CN.get(code, f"代码{code}"),
                      "source": "Open-Meteo current weather", "coordinate": coord}
        except RUN_STOP_ERRORS:
            raise
        except Exception:
            _w_val = {"city": city, "coordinate": coord, "description": "当前气象数据暂缺"}
        self._add_outdoor_evidence(_w_val, *_w_key)
        if "weathercode" not in _w_val and "outdoor" not in _w_val:
            return None
        with cache_lock:
            if len(_w_cache) >= 128:
                _w_cache.pop(next(iter(_w_cache)))
            if "weathercode" in _w_val:
                _w_cache[_w_key] = (time.time(), _w_val)
        return _w_val

    @staticmethod
    def _add_outdoor_evidence(weather, lat, lon):
        # Only enable with the configured service. Charge each upstream call to the current run.
        from agent.tools import get_registry
        if get_registry().exists("mcp_outdoor_conditions"):
            from agent.travel.outdoor import conditions
            evidence = conditions(lat, lon, attempt=provider_attempt)
            weather["outdoor"] = evidence
            if evidence["restriction"]:
                weather.update(cycling_ok=False, walking_ok=False, note=evidence["restriction"])

    def _fetch_weather(self, city: str) -> Optional[Dict]:
        """获取天气(失败返回 None,不阻塞推荐)"""
        try:
            from utils.web_search import WebSearcher

            ws = WebSearcher()
            # 直接拿原始字段而非格式化字符串(用 Open-Meteo 的两步调用)
            import urllib.request
            import urllib.parse
            import json as _json

            geo_url = f"https://geocoding-api.open-meteo.com/v1/search?name={urllib.parse.quote(city)}&count=1&language=zh"
            req = urllib.request.Request(geo_url, headers=ws.session_headers)
            with provider_attempt(5) as timeout:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    geo = _json.loads(resp.read().decode("utf-8"))
            results = geo.get("results") or []
            if not results:
                return None
            lat, lon = results[0]["latitude"], results[0]["longitude"]
            w_url = f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}&current_weather=true"
            req2 = urllib.request.Request(w_url, headers=ws.session_headers)
            with provider_attempt(5) as timeout:
                with urllib.request.urlopen(req2, timeout=timeout) as resp2:
                    data = _json.loads(resp2.read().decode("utf-8"))
            cw = data.get("current_weather") or {}
            code = cw.get("weathercode", 0)
            weather = {
                "city": city,
                "temp_c": cw.get("temperature"),
                "wind_kmh": cw.get("windspeed"),
                "weathercode": code,
                "description": ws._WEATHER_CODE_CN.get(code, f"代码{code}"),
            }
            self._add_outdoor_evidence(weather, lat, lon)
            return weather
        except RUN_STOP_ERRORS:
            raise
        except Exception:
            return None

    def _weather_penalty(self, route_type: str, weather: Optional[Dict]) -> tuple:
        """计算天气对路线的不适程度 (penalty 0-1, reason 字符串).
        仅对露天模式(骑行/步行)生效;公交/自驾/地铁不受天气影响."""
        if not weather or route_type not in ("骑行", "步行"):
            return 0.0, ""

        from agent.travel.outdoor import restriction
        reason = restriction(weather.get("outdoor"))
        if reason:
            return 1.0, reason

        reasons = []
        penalty = 0.0

        code = weather.get("weathercode", 0)
        desc = weather.get("description", "")
        # WMO 降水细分: 轻降水可骑(提示),中重度过滤
        if code in (51, 53, 56):  # 毛毛雨/轻冻雨
            penalty += 0.35
            reasons.append(f"轻度降水({desc})")
        elif code in (55, 61, 80):  # 浓密毛毛雨/小雨/小阵雨
            penalty += 0.5
            reasons.append(desc)
        elif code in (57, 63, 65, 66, 67, 81, 82):  # 中重度雨/冻雨/阵雨
            penalty += 0.7
            reasons.append(desc)
        elif 71 <= code <= 77 or 85 <= code <= 86:  # 降雪
            penalty += 0.7
            reasons.append(desc)
        elif 95 <= code <= 99:  # 雷暴
            penalty += 0.9
            reasons.append(desc)
        elif code in (45, 48):  # 雾
            penalty += 0.3
            reasons.append("雾天能见度低")

        wind = weather.get("wind_kmh") or 0
        if wind >= 40:
            penalty += 0.3
            reasons.append(f"大风{wind}km/h")
        elif wind >= 25:
            penalty += 0.15
            reasons.append(f"风力较大{wind}km/h")

        temp = weather.get("temp_c")
        if temp is not None:
            if temp >= 35:
                penalty += 0.25
                reasons.append(f"高温{temp}°C")
            elif temp <= 0:
                penalty += 0.2
                reasons.append(f"低温{temp}°C")

        return min(penalty, 1.0), "、".join(reasons)

    def _recommend_route(
        self, routes: List[Dict], weather: Optional[Dict] = None, weights: Optional[Dict] = None
    ) -> Dict:
        """多因素评分: 碳排 + 费用 + 时长 + 天气适宜度.
        每个因素归一化到 [0,1](越大越好),加权求和;
        天气扣分仅对骑行/步行生效."""
        if not routes:
            return {}
        weights = weights or {"carbon": 0.4, "cost": 0.2, "duration": 0.2, "weather": 0.2}

        known_carbons = [float(r["carbon_kg"]) for r in routes
                         if r.get("carbon_kg") is not None]
        max_carbon = max(known_carbons) if known_carbons else 1.0
        max_carbon = max_carbon or 1.0
        known_costs = [float(r["cost_yuan"]) for r in routes if r.get("cost_yuan") is not None]
        # All known fares may legitimately be zero (walking/cycling).  Keep the
        # denominator non-zero while preserving a perfect score for those modes.
        max_cost = max(known_costs) if known_costs else 1.0
        max_cost = max_cost or 1.0
        max_dur = max((r.get("duration_min") or 0) for r in routes) or 1.0

        for r in routes:
            carbon_score = (None if r.get("carbon_kg") is None else
                            1.0 - float(r["carbon_kg"]) / max_carbon)
            # Unknown fare is neutral. It must not beat a known route as if it were free.
            cost_score = (0.5 if r.get("cost_yuan") is None else
                          1.0 - float(r["cost_yuan"]) / max_cost)
            dur_score = 1.0 - (r.get("duration_min") or 0) / max_dur
            penalty, reason = self._weather_penalty(r.get("type", ""), weather)
            weather_score = 1.0 - penalty

            dimension_scores = {
                "carbon": carbon_score,
                "cost": cost_score,
                "duration": dur_score,
                "weather": weather_score,
            }
            available_weight = sum(
                float(weights.get(name, 0)) for name, score in dimension_scores.items()
                if score is not None
            ) or 1.0
            effective_weights = {
                name: (round(float(weights.get(name, 0)) / available_weight, 4)
                       if score is not None else 0.0)
                for name, score in dimension_scores.items()
            }
            total = sum(
                float(score) * effective_weights[name]
                for name, score in dimension_scores.items() if score is not None
            )
            # 打磨: 长途骑行降分(>8km 别推荐全程骑),首末段步行过长(<1km)也降分(建议骑行接驳)
            rtype = r.get("type", "")
            dist = r.get("distance_km", 0) or 0
            line = r.get("line", "") or ""
            if rtype == "骑行" and dist > 8:
                total *= 0.6
                r["_hint"] = f"全程骑行{dist:.0f}km较远,体力要求高"
            if rtype in ("公交+地铁", "公交", "地铁"):
                import re as _re
                m_walk = _re.search(r"步行(\d+(?:\.\d+)?)米", line)
                if m_walk and float(m_walk.group(1)) > 1000:
                    total *= 0.75
                    r["_hint"] = f"首末段步行{float(m_walk.group(1))/1000:.1f}km较长,可考虑共享单车接驳"
            r["score"] = round(total, 3)
            r["score_breakdown"] = {
                "carbon": None if carbon_score is None else round(carbon_score, 2),
                "cost": round(cost_score, 2),
                "duration": round(dur_score, 2),
                "weather": round(weather_score, 2),
            }
            r["effective_weights"] = effective_weights
            r["score_note"] = (
                "仅使用有数据的维度并重新归一化权重；未知值未按零处理"
            )
            if reason:
                r["weather_note"] = reason
            else:
                r.pop("weather_note", None)
            # 严重不良天气(penalty>0.5)硬过滤露天模式,避免推荐危险出行
            r["_disqualified"] = penalty > 0.5 or r.get('recommendation_eligible') is False

        candidates = [r for r in routes if not r.get("_disqualified")]
        best = max(candidates, key=lambda x: x.get("score", 0), default={})
        # 清理临时标记
        for r in routes:
            r.pop("_disqualified", None)
        return best


# ============ D. 报告导出工具 ============


class ReportExportTool(BaseTool):
    @property
    def name(self):
        return "report_export"

    @property
    def description(self):
        return "导出用户已记录的低碳活动与碳估算报告，分别展示CO2/CO2e、实际/避免排放及依据。"

    @property
    def parameters(self):
        return [{"name": "user_id", "type": "string", "required": True, "description": "当前会话用户"},
                {"name": "period", "type": "string", "required": False, "default": "month",
                 "description": "week/month/year"},
                {"name": "include_achievements", "type": "boolean", "required": False, "default": True,
                 "description": "兼容参数；报告不将积分当减排量"}]

    def execute(self, **kwargs):
        started = time.time()
        user_id = kwargs.get("user_id", "")
        if not user_id:
            return ToolResult(success=False, error="user_id不能为空")
        period = kwargs.get("period", "month")
        days = {"week": 7, "month": 30, "year": 365}.get(period, 30)
        try:
            from user_profile.persistence import get_behavior_persistence
            from paths import REPORTS_DIR
            import hashlib
            report = get_behavior_persistence().get_carbon_report(user_id, days)
            md = self._build_markdown(user_id, f"近{days}天", report)
            REPORTS_DIR.mkdir(parents=True, exist_ok=True)
            identity = hashlib.sha256(user_id.encode("utf-8")).hexdigest()[:16]
            filename = f"低碳报告_{identity}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
            filepath = REPORTS_DIR / filename
            filepath.write_text(md, encoding="utf-8")
            return ToolResult(success=True, data={
                "user_id": user_id, "period": f"近{days}天", "filename": filename,
                "filepath": str(filepath), "content_preview": md[:500], "summary": report,
            }, execution_time=time.time()-started)
        except Exception as exc:
            return ToolResult(success=False, error=f"报告生成失败: {exc}", execution_time=time.time()-started)

    @staticmethod
    def _build_markdown(user_id, period_label, report):
        def format_amount(amount, gas):
            return "未量化 / 无相应记录" if amount is None else f"{amount:.3f} kg{gas}"

        lines = ["# 绿色低碳活动报告", "", f"统计周期：{period_label}",
                 f"生成时间：{datetime.now().isoformat(timespec='minutes')}", "",
                 "这是已记录活动的估算汇总，未覆盖全部生活足迹。", "",
                 "## 碳估算", ""]
        for gas in ("CO2", "CO2e"):
            actual = report.get("actual_emission_kg", {}).get(gas)
            avoided = report.get("avoided_emission_kg", {}).get(gas)
            lines.extend([f"- 已记录实际排放（{gas}）：{format_amount(actual, gas)}",
                          f"- 相对明确基线的避免排放（{gas}）：{format_amount(avoided, gas)}"])
        for boundary, totals in report.get("boundary_breakdown", {}).items():
            lines.extend(["", f"### 核算边界：{boundary}", ""])
            for kind, label in (("actual_emission", "实际排放"), ("avoided_emission", "避免排放")):
                for gas, amount in totals.get(kind, {}).items():
                    if amount is not None:
                        lines.append(f"- {label}：{format_amount(amount, gas)}")
        if report.get("mixed_boundaries"):
            lines.extend(["", "同一气体包含不同核算边界时，主合计留空，请查看各边界明细。"])
        if report.get("planned_boundary_breakdown"):
            lines.extend(["", "## 计划估算（未计入完成量）", ""])
            for boundary, totals in report["planned_boundary_breakdown"].items():
                for kind, values in totals.items():
                    for gas, amount in values.items():
                        if amount is not None:
                            lines.append(f"- {boundary} / {kind}：{format_amount(amount, gas)}")
        lines.extend(["", "各气体及系统边界分开统计；避免排放不抵扣实际排放。",
                      "行为积分用于参与激励，以上估算不代表已核证碳信用。", "",
                      f"未量化活动：{report.get('unquantified_count', 0)} 条",
                      f"历史口径不明：{report.get('legacy_count', 0)} 条（保留原值，未纳入新核算）",
                      "", "## 记录与依据", ""])
        for entry in report.get("entries", []):
            lines.append(f"- {entry.get('category', '')}：{entry.get('status', '')}，"
                         f"{entry.get('record_kind', '')}，{entry.get('gas', '')}，"
                         f"{entry.get('boundary', '')}")
            metadata = entry.get("metadata") or {}
            result = metadata.get("result") or metadata.get("quantification") or metadata
            factor = result.get("factor") or {} if isinstance(result, dict) else {}
            if isinstance(factor, dict) and factor.get("source_url"):
                lines.append(f"  - 因子依据：{factor['source_url']}；数据年：{factor.get('reporting_year', '')}")
        return "\n".join(lines) + "\n"
