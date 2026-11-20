"""
低碳出行技能包(可安装 / 可分发)

入口契约与 plugins/ 保持一致:

    def register(api):
        api.register_skill(...)

设计要点:
  1. 优先复用宿主内置的 LowCarbonTravelSkill(宿主有就用宿主的,保证行为一致)
  2. 宿主没有内置实现时,退化为"可移植版" —— 只依赖宿主的 travel_planning 工具
  3. 依赖的工具缺失时不崩溃:技能降级并在 doctor 里被标出来
"""

from __future__ import annotations

import re
import time
from typing import Any, Dict, List

TRIGGER_KEYWORDS = [
    "出行", "通勤", "公共交通", "碳排放", "公交", "地铁", "骑行", "打车", "天气",
    "路线", "出门", "上班", "上学", "交通", "自驾", "拼车", "高铁", "飞机",
    "电动车", "单车", "步行", "徒步", "公里", "怎么去", "最环保", "最省碳",
    "最绿色", "transit", "commute", "travel", "carbon", "route", "weather",
    "bike", "cycle", "drive", "subway", "bus", "taxi", "car", "vehicle",
    "emission", "footprint", "eco", "low-carbon", "train", "flight", "km", "mile", "ride",
]

_ROUTE_PATTERNS = [
    re.compile(r"从(?P<origin>[^\s,，。?？]{1,20})(?:到|去|->|→)(?P<destination>[^\s,，。?？]{1,20})"),
    re.compile(r"(?P<origin>[^\s,，。?？]{1,20})(?:到|去|->|→)(?P<destination>[^\s,，。?？]{1,20})"),
]


def _parse_route(text: str) -> Dict[str, str]:
    """极简起终点解析(宿主 parse_travel_request 不可用时的兜底)。"""
    for pattern in _ROUTE_PATTERNS:
        match = pattern.search(text or "")
        if match:
            return {
                "origin": match.group("origin").strip(),
                "destination": match.group("destination").strip(),
            }
    return {}


def _build_skill(api):
    """优先用宿主内置技能,否则构造可移植版本。"""
    try:
        from agent.skills.builtin import LowCarbonTravelSkill

        return LowCarbonTravelSkill()
    except Exception:
        pass
    return _PortableTravelSkill(api)


class _PortableTravelSkill:
    """可移植版低碳出行技能(宿主未内置时使用)。"""

    def __init__(self, api=None):
        self._api = api
        try:
            from agent.skills.skill import Skill

            self._base = Skill
        except Exception:  # pragma: no cover - 宿主不提供 Skill 抽象时降级
            self._base = object
        self.name = "low_carbon_travel"
        self.name_cn = "低碳出行规划"
        self.description = (
            "结合实时定位、城市消歧与天气生成真实多方式路线，"
            "并给出可核验的碳排对比与最省碳推荐。"
        )
        self.category = "travel"
        self.version = "1.2.0"
        self.when_to_use = " / ".join(TRIGGER_KEYWORDS)
        self.allowed_tools = ["travel_planning"]

    # ---- Skill 抽象所需接口 ----

    @property
    def tools(self):
        try:
            from agent.tools.registry import get_registry

            tool = get_registry().get("travel_planning")
            return [tool] if tool else []
        except Exception:
            return []

    def get_schema(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "category": self.category,
            "version": self.version,
            "when_to_use": self.when_to_use,
            "allowed_tools": list(self.allowed_tools),
            "tools": [t.name for t in self.tools],
        }

    def validate(self) -> List[str]:
        return []

    def write_skill_md(self, base_dir=None):
        return None

    def execute(self, context):
        from agent.tools.base import ToolResult

        start = time.time()
        metadata = getattr(context, "metadata", None) or {}
        message = getattr(context, "message", "") or ""
        tool = None
        try:
            from agent.tools.registry import get_registry

            tool = get_registry().get("travel_planning")
        except Exception:
            tool = None
        if tool is None:
            return ToolResult(
                success=False,
                error="当前环境缺少 travel_planning 工具,无法完成出行规划。",
                execution_time=time.time() - start,
            )

        arguments: Dict[str, Any] = {
            "origin": metadata.get("origin", ""),
            "destination": metadata.get("destination", ""),
            "city": metadata.get("city", ""),
            "mode": metadata.get("mode") or "all",
        }
        if not (arguments["origin"] and arguments["destination"]):
            try:
                from agent.travel.request import parse_travel_request

                parsed = parse_travel_request(message)
                if getattr(parsed, "origin", None):
                    arguments["origin"] = parsed.origin
                if getattr(parsed, "destination", None):
                    arguments["destination"] = parsed.destination
                if getattr(parsed, "city", None):
                    arguments["city"] = parsed.city
            except Exception:
                pass
        if not (arguments["origin"] and arguments["destination"]):
            parsed = _parse_route(message)
            arguments["origin"] = arguments["origin"] or parsed.get("origin", "")
            arguments["destination"] = arguments["destination"] or parsed.get("destination", "")
        if not (arguments["origin"] and arguments["destination"]):
            return ToolResult(
                success=False,
                error="本次路线缺少起点或终点,补充后我可以给出多方式对比。",
                execution_time=time.time() - start,
            )

        try:
            result = tool.execute(
                **arguments,
                user_id=getattr(context, "user_id", ""),
                location=metadata.get("location") or {},
            )
        except Exception as exc:
            return ToolResult(success=False, error=f"出行规划失败:{exc}",
                              execution_time=time.time() - start)
        return result


def register(api) -> None:
    """技能市场 / 插件加载器调用入口。"""
    skill = _build_skill(api)
    api.register_skill(skill)


__all__ = ["register"]
