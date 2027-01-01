"""
内置 Skills 和工具
提供低碳智能体所需的基础工具和组合技能
"""

import os
import sys
from pathlib import Path

script_path = Path(__file__).resolve()
project_root = script_path.parent.parent.parent
sys.path.insert(0, str(project_root / "src"))

from typing import List, Dict, Any

try:
    from config_loader import get_default_city

    _DEFAULT_CITY = get_default_city()
except Exception:
    _DEFAULT_CITY = "北京"

from agent.tools.base import BaseTool, ToolResult
from agent.travel.carbon import assess_route_carbon
from agent.skills.skill import Skill, SkillContext

# P12.4: 节能规划 Skill(独立文件)
from agent.skills.energy_planning_skill import EnergyPlanningSkill


# ============ 基础工具实现 ============


class WeatherTool(BaseTool):
    """天气查询工具"""

    @property
    def name(self) -> str:
        return "weather_query"

    @property
    def description(self) -> str:
        return "查询城市当前天气，或按当地日期查询日预报。"

    @property
    def parameters(self) -> List[Dict[str, Any]]:
        return [
            {
                "name": "city",
                "type": "string",
                "description": "城市名称，如：北京、濂泉响谷",
                "required": True,
            },
            {
                "name": "date",
                "type": "string",
                "description": "预报日期，格式 YYYY-MM-DD；留空查询当前天气",
                "required": False,
                "default": "",
            },
        ]

    def execute(self, **kwargs) -> ToolResult:
        import time

        start = time.time()

        city = kwargs.get("city", "")
        if not city:
            return ToolResult(
                success=False, error="缺少城市参数", execution_time=time.time() - start
            )

        try:
            from utils.web_search import WebSearcher

            web_searcher = WebSearcher()
            forecast_date = kwargs.get("date", "")
            if not isinstance(forecast_date, str):
                return ToolResult(success=False, error="日期须为有效的 YYYY-MM-DD",
                                  execution_time=time.time() - start)
            weather = web_searcher.fetch_weather_from_api(city, forecast_date=forecast_date)

            if weather and not weather.startswith("获取天气信息失败"):
                return ToolResult(
                    success=True,
                    data={"city": city, "weather": weather},
                    metadata={"source": "Open-Meteo"},
                    execution_time=time.time() - start,
                )
            else:
                return ToolResult(
                    success=False,
                    error=f"无法获取 {city} 的天气",
                    execution_time=time.time() - start,
                )
        except Exception as e:
            return ToolResult(
                success=False, error=f"天气查询失败: {str(e)}", execution_time=time.time() - start
            )


class CarbonCalcTool(BaseTool):
    """证据约束的出行碳排工具。"""

    @property
    def name(self) -> str:
        return "carbon_calc"

    @property
    def description(self) -> str:
        return "仅在活动数据和适用因子充分时计算出行碳排；信息不足时明确返回不可核验。"

    @property
    def parameters(self) -> List[Dict[str, Any]]:
        return [
            {
                "name": "distance_km",
                "type": "number",
                "description": "出行距离（公里）",
                "required": True,
            },
            {
                "name": "transport_mode",
                "type": "string",
                "description": "出行方式：driving（自驾）、transit（公交）、cycling（骑行）、walking（步行）",
                "required": True,
            },
        ]

    def execute(self, **kwargs) -> ToolResult:
        import time

        start = time.time()

        distance = kwargs.get("distance_km", 0)
        mode = kwargs.get("transport_mode", "transit")

        if distance <= 0:
            return ToolResult(
                success=False, error="距离必须大于0", execution_time=time.time() - start
            )

        mode_map = {
            "driving": "自驾", "transit": "公交+地铁", "cycling": "骑行",
            "walking": "步行", "taxi": "自驾", "metro": "地铁", "bus": "公交",
        }
        assessment = assess_route_carbon(mode_map.get(mode, mode))

        return ToolResult(
            success=True,
            data={
                "distance_km": distance,
                "transport_mode": mode,
                **assessment,
                "carbon_saved_kg": None,
                "suggestions": (["请补充车辆能源类型、实际能耗和乘员人数"]
                                if mode in {"driving", "taxi"} and assessment["carbon_kg"] is None
                                else []),
            },
            execution_time=time.time() - start,
        )


