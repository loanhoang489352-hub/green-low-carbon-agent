"""
系统路由: 健康检查、根路径、metrics
P5-E: /api/health 真探活,新增 /api/ready
"""

import os
from pathlib import Path
from urllib.parse import urlparse, parse_qs


def register_system_routes(registry) -> None:
    """注册系统相关路由"""

    from server.errors import APIError, HealthStatus

    def health(handler):
        """
        GET /api/health - 真探活(P5-E)

        查 accounts.db / user_profiles.db / vector store / scheduler / metrics / 磁盘
        整体 status: ok / degraded / down
        HTTP 状态: 200(ok/degraded) 或 503(down)
        """
        from server.health import health_probe

        payload = health_probe()
        http_status = 200 if payload["status"] != HealthStatus.DOWN else 503
        handler.send_json(
            {
                "ok": payload["status"] != HealthStatus.DOWN,
                "service": "绿色低碳智能体",
                "version": "2.0",
                "langgraph": os.environ.get("USE_LANGGRAPH", "false") == "true",
                "health": payload,
            },
            status=http_status,
        )

    def ready(handler):
        """
        GET /api/ready - K8s readiness probe(P5-E)

        只查 accounts.db,确认服务能接流量
        """
        from server.health import readiness_probe

        payload = readiness_probe()
        payload["scope"] = "accounts_database_reachable"
        payload["capabilities_url"] = "/api/agent/capabilities"
        handler.send_json(payload, status=200 if payload["ready"] else 503)

    def agent_capabilities(handler):
        from server.capability_probe import local_capability_probe

        handler.send_json(local_capability_probe())

    def agent_caretaker_status(handler):
        from observability.agent_caretaker import AgentCaretaker

        status = AgentCaretaker().status()
        handler.send_json({"ok": status["coverage"] == "complete", "caretaker": status})

    def metrics(handler):
        """
        GET /api/metrics - LLM 调用指标 (P5-B) + Query Cache 指标 (P6.C)

        返回:
        - LLM 聚合:total_calls / error_rate / avg/P50/P95/P99 latency / total_tokens
        - 按 provider 分组
        - history_size (历史保留数)
        - query_cache: hits / misses / sets / invalidations / hit_rate / size / ttl_seconds
        """
        from observability import get_metrics_collector

        summary = get_metrics_collector().summary()
        # P6.C: 加 query_cache 指标
        try:
            from agent.cache import get_query_cache

            summary["query_cache"] = get_query_cache().stats()
        except Exception as e:
            summary["query_cache"] = {"error": str(e)}
        handler.send_json(
            {
                "ok": True,
                "service": "绿色低碳智能体",
                "metrics": summary,
            }
        )

    def index(handler):
        html_path = Path(__file__).resolve().parent.parent.parent / "web" / "index.html"
        if not html_path.exists():
            html_path = handler.project_root / "web" / "index.html"
        if html_path.exists():
            from server.startup_assets import serve_index
            serve_index(handler, html_path)
        else:
            raise APIError("NOT_FOUND", "HTML file not found")

    def i18n_js(handler):
        """P6.L: 提供 web/i18n.js 静态文件(浏览器加载用)"""
        js_path = Path(__file__).resolve().parent.parent.parent / "web" / "i18n.js"
        if not js_path.exists():
            js_path = handler.project_root / "web" / "i18n.js"
        if js_path.exists():
            content = js_path.read_text(encoding="utf-8")
            handler.send_response(200)
            handler.send_header("Content-type", "application/javascript; charset=utf-8")
            handler.send_header("Cache-Control", "public, max-age=3600")
            handler.end_headers()
            handler.wfile.write(content.encode("utf-8"))
        else:
            raise APIError("NOT_FOUND", "i18n.js not found")

    def travel_map_js(handler):
        """Bug14: 提供 web/travel-map.js 静态文件(出行地图模块)

        之前前端 script 引用 404,导致 renderTravelMap 永远不加载 → 地图空白
        这里加上服务端路由,显式设 Cache-Control: no-cache 防止浏览器缓存旧版
        """
        js_path = Path(__file__).resolve().parent.parent.parent / "web" / "travel-map.js"
        if not js_path.exists():
            js_path = handler.project_root / "web" / "travel-map.js"
        if js_path.exists():
            content = js_path.read_text(encoding="utf-8")
            handler.send_response(200)
            handler.send_header("Content-type", "application/javascript; charset=utf-8")
            # Bug14: 强制不缓存,确保用户拿到最新版
            handler.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
            handler.send_header("Pragma", "no-cache")
            handler.send_header("Expires", "0")
            handler.end_headers()
            handler.wfile.write(content.encode("utf-8"))
        else:
            raise APIError("NOT_FOUND", "travel-map.js not found")

    def beta_asset(handler):
        """Serve the fixed UI assets; never resolve a caller-supplied filesystem path."""
        assets = {
            "/agent-avatar.jpg": ("agent-avatar.jpg", "image/jpeg"),
            "/eco-companion-v1.png": ("eco-companion-v1.png", "image/png"),
            "/beta-features.js": ("beta-features.js", "application/javascript; charset=utf-8"),
            "/beta-features.css": ("beta-features.css", "text/css; charset=utf-8"),
            "/trip-choice.css": ("trip-choice.css", "text/css; charset=utf-8"),
            "/chat-experience.css": ("chat-experience.css", "text/css; charset=utf-8"),
            "/visual-system.css": ("visual-system.css", "text/css; charset=utf-8"),
            "/turn-guide.css": ("turn-guide.css", "text/css; charset=utf-8"),
            "/turn-guide.js": ("turn-guide.js", "application/javascript; charset=utf-8"),
            "/codex-ui.css": ("codex-ui.css", "text/css; charset=utf-8"),
            "/skill-market-v2.css": ("skill-market-v2.css", "text/css; charset=utf-8"),
            "/chat-composer-v2.css": ("chat-composer-v2.css", "text/css; charset=utf-8"),
            "/chat-composer-v2.js": ("chat-composer-v2.js", "application/javascript; charset=utf-8"),
            "/codex-stream.js": ("codex-stream.js", "application/javascript; charset=utf-8"),
            "/utility-mixer.js": ("utility-mixer.js", "application/javascript; charset=utf-8"),
            "/theory-showcase.js": ("theory-showcase.js", "application/javascript; charset=utf-8"),
            "/chat-notes.js": ("chat-notes.js", "application/javascript; charset=utf-8"),
            "/chat-commands.js": ("chat-commands.js", "application/javascript; charset=utf-8"),
            "/memory-continuity.js": ("memory-continuity.js", "application/javascript; charset=utf-8"),
            "/stream-client.js": ("stream-client.js", "application/javascript; charset=utf-8"),
            "/company-panel.js": ("company-panel.js", "application/javascript; charset=utf-8"),
            "/company-panel.css": ("company-panel.css", "text/css; charset=utf-8"),
            "/skills.js": ("skills.js", "application/javascript; charset=utf-8"),
            "/behavior.js": ("behavior.js", "application/javascript; charset=utf-8"),
            "/behavior.html": ("behavior.html", "text/html; charset=utf-8"),
            "/pm-theory-ux.js": ("pm-theory-ux.js", "application/javascript; charset=utf-8"),
            "/pack-tree.css": ("pack-tree.css", "text/css; charset=utf-8"),
            "/pack-tree.js": ("pack-tree.js", "application/javascript; charset=utf-8"),
            "/amap-init-worker.js": ("amap-init-worker.js", "application/javascript; charset=utf-8"),
            "/travel-report.js": ("travel-report.js", "application/javascript; charset=utf-8"),
            "/profile-wiki.js": ("profile-wiki.js", "application/javascript; charset=utf-8"),
            "/energy-card.js": ("energy-card.js", "application/javascript; charset=utf-8"),
            "/energy-report.js": ("energy-report.js", "application/javascript; charset=utf-8"),
            "/joint-water.js": ("joint-water.js", "application/javascript; charset=utf-8"),
            "/profile-graph.js": ("profile-graph.js", "application/javascript; charset=utf-8"),
            "/profile-wiki.css": ("profile-wiki.css", "text/css; charset=utf-8"),
            "/pet-companion.js": ("pet-companion.js", "application/javascript; charset=utf-8"),
            "/pet-companion.css": ("pet-companion.css", "text/css; charset=utf-8"),
        }
        filename, content_type = assets[urlparse(handler.path).path]
        asset = (handler.project_root / "skills" / "low-carbon-travel" / "assets" / "report.js"
                 if filename == "travel-report.js" else handler.project_root / "web" / filename)
        if not asset.is_file():
            raise APIError("NOT_FOUND", "UI asset unavailable")
        content = asset.read_bytes()
        handler.send_response(200)
        handler.send_header("Content-Type", content_type)
        handler.send_header("Content-Length", str(len(content)))
        handler.send_header("Cache-Control", "no-cache")
        handler.end_headers()
        handler.wfile.write(content)

    def energy_page(handler):
        """P12: 提供 web/energy.html —— 家庭节能规划仪表盘(用户可直接在浏览器打开)"""
        html_path = (
            Path(__file__).resolve().parent.parent.parent / "web" / "energy.html"
        )
        if not html_path.exists():
            html_path = handler.project_root / "web" / "energy.html"
        if html_path.exists():
            content = html_path.read_text(encoding="utf-8")
            handler.send_response(200)
            handler.send_header("Content-type", "text/html; charset=utf-8")
            handler.end_headers()
            handler.wfile.write(content.encode("utf-8"))
        else:
            raise APIError("NOT_FOUND", "energy.html not found")

    def knowledge_stats(handler):
        agent = handler.agent
        stats = agent.get_knowledge_stats()
        try:
            import json
            from paths import DATA_DIR

            audit_path = DATA_DIR / "knowledge_provenance_audit.json"
            if audit_path.exists():
                audit = json.loads(audit_path.read_text(encoding="utf-8"))
                stats["governance"] = {
                    "documents": audit.get("documents", 0),
                    "fully_traceable": audit.get("fully_traceable", 0),
                    "traceability_rate": audit.get("traceability_rate", 0),
                    "authority_tiers": audit.get("authority_tiers", {}),
                    "evidence_grades": audit.get("evidence_grades", {}),
                    "audit_report": "data/knowledge_provenance_audit.json",
                }
        except (OSError, ValueError, TypeError):
            pass
        handler.send_json(stats)

    def rag_stats(handler):
        agent = handler.agent
        handler.send_json(
            {
                "rag_enabled": getattr(agent, "rag_enabled", False),
                "engine": "ok" if getattr(agent, "rag_engine", None) else "not_initialized",
            }
        )

    def rag_status(handler):
        """P5-H.C: 查 RAG 异步重建进度

        响应字段:
        - state: idle / running / done / error
        - progress: 0-100
        - total: 已索引文档块数(done 时)
        - message: 当前阶段描述或错误信息
        - started_at: 任务开始时间(若有)
        """
        try:
            from rag.rag_engine import get_rag_engine

            engine = get_rag_engine()
            if engine is None or not getattr(engine, "_initialized", False):
                handler.send_json(
                    {
                        "state": "idle",
                        "progress": 0,
                        "total": 0,
                        "message": "rag engine not initialized",
                    }
                )
                return
            handler.send_json(engine.get_rebuild_status())
        except Exception as e:
            # P5-E: 不向客户端泄漏原始异常,只返统一错误码,详细原因落日志
            import logging

            logging.getLogger(__name__).exception("rag_status failed: %s", e)
            from server.errors import APIError

            ae = APIError("INTERNAL", "RAG 状态查询失败")
            handler.send_json(ae.to_dict(), status=ae.status)

    def tools_skills_status(handler):
        """P6.S.15: 列出所有已注册的 tools + skills(用于调试和验证)

        响应:
        - tools: [{name, description, category, tags}, ...]
        - skills: [{name, description, category, tools: [...]}, ...]
        """
        import logging

        try:
            from agent.tools import get_registry as get_tool_registry
            from agent.skills import get_skill_executor

            tool_reg = get_tool_registry()
            tools_list = []
            for name in tool_reg.list_all():
                meta = tool_reg.get_metadata(name)
                tools_list.append(
                    {
                        "name": name,
                        "description": meta.description if meta else "",
                        "category": meta.category if meta else "",
                        "tags": meta.tags if meta else [],
                    }
                )
            skill_exec = get_skill_executor()
            skills_list = []
            for name in skill_exec.list_all():
                skill = skill_exec.get(name)  # P6.S.15: SkillExecutor.get() not get_skill
                if skill:
                    skills_list.append(
                        {
                            "name": name,
                            "description": getattr(skill, "description", ""),
                            "category": getattr(skill, "category", ""),
                            "tools": [t.name for t in skill.tools],
                        }
                    )
                else:
                    skills_list.append({"name": name})
            handler.send_json(
                {
                    "tools_count": len(tools_list),
                    "skills_count": len(skills_list),
                    "tools": tools_list,
                    "skills": skills_list,
                }
            )
        except Exception as e:
            # P5-E: 不向客户端泄漏原始异常,只返统一错误码,详细原因落日志
            logging.getLogger(__name__).exception("tools_skills_status failed: %s", e)
            from server.errors import APIError

            ae = APIError("INTERNAL", "工具/技能状态查询失败")
            handler.send_json(ae.to_dict(), status=ae.status)

    def mcp_status(handler):
        """P6.S.16: 列出所有 MCP server 状态 + 它们提供的 tool

        响应:
        - servers: [{name, status, command, tools_count, error}, ...]
        - tools: [{key, server, name, description}, ...]
        """
        try:
            from mcp import get_mcp_registry

            reg = get_mcp_registry()
            handler.send_json(reg.status())
        except Exception as e:
            handler.send_json({"error": str(e), "servers": [], "tools": []}, status=200)

    def geolocate_status(handler):
        """P6.S.22: 调试端点 — 查看当前位置定位结果(3 层 fallback)"""
        try:
            from utils.geolocate import best_location
            from server.identity import resolve_user_id

            # A query parameter is not an identity; anonymous callers use IP
            # lookup, and a verified token may select only its own profile city.
            user_id = resolve_user_id(handler)
            geo = best_location(handler=handler, user_id=user_id)
            handler.send_json({"ok": True, "location": geo.to_dict()})
        except Exception as e:
            handler.send_json({"ok": False, "error": str(e)[:200]}, status=200)

    def geolocate_set_browser(handler, data):
        # The legacy endpoint shares the validated GPS resolver. Coordinates
        # remain request/browser-scoped rather than claiming cross-request storage.
        from .maps import resolve_location
        resolve_location(handler, data)

    def staticmap(handler):
        from .maps import staticmap as serve_staticmap
        serve_staticmap(handler)

    registry.add_route("GET", "/", index, auth_required=False, description="Web 入口")
    registry.add_route("GET", "/index.html", index, auth_required=False, description="Web 入口")
    registry.add_route(
        "GET", "/energy", energy_page, auth_required=False, description="P12: 家庭节能规划仪表盘"
    )
    registry.add_route(
        "GET", "/energy.html", energy_page, auth_required=False, description="P12: 家庭节能规划仪表盘"
    )
    registry.add_route(
        "GET", "/i18n.js", i18n_js, auth_required=False, description="P6.L: i18n 静态 JS"
    )
    registry.add_route(
        "GET", "/travel-map.js", travel_map_js, auth_required=False, description="Bug14: 出行地图 JS 静态文件"
    )
    for asset_path in (
        "/agent-avatar.jpg", "/eco-companion-v1.png",
        "/beta-features.js", "/beta-features.css", "/trip-choice.css", "/chat-experience.css", "/visual-system.css", "/codex-ui.css", "/codex-stream.js", "/utility-mixer.js", "/theory-showcase.js", "/chat-notes.js", "/profile-wiki.js", "/profile-wiki.css", "/profile-graph.js", "/energy-card.js", "/energy-report.js",
        "/pet-companion.js", "/pet-companion.css", "/chat-commands.js", "/joint-water.js",
        "/stream-client.js", "/company-panel.js", "/company-panel.css", "/skills.js", "/skill-market-v2.css", "/chat-composer-v2.css", "/chat-composer-v2.js", "/turn-guide.css", "/turn-guide.js",
        "/behavior.js", "/behavior.html", "/pm-theory-ux.js",
        "/pack-tree.css", "/pack-tree.js",
        "/amap-init-worker.js",
        "/travel-report.js",
        "/memory-continuity.js",
    ):
        registry.add_route("GET", asset_path, beta_asset, auth_required=False, description="智能体界面资源")
    def models_info(handler):
        """Public read-only active LLM model summary (real configured model, never fabricated)."""
        current_model = None
        provider = None
        try:
            from llm.client import get_llm_client
            client = get_llm_client()
            current_model = getattr(client, "model", None) or getattr(client, "model_name", None)
            provider = getattr(client, "provider", None) or type(client).__name__
        except Exception:
            current_model = None
        if not current_model:
            for env_key in ("LLM_MODEL", "OPENAI_MODEL", "DEEPSEEK_MODEL", "MINIMAX_MODEL", "MODEL_NAME"):
                val = (os.getenv(env_key) or "").strip()
                if val:
                    current_model = val
                    break
        handler.send_json({
            "ok": True,
            "current": current_model,
            "default_model": current_model,
            "provider": provider,
            "configured": bool(current_model),
        })

    registry.add_route(
        "GET", "/api/models", models_info, auth_required=False,
        description="公开只读：返回当前真实配置的默认主模型名"
    )
    registry.add_route(
        "GET", "/api/health", health, auth_required=False, description="健康检查(P5-E 真探活)"
    )
    registry.add_route(
        "GET", "/api/ready", ready, auth_required=False, description="K8s readiness probe(P5-E)"
    )
    registry.add_route(
        "GET", "/api/agent/capabilities", agent_capabilities, auth_required=False,
        description="Observed local agent capabilities; no model initialization or external probe"
    )
    registry.add_route(
        "GET", "/api/admin/agent-caretaker", agent_caretaker_status,
        auth_required=True, admin_required=True, description="Agent 管家结构化问题状态",
    )
    registry.add_route(
        "GET", "/api/metrics", metrics, auth_required=False, description="LLM 调用指标(P5-B)"
    )
    registry.add_route(
        "GET",
        "/api/knowledge/stats",
        knowledge_stats,
        auth_required=False,
        description="知识库统计",
    )
    registry.add_route(
        "GET", "/api/rag/stats", rag_stats, auth_required=False, description="RAG 状态"
    )
    registry.add_route(
        "GET",
        "/api/rag/status",
        rag_status,
        auth_required=False,
        description="RAG 异步重建进度(P5-H.C)",
    )
    registry.add_route(
        "GET",
        "/api/tools-skills",
        tools_skills_status,
        auth_required=False,
        description="P6.S.15: 已注册 tools + skills 列表",
    )
    registry.add_route(
        "GET",
        "/api/mcp/status",
        mcp_status,
        auth_required=False,
        description="P6.S.16: MCP server 状态 + tool 列表",
    )
    registry.add_route(
        "GET",
        "/api/geolocate",
        geolocate_status,
        auth_required=False,
        description="P6.S.22: 当前位置定位(3 层 fallback)",
    )
    registry.add_route(
        "GET", "/api/staticmap", staticmap, auth_required=False, description="Bug15: 高德静态地图代理"
    )
    registry.add_route(
        "POST",
        "/api/geolocate",
        geolocate_set_browser,
        auth_required=False,
        description="P6.S.22: 设置浏览器定位",
    )
