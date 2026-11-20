"""
P14 HTML Reporter — 高级 HTML 报告渲染引擎

设计:
  · 单文件 HTML(服务端完整渲染 + 原生 JS)— 直接浏览器打开
  · Jinja2 模板 + Python 上下文
  · 多 variant 切换(少折腾/省钱/减碳)— 服务端行动组合
  · 字段溯源可视化(每个字段从哪读到的)
  · 待办清单(可勾选,localStorage 持久化)
  · 服务端节省构成图(缺少估算时明确提示)
  · LLM 反问可点击回复
  · Obsidian 同步状态展示

输出:可直接用浏览器打开的 HTML 字符串
"""
from __future__ import annotations

import json
import logging
import math
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from jinja2 import Environment, FileSystemLoader, select_autoescape

from .energy.variants import annotate_action, build_variant_plans, quantified_fields, summarize_actions
from .energy.response import format_estimate_range

_log = logging.getLogger(__name__)

# 模板目录
_TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"

# 本地化前端库缓存(替代 CDN,离线/国内网络可用)
_STATIC_CACHE: Dict[str, str] = {}


def _load_static_js() -> Dict[str, str]:
    """读取本地化的前端库,缓存后返回(避免每次渲染都读磁盘)。"""
    if not _STATIC_CACHE:
        for name in ("tailwind.js",):
            p = _TEMPLATE_DIR / "static" / name
            _STATIC_CACHE[name] = p.read_text(encoding="utf-8") if p.exists() else ""
    return _STATIC_CACHE


# ============ 数据准备 ============

def build_variants(plan_dict: Dict[str, Any]) -> Dict[str, List[Dict[str, Any]]]:
    """兼容旧调用方：返回三种重点行动组合。"""
    plans = build_variant_plans(plan_dict)
    return {name: variant["actions"] for name, variant in plans.items()}


def build_chart_data(variants: Dict[str, List[Dict[str, Any]]]) -> Dict[str, Any]:
    """Use the same combination guard; missing joint totals remain chart gaps."""
    rows = _build_savings_rows(variants.get("easy", []))
    return {
        "labels": ["电", "水", "气"],
        "datasets": [{
            "label": "年度参考（组合未核算时留空）",
            "data": [round(row['amount'], 2) if row['amount'] is not None else None for row in rows],
            "backgroundColor": ["#10b981", "#3b82f6", "#f59e0b"],
            "borderWidth": 2,
            "borderColor": "#ffffff",
        }],
    }


def build_field_cards(profile: Dict[str, Any], sources: Dict[str, str]) -> List[Dict[str, Any]]:
    """把画像字段序列化成卡片数据

    Returns:
        [{"name": "family_size", "label": "家庭人数", "value": 5, "source": "家庭画像记录",
          "icon": "👨‍👩‍👧", "category": "household"}, ...]
    """
    cards: List[Dict[str, Any]] = []
    field_meta = [
        ("family_size", "家庭人数", "👨‍👩‍👧", "household"),
        ("home_size_sqm", "住房面积", "🏠", "household"),
        ("city", "所在城市", "🌆", "household"),
        ("monthly_electricity_bill", "月电费(元)", "⚡", "bill"),
        ("monthly_water_bill", "月水费(元)", "💧", "bill"),
        ("monthly_gas_bill", "月燃气费(元)", "🔥", "bill"),
        ("appliances", "家电清单", "🛋️", "appliance"),
        ("ac_temp_setting", "空调设定温度(°C)", "❄️", "habit"),
        ("priority", "优先级", "🎯", "preference"),
    ]
    for fname, label, icon, cat in field_meta:
        val = profile.get(fname)
        if val is None or val == "" or val == []:
            continue
        if isinstance(val, list) and not val:
            continue
        if fname == "city":
            from agent.energy.policies import city_display_name
            val = city_display_name(str(val))
        cards.append({
            "name": fname,
            "label": label,
            "value": val,
            "source": sources.get(fname, "未确认"),
            "icon": icon,
            "category": cat,
        })
    return cards