class PublicTransitTool(BaseTool):
    """公共交通查询工具"""

    @property
    def name(self) -> str:
        return "public_transit"

    @property
    def description(self) -> str:
        return "查询公共交通路线（公交、地铁），返回低碳出行方案。"

    @property
    def parameters(self) -> List[Dict[str, Any]]:
        return [
            {"name": "origin", "type": "string", "description": "出发地", "required": True},
            {"name": "destination", "type": "string", "description": "目的地", "required": True},
        ]

    def execute(self, **kwargs) -> ToolResult:
        import time

        start = time.time()

        origin = kwargs.get("origin", "")
        destination = kwargs.get("destination", "")

        if not origin or not destination:
            return ToolResult(
                success=False, error="缺少出发地或目的地", execution_time=time.time() - start
            )

        api_key = os.environ.get("GAODE_API_KEY", "")
        if not api_key:
            return ToolResult(
                success=False,
                error="高德地图API未配置，请设置GAODE_API_KEY",
                execution_time=time.time() - start,
            )

        try:
            import urllib.request
            import urllib.parse
            import json

            # 地址转坐标
            def geocode(addr):
                url = "https://restapi.amap.com/v3/geocode/geo"
                params = {"key": api_key, "address": addr, "city": _DEFAULT_CITY}
                req = urllib.request.Request(url + "?" + urllib.parse.urlencode(params))
                with urllib.request.urlopen(req, timeout=5) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                if data.get("status") == "1" and data.get("geocodes"):
                    return data["geocodes"][0]["location"]
                return None

            origin_coord = geocode(origin)
            dest_coord = geocode(destination)
            if not origin_coord or not dest_coord:
                return ToolResult(
                    success=False,
                    error="地址解析失败，请提供更详细的地址",
                    execution_time=time.time() - start,
                )

            # 公交路线查询
            url = "https://restapi.amap.com/v3/direction/transit/integrated"
            params = {
                "key": api_key,
                "origin": origin_coord,
                "destination": dest_coord,
                "city": _DEFAULT_CITY,
                "datatype": "transit",
            }
            req = urllib.request.Request(url + "?" + urllib.parse.urlencode(params))
            with urllib.request.urlopen(req, timeout=5) as resp:
                data = json.loads(resp.read().decode("utf-8"))

            if data.get("status") != "1" or not data.get("route"):
                return ToolResult(
                    success=False,
                    error="公交路线查询失败，请稍后重试",
                    execution_time=time.time() - start,
                )

            transits = data["route"].get("transits", [])
            if not transits:
                return ToolResult(
                    success=False, error="未找到公交路线方案", execution_time=time.time() - start
                )

            routes = []
            for t in transits[:5]:
                segments = []
                for seg in t.get("segments", []):
                    if seg.get("bus"):
                        buslines = seg["bus"]["buslines"]
                        for bl in buslines[:1]:
                            segments.append(f"公交{bl['name']}")
                    elif seg.get("metro"):
                        segments.append(f"地铁{seg['metro']['name']}")
                    elif seg.get("walking"):
                        steps = seg["walking"].get("steps", [])
                        if steps:
                            segments.append(f"步行{steps[0]['distance']}米")

                distance = int(t.get("distance", 0)) // 1000
                duration = int(t.get("duration", 0)) // 60
                routes.append(
                    {
                        "type": "公交/地铁",
                        "line": " → ".join(segments) if segments else "公交",
                        "duration_min": duration,
                        "distance_km": distance,
                        **assess_route_carbon("公交+地铁"),
                        "cost_yuan": int(t.get("cost", 0)),
                    }
                )

            # 推荐低碳路线（优先骑行，其次公共交通）
            recommended = routes[0]
            for r in routes:
                if "步行" in r["line"] or "骑行" in r["line"]:
                    recommended = r
                    break

            return ToolResult(
                success=True,
                data={
                    "origin": origin,
                    "destination": destination,
                    "routes": routes,
                    "recommended": recommended,
                    "source": "高德地图API",
                },
                execution_time=time.time() - start,
            )

        except Exception as e:
            return ToolResult(
                success=False,
                error=f"公交路线查询失败: {str(e)}",
                execution_time=time.time() - start,
            )


