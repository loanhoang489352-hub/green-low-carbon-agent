"""Account-scoped Codex/Letta-style Memory & Offload Tools.

1. `read_offload`: Paginated reader for `ContextOffloadStore` (fixes the missing tool
   referenced by `tool_dispatcher.py:664` when tool output exceeds 3000 chars).
2. `memory_search`: Deep cross-session recall over `CognitiveMemoryHub` (episodic,
   semantic, procedural) + read-only 6-month `short_term.db` archive search.
3. `memory_remember`: Explicit user-requested persistent memory write with PII/secret
   redaction, delegation read-only guard, and immediate Tier-0 summary refresh.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from .base import BaseTool, ToolResult


class ReadOffloadTool(BaseTool):
    """Read paginated slices of an offloaded large tool/report artifact."""

    risk: str = "low"

    @property
    def name(self) -> str:
        return "read_offload"

    @property
    def description(self) -> str:
        return (
            "分页读取已外挂存储的超长工具输出或文档片段（artifact_id 来自外挂句柄）。"
            "仅读取当前账号本轮或近期生成的外挂内容，严禁猜测他人 ID。"
        )

    @property
    def parameters(self) -> List[Dict[str, Any]]:
        return [
            {
                "name": "artifact_id",
                "type": "string",
                "description": "外挂句柄中的 artifact_id（如 art_xxxxxxxx）。",
                "required": True,
            },
            {
                "name": "offset",
                "type": "integer",
                "description": "字符起始偏移量（默认 0）。",
                "required": False,
            },
            {
                "name": "limit",
                "type": "integer",
                "description": "本次读取的最大字符数（默认 1500，上限 3000）。",
                "required": False,
            },
            {
                "name": "user_id",
                "type": "string",
                "description": "由系统自动绑定的当前账号 ID。",
                "required": False,
            },
        ]

    def execute(
        self,
        artifact_id: str,
        offset: int = 0,
        limit: int = 1500,
        user_id: Optional[str] = None,
        **_: Any,
    ) -> ToolResult:
        uid = str(user_id or "").strip()
        aid = str(artifact_id or "").strip()
        from memory.archive_search import memory_owner
        if not memory_owner(uid) or not aid:
            return ToolResult(success=False, error="缺少有效的 user_id 或 artifact_id。")
        try:
            from memory.offload_store import get_offload_store

            safe_offset = max(0, int(offset or 0))
            safe_limit = max(200, min(int(limit or 1500), 3000))
            data = get_offload_store().read_slice(
                user_id=uid,
                artifact_id=aid,
                offset=safe_offset,
                limit=safe_limit,
            )
            if not data or data.get("ok") is False:
                return ToolResult(success=False, error=f"未找到属于当前账号的外挂内容 {aid}（可能已过期或无权限）。")
            return ToolResult(success=True, data=data)
        except Exception as exc:
            return ToolResult(success=False, error=f"读取外挂内容失败: {type(exc).__name__}")


class MemorySearchTool(BaseTool):
    """Deep cross-session recall over CoALA long-term memory + 6-month archived chats."""

    risk: str = "low"

    @property
    def name(self) -> str:
        return "memory_search"

    @property
    def description(self) -> str:
        return (
            "跨会话深度检索当前用户的长期记忆（情景决策、长期偏好、已确认事实、反思教训）"
            "及近 6 个月的历史对话归档。当用户问「我之前说过什么」「上次方案怎么定的」"
            "「你还记得我的预算/偏好吗」或需要回忆历史上下文时优先调用。"
        )

    @property
    def parameters(self) -> List[Dict[str, Any]]:
        return [
            {
                "name": "query",
                "type": "string",
                "description": "检索关键词或问题（如「预算」「南京出行」「空调温度」「搬家」）。",
                "required": True,
            },
            {
                "name": "partition",
                "type": "string",
                "description": "分区过滤：all（默认）| episodic | semantic | procedural | archive。",
                "required": False,
            },
            {
                "name": "time_range",
                "type": "string",
                "description": "可选时间范围：7d | 30d | 90d | 180d。",
                "required": False,
            },
            {
                "name": "limit",
                "type": "integer",
                "description": "返回条数上限（默认 5，最大 10）。",
                "required": False,
            },
            {
                "name": "user_id",
                "type": "string",
                "description": "由系统自动绑定的当前账号 ID。",
                "required": False,
            },
        ]

    def execute(
        self,
        query: str,
        partition: str = "all",
        time_range: Optional[str] = None,
        limit: int = 5,
        user_id: Optional[str] = None,
        **_: Any,
    ) -> ToolResult:
        uid = str(user_id or "").strip()
        q = str(query or "").strip()
        if not uid or uid == "anonymous":
            return ToolResult(success=True, data={"items": [], "archive_hits": [], "note": "匿名会话未启用长期跨会话记忆。"})
        if not q:
            return ToolResult(success=False, error="请提供检索 query。")
        try:
            from memory.codex_memory import get_codex_memory_service

            svc = get_codex_memory_service()
            safe_limit = max(1, min(int(limit or 5), 10))
            part = str(partition or "all").strip().lower()
            result = svc.deep_search(
                user_id=uid,
                query=q,
                partition=part,
                time_range=time_range,
                limit=safe_limit,
            )
            return ToolResult(success=True, data=result)
        except Exception as exc:
            return ToolResult(success=False, error=f"记忆检索失败: {type(exc).__name__}")


class MemoryRememberTool(BaseTool):
    """Explicitly store a user-stated preference, life context, or constraint into long-term memory."""

    risk: str = "medium"

    @property
    def name(self) -> str:
        return "memory_remember"

    @property
    def description(self) -> str:
        return (
            "当用户明确说「请记住…」「记一下…」「别忘了…」时，"
            "将其脱敏写入该账号的长期认知记忆，并立即刷新常驻核心记忆摘要。"
            "仅记录用户本人明确陈述的内容，严禁猜测或写入密钥/敏感证件号。"
        )

    @property
    def parameters(self) -> List[Dict[str, Any]]:
        return [
            {
                "name": "fact",
                "type": "string",
                "description": "原样提取本轮用户明确要记住的内容，不能增添或改写。",
                "required": True,
            },
            {
                "name": "category",
                "type": "string",
                "description": "类别：preference（偏好）| constraint（约束）| milestone（事件/计划）| household（家庭情况）| travel（出行偏好）。",
                "required": False,
            },
            {
                "name": "user_id",
                "type": "string",
                "description": "由系统自动绑定的当前账号 ID。",
                "required": False,
            },
        ]

    def execute(
        self,
        fact: str,
        category: str = "preference",
        topic_key: Optional[str] = None,
        user_id: Optional[str] = None,
        _memory_user_message: Optional[str] = None,
        **_: Any,
    ) -> ToolResult:
        uid = str(user_id or "").strip()
        text = str(fact or "").strip()
        if not uid or uid == "anonymous":
            return ToolResult(success=False, error="请登录后再保存跨会话长期记忆。")
        if not text or len(text) < 2:
            return ToolResult(success=False, error="记忆内容不能为空。")
        from memory.codex_memory import can_write_memory, explicit_memory_fact, sanitize_memory_text
        explicit = explicit_memory_fact(_memory_user_message or "")
        if not explicit or explicit.rstrip("。！! ") != sanitize_memory_text(text).rstrip("。！! "):
            return ToolResult(success=False, error="只能记住用户本轮明确要求保存的原文。")
        if not can_write_memory(uid):
            return ToolResult(success=False, error="当前账号只读或授权状态不可用，未保存。")
        try:
            from memory.codex_memory import get_codex_memory_service

            svc = get_codex_memory_service()
            record = svc.remember_explicit(
                user_id=uid,
                fact=explicit,
                category=str(category or "preference"),
                pinned=True,
                source_ref="tool:memory_remember",
            )
            if not record.get("saved"):
                return ToolResult(success=False, error="未保存，内容无效或账号无权写入。")
            return ToolResult(success=True, data=record)
        except Exception as exc:
            return ToolResult(success=False, error=f"记忆写入失败: {type(exc).__name__}")