def build_today_card_display(card_dict: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """今日行动卡序列化"""
    if not card_dict:
        return []
    return card_dict.get("actions", [])


def _annual_value(action: Dict[str, Any], field_name: str) -> Optional[float]:
    """零值不自动代表已估算；年度指标必须附带可靠的估算标记。"""
    raw = action.get(field_name)
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(raw):
        return None
    return float(raw) if field_name in quantified_fields(action) else None


def _annual_cny(action: Dict[str, Any]) -> str:
    interval = format_estimate_range((action.get('estimate_details') or {}).get('saving_cny_range'))
    if interval:
        return f"情景 ¥{interval}/年"
    value = _annual_value(action, "estimated_saving_cny")
    return f"¥{value:.0f}/年" if value is not None else "暂不估算金额"


def _annual_co2(action: Dict[str, Any]) -> str:
    interval = format_estimate_range((action.get('estimate_details') or {}).get('carbon_kg_range'))
    if interval:
        return f"情景 {interval} kgCO₂/年"
    value = _annual_value(action, "estimated_saving_co2_kg")
    return f"{value:.1f} kgCO₂/年" if value is not None else "暂不估算减排"


def _build_savings_rows(actions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    rows = []
    total = summarize_actions(actions)['annual_saving_cny']
    for category, label, color in (
        ("electricity", "电", "#10b981"),
        ("water", "水", "#3b82f6"),
        ("gas", "气", "#f59e0b"),
    ):
        relevant = [a for a in actions if a.get("category") == category]
        known = [value for a in relevant if (value := _annual_value(a, "estimated_saving_cny")) is not None]
        rows.append({"category": category, "label": label, "color": color,
                     "amount": sum(known) if total is not None and known else None, "action_count": len(relevant),
                     "known_count": len(known), "unknown_count": len(relevant) - len(known)})
    maximum = max((row["amount"] for row in rows if row["amount"] is not None), default=0)
    for row in rows:
        row["percent"] = round(row["amount"] / maximum * 100) if maximum > 0 and row['amount'] is not None else 0
    return rows


# ============ 引擎 ============

class HTMLReporter:
    """HTML 报告渲染器 — 单文件输出,可直接浏览器打开"""

    def __init__(self, template_dir: Optional[Path] = None) -> None:
        self.template_dir = Path(template_dir) if template_dir else _TEMPLATE_DIR
        self.env = Environment(
            loader=FileSystemLoader(str(self.template_dir)),
            autoescape=select_autoescape(["html"]),
            trim_blocks=True,
            lstrip_blocks=True,
        )
        # 注册 filter
        self.env.filters["tojson_pretty"] = lambda x: json.dumps(x, ensure_ascii=False, indent=2)
        self.env.filters["truncate_text"] = lambda s, n=120: (s[:n] + "...") if isinstance(s, str) and len(s) > n else s
        self.env.filters["annual_cny"] = _annual_cny
        self.env.filters["annual_co2"] = _annual_co2
        self.env.filters["estimate_range"] = format_estimate_range

    def render_energy_plan(self,
                           *,
                           user_id: str,
                           profile: Dict[str, Any],
                           profile_sources: Dict[str, str],
                           plan: Dict[str, Any],
                           today_card: Optional[Dict[str, Any]] = None,
                           llm_explanation: str = "",
                           llm_follow_up: Optional[List[str]] = None,
                           llm_meta: Optional[Dict[str, Any]] = None,
                           obsidian_writes: Optional[List[str]] = None,
                           violations: Optional[List[str]] = None,
                           anti_hallu_passed: bool = True,
                           profile_field_count: int = 0) -> str:
        """渲染节能方案 HTML 报告"""
        variant_plans = {name: dict(value, summary=summarize_actions(value['actions']))
                         for name, value in (plan.get("variant_plans") or build_variant_plans(plan, profile)).items()}
        variants = {name: variant_plans[name]["actions"] for name in ("easy", "money", "carbon")}
        full_actions = [annotate_action(action, profile) for action in plan.get("actions", [])]
        full_summary = summarize_actions(full_actions)
        field_cards = build_field_cards(profile, profile_sources)
        today_card_actions = build_today_card_display(today_card)

        # 合计仅采用有年度周期和可核对基线的数值，不把缺估算当成零收益。
        total_savings = {name: value["summary"]["annual_saving_cny"] for name, value in variant_plans.items()}
        total_co2 = {name: value["summary"]["annual_saving_co2_kg"] for name, value in variant_plans.items()}
        chart_rows = _build_savings_rows(full_actions)
        category_counts = {
            category: sum(a.get("category") == category for a in full_actions)
            for category in ("electricity", "water", "gas")
        }

        # 待办(合并全部 variant 的 action_id)
        all_action_ids = sorted({a["id"] for a in plan.get("actions", []) if a.get("id")})

        from agent.energy.policies import city_display_name
        display_profile = dict(profile)
        if display_profile.get("city"):
            display_profile["city"] = city_display_name(str(display_profile["city"]))
        ctx = {
            "title": f"节能方案 · {display_profile.get('city') or '用户'}",
            "generated_at": plan.get("created_at") or datetime.now().strftime("%Y-%m-%d %H:%M"),
            "user_id": user_id,
            "user_alias": user_id[:8] if user_id else "guest",
            # 画像
            "profile": display_profile,
            "household_energy_estimate": plan.get("household_energy_estimate"),
            "profile_field_count": profile_field_count or len(profile_sources),
            "field_cards": field_cards,
            "profile_sources": profile_sources,
            # Plan
            "plan": plan,
            "plan_id": plan.get("id", "?"),
            "today_card_actions": today_card_actions,
            # variants
            "variants": variants,
            "variant_plans": variant_plans,
            "full_actions": full_actions,
            "full_summary": full_summary,
            "variant_easy": variants["easy"],
            "variant_money": variants["money"],
            "variant_carbon": variants["carbon"],
            "total_savings": total_savings,
            "total_co2": total_co2,
            "total_actions": len(plan.get("actions", [])),
            # chart
            "chart_rows": chart_rows,
            "chart_has_estimates": any(row["amount"] is not None for row in chart_rows),
            "category_counts": category_counts,
            # LLM
            "llm_explanation": llm_explanation or "\n".join(
                f"{action.get('title', '')}：{action.get('fit_reason') or action.get('description', '')}"
                for action in plan.get('actions', [])[:3]
            ) or "当前缺少可用于个性化建议的家庭信息，可补充正在使用的设备与大致用量。",
            "llm_status_note": "已结合家庭画像生成个性化分析" if (llm_meta or {}).get("llm_real")
                else ("以下为已确认家庭信息对应的行动依据。" if (llm_meta or {}).get("reason") == "optional_explanation_disabled"
                      else "模型补充分析暂不可用，以下为已确认家庭信息对应的行动依据。"),
            "llm_follow_up": llm_follow_up or [],
            "llm_meta": llm_meta or {},
            # Obsidian
            "obsidian_writes": obsidian_writes or [],
            # 护栏
            "anti_hallu_passed": anti_hallu_passed,
            "violations": violations or [],
            # 待办
            "all_action_ids_json": json.dumps(all_action_ids, ensure_ascii=False),
            "all_action_ids": all_action_ids,
            # 前端库(内联,单文件离线可开)
            "tailwind_js": _load_static_js().get("tailwind.js", ""),
        }

        template = self.env.get_template("energy_plan_report.html")
        return template.render(**ctx)

    def render_error(self, message: str, user_id: str = "guest") -> str:
        """渲染错误页(模板不可用时的兜底)"""
        return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8">
<title>渲染失败</title>
<style>
body{{font-family:system-ui;padding:40px;background:#fef2f2;color:#7f1d1d}}
.err{{max-width:600px;margin:auto;background:#fff;padding:24px;border-radius:12px;
border:1px solid #fca5a5;box-shadow:0 4px 12px rgba(0,0,0,0.05)}}
h1{{margin-top:0}}
</style></head><body>
<div class="err">
<h1>⚠️ 报告渲染失败</h1>
<p>用户: {user_id}</p>
<p>错误: {message}</p>
<p style="color:#9ca3af">请检查 HTML 模板或联系开发者。</p>
</div>
</body></html>"""


__all__ = ["HTMLReporter"]