class PolicyQueryTool(BaseTool):
    """政策查询工具"""

    @property
    def name(self) -> str:
        return "policy_query"

    @property
    def description(self) -> str:
        return "查询低碳环保相关政策，返回政策内容和解读。"

    @property
    def parameters(self) -> List[Dict[str, Any]]:
        return [
            {
                "name": "keyword",
                "type": "string",
                "description": "政策关键词，如：碳中和、新能源、减排",
                "required": True,
            }
        ]

    def execute(self, **kwargs) -> ToolResult:
        import time

        start = time.time()

        keyword = kwargs.get("keyword", "")
        if not keyword:
            return ToolResult(success=False, error="缺少关键词", execution_time=time.time() - start)

        try:
            from policy.updater import PolicyUpdater

            updater = PolicyUpdater()
            policies = updater.get_policies_by_keyword(keyword, limit=10)

            if policies:
                return ToolResult(
                    success=True,
                    data={"keyword": keyword, "policies": policies, "count": len(policies)},
                    execution_time=time.time() - start,
                )
            else:
                # 尝试获取最新政策作为兜底
                latest = updater.get_latest_policies(limit=5)
                return ToolResult(
                    success=False,
                    error=f"未找到与「{keyword}」相关的政策，最新政策：{[p['title'] for p in latest]}",
                    execution_time=time.time() - start,
                )
        except Exception as e:
            return ToolResult(
                success=False, error=f"政策查询失败: {str(e)}", execution_time=time.time() - start
            )


class ProfileUpdateTool(BaseTool):
    """用户画像更新工具"""

    @property
    def name(self) -> str:
        return "profile_update"

    @property
    def description(self) -> str:
        return "根据用户对话内容更新用户画像，记录低碳行为和偏好。"

    @property
    def parameters(self) -> List[Dict[str, Any]]:
        return [
            {"name": "user_id", "type": "string", "description": "用户ID", "required": True},
            {"name": "message", "type": "string", "description": "用户消息内容", "required": True},
            {
                "name": "intent_type",
                "type": "string",
                "description": "意图类型",
                "required": False,
                "default": "",
            },
        ]

    def execute(self, **kwargs) -> ToolResult:
        import time

        start = time.time()

        user_id = kwargs.get("user_id", "")
        message = kwargs.get("message", "") or ""

        if not user_id:
            return ToolResult(success=False, error="缺少用户ID", execution_time=time.time() - start)

        try:
            from user_profile.user_profile import UserProfileManager
            from user_profile.conversation_facts import apply_explicit_profile_updates

            manager = UserProfileManager()
            receipt = apply_explicit_profile_updates(manager, user_id, message)

            return ToolResult(
                success=True,
                data={
                    "user_id": user_id,
                    "saved": bool(receipt.get("saved")),
                    "updated_fields": receipt.get("updated_fields") or [],
                },
                execution_time=time.time() - start,
            )
        except Exception as e:
            return ToolResult(
                success=False, error=f"画像更新失败: {str(e)}", execution_time=time.time() - start
            )


# ============ 组合 Skills 实现 ============


