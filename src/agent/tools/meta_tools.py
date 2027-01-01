"""Codex-style meta & computation tools for flexible multi-step reasoning.

1. SandboxPythonCalcTool (`sandbox_python_calc`): executes pure-math Python snippets
   inside the hardened OS sandbox (`python -I`, Win32 Job Object / POSIX rlimit,
   no network, AST/static guard) for exact payback, tariff, subsidy & carbon math.
2. DiscoverToolsTool (`discover_tools`): allows the agent mid-loop to discover and
   dynamically unlock registered domain / MCP tools not exposed in the initial
   progressive subset — preventing rigid keyword lock-outs while keeping initial
   prompts lean.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from .base import BaseTool, ToolResult


class SandboxPythonCalcTool(BaseTool):
    """Run deterministic arithmetic & scenario models inside the isolated Python sandbox."""

    risk: str = "low"

    @property
    def name(self) -> str:
        return "sandbox_python_calc"

    @property
    def description(self) -> str:
        return (
            "在隔离 Python 沙箱（无网络、禁用文件与危险模块）中精确执行数值计算与情景建模："
            "如家电换新回本年限、阶梯峰谷电费对比、国补后净成本、多措施叠加碳减排或预算敏感性。"
            "代码里直接读 PAYLOAD 字典（来自 inputs），把结果字典写入 RESULT。"
            "可用标准库：math、statistics、json。"
        )

    @property
    def parameters(self) -> List[Dict[str, Any]]:
        return [
            {
                "name": "code",
                "type": "string",
                "description": "Python 计算代码，读取 PAYLOAD 并给 RESULT 字典赋值（如 RESULT['payback_years'] = round(net_cost / annual_save, 2)）。",
                "required": True,
            },
            {
                "name": "inputs",
                "type": "object",
                "description": "传入沙箱的已知数字/参数字典（作为 PAYLOAD 变量），必须来源于用户原话或已调用工具结果。",
                "required": False,
                "default": {},
            },
            {
                "name": "purpose",
                "type": "string",
                "description": "本次计算的一句话目的说明（用于追踪与展示）。",
                "required": False,
                "default": "低碳数值精算",
            },
        ]

    def execute(self, code: str = "", inputs: Optional[Dict[str, Any]] = None, purpose: str = "低碳数值精算", **kwargs) -> ToolResult:
        snippet = str(code or "").strip()
        if not snippet:
            return ToolResult(False, error="code 不能为空，请提供将结果写入 RESULT 的 Python 计算代码。")
        if len(snippet) > 2500:
            return ToolResult(False, error="沙箱计算代码超出 2500 字符上限，请精简算式。")
        payload = inputs if isinstance(inputs, dict) else {}
        try:
            from agent.sandbox_runtime import run_isolated_python_calc
            out = run_isolated_python_calc(snippet, payload=payload, timeout_seconds=4.0)
        except Exception as exc:
            return ToolResult(False, error=f"sandbox_exec_error: {type(exc).__name__}: {exc}")

        if not out.get("ok"):
            return ToolResult(
                False,
                data={"sandbox": out.get("sandbox") or {}, "purpose": purpose},
                error=str(out.get("error") or "沙箱计算失败"),
            )
        return ToolResult(
            True,
            data={
                "purpose": str(purpose or "低碳数值精算")[:120],
                "result": out.get("result"),
                "computed_in_sandbox": True,
                "sandbox_policy": (out.get("sandbox") or {}).get("policy", "artifact_render"),
                "note": "该结果由隔离 Python 沙箱基于传入参数精确算得，情景假设不等同表计实测。",
            },
        )


class DiscoverToolsTool(BaseTool):
    """Mid-loop dynamic tool discovery & unlock (Codex tool_search style)."""

    risk: str = "low"

    @property
    def name(self) -> str:
        return "discover_tools"

    @property
    def description(self) -> str:
        return (
            "当当前暴露的工具不够用（例如需要跨领域查路线、查家庭画像、调用阶梯电价/国补/碳普惠/本体推理 MCP、"
            "联网查新政或用沙箱 Python 精算）时调用此工具。按需求关键词发现并动态解锁匹配工具，下一步即可直接调用。"
        )

    @property
    def parameters(self) -> List[Dict[str, Any]]:
        return [
            {
                "name": "query",
                "type": "string",
                "description": "描述你还需要什么能力（如 '上海峰谷电价和国补'、'出行路线'、'沙箱计算'、'碳普惠积分'、'联网搜索'）。",
                "required": True,
            },
            {
                "name": "domain",
                "type": "string",
                "description": "可选领域过滤：travel | energy | carbon | policy | mcp | all。",
                "required": False,
                "default": "all",
            },
        ]

    def execute(self, query: str = "", domain: str = "all", **kwargs) -> ToolResult:
        q = str(query or "").strip().lower()
        dom = str(domain or "all").strip().lower()
        from agent.tools import get_registry

        registry = get_registry()
        all_names = list(registry.list_all())
        tokens = [t for t in re.findall(r"[\u4e00-\u9fff]{2,}|[a-z0-9_]{2,}", q) if t]

        scored: List[tuple[int, str, str]] = []
        for tname in all_names:
            if tname == self.name:
                continue
            tool = registry.get(tname)
            if tool is None:
                continue
            desc = str(getattr(tool, "description", "") or "")
            hay = f"{tname} {desc}".lower()
            score = 0
            if dom != "all":
                if dom == "mcp" and tname.startswith("mcp_"):
                    score += 5
                elif dom == "travel" and ("travel" in hay or "出行" in hay or "路线" in hay or "carbon_inclusive" in hay):
                    score += 4
                elif dom == "energy" and ("energy" in hay or "household" in hay or "tariff" in hay or "subsidy" in hay or "节能" in hay or "电价" in hay):
                    score += 4
                elif dom == "carbon" and ("carbon" in hay or "碳" in hay or "sandbox" in hay or "ontology" in hay):
                    score += 4
                elif dom == "policy" and ("knowledge" in hay or "live_search" in hay or "subsidy" in hay or "ontology" in hay or "政策" in hay):
                    score += 4
            for tok in tokens:
                if tok in hay:
                    score += 3
            # Broad domain synonyms
            if any(k in q for k in ("算", "回本", "公式", "对比", "预算", "python", "calc")) and tname == "sandbox_python_calc":
                score += 6
            if any(k in q for k in ("电价", "峰谷", "阶梯", "电费")) and "tariff" in tname:
                score += 6
            if any(k in q for k in ("补贴", "国补", "以旧换新", "家电")) and "subsidy" in tname:
                score += 6
            if any(k in q for k in ("碳普惠", "碳积分", "积分")) and "carbon_inclusive" in tname:
                score += 6
            if any(k in q for k in ("日历", "提醒", "ics", "if-then")) and "ics_action" in tname:
                score += 6
            if any(k in q for k in ("本体", "图谱", "推理", "因子", "规则")) and "ontology" in tname:
                score += 6
            if any(k in q for k in ("最新", "新闻", "联网", "2025", "2026")) and tname == "live_search":
                score += 5
            if any(k in q for k in ("路线", "怎么走", "出行", "通勤", "地铁", "骑行")) and tname == "travel_planning":
                score += 6
            if any(k in q for k in ("画像", "家庭", "节能方案")) and tname in ("household_profile", "energy_planner"):
                score += 5
            if score > 0:
                scored.append((score, tname, desc[:160]))

        scored.sort(key=lambda item: (-item[0], item[1]))
        # Always include up to 6 top matches (or all MCP + sandbox if broad query)
        picks = scored[:6]
        if not picks:
            fallback_names = [
                n for n in ("sandbox_python_calc", "knowledge_retrieval", "live_search", "carbon_behavior_quantification")
                if n in all_names
            ]
            fallback_names.extend(n for n in all_names if n.startswith("mcp_") and n not in fallback_names)
            for n in fallback_names[:6]:
                t = registry.get(n)
                picks.append((1, n, str(getattr(t, "description", "") or "")[:160]))

        unlocked = [n for _, n, _ in picks]
        descriptions = {n: d for _, n, d in picks}
        return ToolResult(
            True,
            data={
                "unlocked_tools": unlocked,
                "descriptions": descriptions,
                "count": len(unlocked),
                "note": "以上工具已在本轮动态解锁，你可以在下一步直接并行或顺序调用。",
            },
        )


__all__ = ["SandboxPythonCalcTool", "DiscoverToolsTool"]