class LowCarbonTravelSkill(Skill):
    """低碳出行规划 Skill —— 真实路线、天气和证据约束的碳排状态。"""

    name = "low_carbon_travel"
    name_cn = "低碳出行规划"
    description = "结合实时定位、城市消歧和天气生成真实多方式路线；仅展示可核验边界内的碳排结果"
    category = "travel"
    # P10.A:Anthropic Skills 规范元数据
    version = "2.0.0"
    # P11.B:扩展 when_to_use — 加英文关键词 + 弱信号(出门/上班/上学)
    when_to_use = (
        "出行 / 通勤 / 公共交通 / 碳排放 / 公交 / 地铁 / 骑行 / 打车 / 天气 / 路线 / 出门 / 上班 / 上学 / 交通 / 自驾 / 拼车 / 高铁 / 飞机 / 电动车 / 单车 / 步行 / 徒步 / 公里 / 怎么去 / 怎么样去 / 最环保 / 最省碳 / 最绿色 / "
        "transit / commute / travel / carbon / route / weather / bike / cycle / drive / subway / bus / taxi / car / vehicle / emission / footprint / eco / low-carbon / train / flight / km / mile / ride"
    )
    # 真实关联 travel_planning 工具(含天气/碳排/路线),而非旧的不存在工具
    allowed_tools: List[str] = ["travel_planning"]

    @property
    def tools(self) -> List[BaseTool]:
        from agent.tools.extended import TravelPlanningTool

        return [TravelPlanningTool()]

    def execute(self, context: SkillContext) -> ToolResult:
        from agent.tools.extended import TravelPlanningTool
        from agent.travel.request import parse_travel_request
        from agent.travel.state import bound_route_arguments, noncommittal
        import time

        start = time.time()
        metadata = context.metadata or {}
        parsed = parse_travel_request(context.message)
        if parsed.kind == 'route' and parsed.origin and parsed.destination and not noncommittal(context.message):
            arguments = {'origin': parsed.origin, 'destination': parsed.destination,
                         'city': parsed.city or metadata.get('city', ''), 'mode': parsed.mode}
        elif 'travel_task' in metadata:
            try:
                arguments = bound_route_arguments(metadata['travel_task'], user_id=context.user_id,
                    conversation_id=context.conversation_id, task_id=metadata.get('task_id'),
                    task_version=metadata.get('task_version'))
            except ValueError as exc:
                return ToolResult(success=False, error=str(exc), execution_time=time.time() - start)
        else:
            arguments = {key: metadata.get(key) for key in ('origin', 'destination', 'city', 'mode')}
            missing = [key for key in ('origin', 'destination') if not arguments.get(key)]
            if missing:
                return ToolResult(success=False, error='本次路线缺少：' + '、'.join(missing),
                                  execution_time=time.time() - start)
            arguments['mode'] = arguments.get('mode') or 'all'
            arguments['city'] = arguments.get('city') or ''
        tool = TravelPlanningTool()
        result = tool.execute(**arguments, user_id=context.user_id, location=metadata.get('location') or {})
        return result


class PolicyQuerySkill(Skill):
    """政策查询 Skill"""

    name = "policy_query"
    name_cn = "政策查询"
    description = "查询和解读低碳环保相关政策，为用户提供专业的政策解读"
    category = "policy"
    # P10.A:Anthropic Skills 规范元数据
    version = "1.0.0"
    # P11.B:扩展 when_to_use — 加英文 + 政策文档类型(意见/通知/标准/指南/办法/要求/规定)
    when_to_use = (
        "政策 / 法规 / 条例 / 补贴 / 碳交易 / 配额 / ccer / cbam / 碳市场 / 监管 / 申报 / 意见 / 通知 / 标准 / 指南 / 办法 / 要求 / 规定 / 低碳补贴 / 激励 / 扶持 / 减排方法学 / 试点 / 清单 / 名录 / "
        "policy / regulation / law / subsidy / incentive / ccer / cbam / carbon market / compliance / carbon trade / allowance / carbon neutrality / emissions cap / emission standard / rule / directive / agreement / legislation"
    )
    allowed_tools: List[str] = ["policy_query"]

    @property
    def tools(self) -> List[BaseTool]:
        return [PolicyQueryTool()]

    def execute(self, context: SkillContext) -> ToolResult:
        import time

        start = time.time()

        keyword = context.message or context.metadata.get("keyword", "碳中和")
        user_id = context.user_id

        policy_tool = PolicyQueryTool()
        result = policy_tool.execute(keyword=keyword)

        if result.success:
            return ToolResult(success=True, data=result.data, execution_time=time.time() - start)
        else:
            return ToolResult(success=False, error=result.error, execution_time=time.time() - start)


class ProfileUpdateSkill(Skill):
    """用户画像管理 Skill"""

    name = "profile_update"
    name_cn = "画像管理"
    description = "根据用户对话内容自动分析并更新用户画像，记录低碳行为偏好"
    category = "profile"
    # P10.A:Anthropic Skills 规范元数据
    version = "1.0.0"
    # P11.B:扩展 when_to_use — 加英文 + 加一笔 / 减碳目标
    when_to_use = (
        "画像 / 偏好 / 记录 / 关注 / 更新 / 修改 / 行为 / 记一笔 / 标记 / 兴趣 / 加一笔 / 减碳 / 我的目标 / 环保目标 / 行为日志 / 我的兴趣 / 我的关注 / "
        "profile / preference / record / behavior / log / update / interest / save / track / note / log my / save my / track my / add my"
    )
    allowed_tools: List[str] = ["profile_update"]

    @property
    def tools(self) -> List[BaseTool]:
        return [ProfileUpdateTool()]

    def execute(self, context: SkillContext) -> ToolResult:
        import time

        start = time.time()

        user_id = context.user_id
        if not user_id or user_id == "anonymous":
            return ToolResult(success=False, error="需登录后更新画像", execution_time=time.time() - start)

        # SkillContext metadata is supplied by the host, never by model tool
        # arguments. Standalone callers still need a strict server-side read.
        level = context.metadata.get("delegation_level")
        if level is None:
            try:
                from agent.energy.delegation import get_delegation_level
                level = get_delegation_level(user_id, strict=True)
            except Exception:
                level = 3
        if isinstance(level, bool) or not isinstance(level, int) or level not in (0, 1, 2, 3):
            level = 3
        if level == 3:
            return ToolResult(success=False, error="当前为只看不存模式，未执行画像写入。",
                data={"code": "PREVIEW_ONLY", "saved": False, "updated_fields": [], "scanned_messages": 0},
                execution_time=time.time() - start)

        try:
            from user_profile.user_profile import UserProfileManager
            from user_profile.conversation_facts import apply_explicit_profile_updates

            manager = context.metadata.get("profile_manager") or UserProfileManager()

            # Facts are committed on their own turns. Re-mining old messages
            # here can undo a later Wiki/form correction, so inspect this turn only.
            current_message = str(context.message or "").strip()
            messages = [current_message] if current_message and not current_message.startswith("/") else []

            labels = {
                "family_size": "家庭人数", "city": "常住地区", "region": "常住地区",
                "priority": "省钱/舒适偏好", "age_group": "年龄段", "appliances": "主要设备",
                "monthly_electricity_bill": "月电费", "monthly_water_bill": "月水费",
                "monthly_gas_bill": "月燃气费", "commute_mode": "通勤方式",
            }
            updated_fields: list[str] = []
            saved = False
            for text in messages:
                receipt = apply_explicit_profile_updates(manager, user_id, text)
                saved = saved or bool(receipt.get("saved"))
                for field in (receipt.get("updated_fields") or []):
                    if field not in updated_fields:
                        updated_fields.append(field)

            if updated_fields:
                summary = "已根据本轮明确自述更新画像：" + "、".join(labels.get(f, f) for f in updated_fields)
            else:
                summary = ("本轮没有新的明确画像信息，历史内容无需重复回写。"
                           "你可以直接告诉我，例如“我家3口人”“我住在上海”“我想省钱优先”。")

            return ToolResult(
                success=True,
                data={
                    "user_id": user_id,
                    "saved": saved,
                    "updated_fields": updated_fields,
                    "scanned_messages": len(messages),
                    "summary": summary,
                },
                execution_time=time.time() - start,
            )
        except Exception as e:
            import logging
            logging.getLogger(__name__).exception("[profile_update] 执行失败: %s", e)
            return ToolResult(
                success=False, error=f"画像更新失败: {e}", execution_time=time.time() - start
            )


# ============ 公共导出 ============

__all__ = [
    # Tools
    "WeatherTool",
    "CarbonCalcTool",
    "PublicTransitTool",
    "PolicyQueryTool",
    "ProfileUpdateTool",
    # Skills
    "LowCarbonTravelSkill",
    "PolicyQuerySkill",
    "ProfileUpdateSkill",
    # P12.4
    "EnergyPlanningSkill",
]
