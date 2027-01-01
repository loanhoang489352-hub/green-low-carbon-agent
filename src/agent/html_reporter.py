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
from datetime import datetime, timedelta, timezone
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


def _parse_tou_valley_hours(window: str) -> List[bool]:
    """Parse '22:00-06:00' or '23:00-07:00' into a 24-hour boolean mask for visual display."""
    hours = [False] * 24
    import re as _re
    m = _re.search(r'(\d{1,2})\s*:\s*\d{2}\s*[-~至—]\s*(\d{1,2})\s*:\s*\d{2}', str(window or ''))
    if not m:
        for h in (22, 23, 0, 1, 2, 3, 4, 5):
            hours[h] = True
        return hours
    start, end = int(m.group(1)) % 24, int(m.group(2)) % 24
    if start == end:
        return [True] * 24
    h = start
    while h != end:
        hours[h] = True
        h = (h + 1) % 24
    return hours


def _load_static_js() -> Dict[str, str]:
    """Deprecated Tailwind Play CDN loader; kept as empty dict for backward compatibility."""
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
        elif fname == "priority":
            val = {
                "easy": "少折腾优先",
                "money": "省钱优先",
                "carbon": "减碳优先",
                "environment": "减碳优先",
                "eco": "减碳优先",
                "comfort": "舒适优先",
                "balanced": "均衡兼顾",
            }.get(str(val).strip().lower(), str(val))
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
                           profile_field_count: int = 0,
                           behavior_scaffold: Optional[Dict[str, Any]] = None,
                           belief_projection: Optional[Dict[str, Any]] = None) -> str:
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
        from knowledge.enterprise_ontology import (
            CITY_TO_PROVINCE,
            RESIDENTIAL_TARIFFS_2025,
            lookup_provincial_grid_factor,
        )
        display_profile = dict(profile)
        if display_profile.get("city"):
            display_profile["city"] = city_display_name(str(display_profile["city"]))
        city_str = str(display_profile.get("city") or "")
        prov_grid = lookup_provincial_grid_factor(city_str or "北京")
        prov_key = prov_grid.get("province") or CITY_TO_PROVINCE.get(city_str, "北京")
        local_tariff = RESIDENTIAL_TARIFFS_2025.get(prov_key, RESIDENTIAL_TARIFFS_2025["北京"])

        scoring_summary = plan.get("scoring_summary") if isinstance(plan.get("scoring_summary"), dict) else {}
        scaffold_obj = behavior_scaffold or (plan.get("behavior_scaffold") if isinstance(plan.get("behavior_scaffold"), dict) else {})
        raw_diff = (scaffold_obj.get("adaptive_difficulty") or {}) if isinstance(scaffold_obj, dict) else {}
        diff_band = str(raw_diff.get("band") or "steady")
        adaptive_diff_ctx = {
            "band": diff_band,
            "band_label": {"step_down": "Lv.1 温和降幅", "steady": "Lv.2 稳态推进", "stretch": "Lv.3 进阶挑战"}.get(diff_band, diff_band),
            "max_difficulty": int(raw_diff.get("max_difficulty") or 2),
            "posterior_pct": round(float(raw_diff.get("posterior_mean", 0.5) or 0.5) * 100, 1),
            "reason": str(raw_diff.get("reason") or "尚无已确认的打卡记录，先按温和节奏起步。"),
            "recovery_message": str(raw_diff.get("recovery_message") or "未回复与无机会日均不计入失败。"),
        }
        raw_if = (scaffold_obj.get("if_then_plan") or scaffold_obj.get("implementation_intention") or {}) if isinstance(scaffold_obj, dict) else {}
        first = full_actions[0] if full_actions and anti_hallu_passed else {}
        if not first:
            raw_if = {}
        if_then_ctx = {
            "cue": str(raw_if.get("cue") or raw_if.get("if_cue") or first.get("when_to_do") or "下次有合适机会时"),
            "action": str(raw_if.get("action") or raw_if.get("then_action") or first.get("title") or "回到对话，确认家里的设备和使用情况"),
            "fallback": str(raw_if.get("fallback") or raw_if.get("fallback_action") or "若今天太累或家人不方便，先跳过不自责，周末再试一次"),
        }
        utility_rows = []
        for idx, a in enumerate(full_actions[:8]):
            diff_level = int(a.get("difficulty") or 2)
            cny = _annual_value(a, "estimated_saving_cny")
            co2 = _annual_value(a, "estimated_saving_co2_kg")
            comfort_norm = 0.92 if any(k in str(a.get("id") or "") for k in ("filter", "standby", "led", "fridge", "washer")) else 0.55
            effort_norm = max(0.25, min(0.95, 1.15 - 0.25 * diff_level))
            utility_rows.append({
                "id": str(a.get("id") or f"a{idx}"),
                "title": str(a.get("title") or "节能行动"),
                "category": str(a.get("category") or "electricity"),
                "cny": cny,
                "co2": co2,
                "comfort_norm": comfort_norm,
                "effort_norm": effort_norm,
                "source_ref": str(a.get("source_ref") or ""),
            })

        raw_priority = str(
            plan.get("priority")
            or (plan.get("profile_snapshot") or {}).get("priority")
            or profile.get("priority")
            or "easy"
        ).strip().lower()
        default_variant = {
            "easy": "easy",
            "comfort": "easy",
            "money": "money",
            "carbon": "carbon",
            "environment": "carbon",
            "eco": "carbon",
        }.get(raw_priority, "easy")

        def _format_generated_at(raw_ts: Any) -> str:
            if not raw_ts:
                return datetime.now().strftime("%Y-%m-%d %H:%M")
            s = str(raw_ts).strip()
            try:
                dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
                if dt.tzinfo is not None:
                    dt = dt.astimezone(timezone(timedelta(hours=8)))
                return dt.strftime("%Y-%m-%d %H:%M")
            except Exception:
                return s

        ctx = {
            "title": f"节能方案 · {display_profile.get('city') or '用户'}",
            "generated_at": _format_generated_at(plan.get("created_at")),
            "default_variant": default_variant,
            "user_id": user_id,
            "user_alias": user_id[:8] if user_id else "guest",
            # 画像
            "profile": display_profile,
            "household_energy_estimate": plan.get("household_energy_estimate"),
            "profile_field_count": profile_field_count or len(profile_sources),
            "field_cards": field_cards,
            "profile_sources": profile_sources,
            # 权威省级因子/电价/理论亮点
            "prov_grid": prov_grid,
            "local_tariff": local_tariff,
            "scoring_summary": scoring_summary,
            "behavior_scaffold": scaffold_obj,
            "belief_projection": belief_projection or {},
            "ttm_stage": str((scaffold_obj or {}).get("stage") or "准备"),
            "adaptive_diff": adaptive_diff_ctx,
            "if_then_ctx": if_then_ctx,
            "can_schedule": bool(first and first.get("title")),
            "tariff_example": not city_str or prov_key not in RESIDENTIAL_TARIFFS_2025 or (
                prov_key == "北京" and "北京" not in city_str and city_str not in CITY_TO_PROVINCE
            ),
            "bill_example": not profile.get("monthly_electricity_bill"),
            "utility_rows": utility_rows,
            "tariff": {
                "province": prov_key,
                "grid_factor": prov_grid["factor_kg_per_kwh"],
                "tier1_price": local_tariff["tier1_price"],
                "tou_peak_price": local_tariff.get("tou_peak_price", local_tariff["tier1_price"]),
                "tou_valley_price": local_tariff.get("tou_valley_price", local_tariff["tier1_price"] * 0.6),
                "tou_valley_window": local_tariff.get("tou_valley_window", "22:00-06:00"),
                "monthly_bill": float(profile.get("monthly_electricity_bill") or 220),
            },
            "tou_valley_hours": _parse_tou_valley_hours(local_tariff.get("tou_valley_window", "22:00-06:00")),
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
            # 无外链纯原生 CSS 排版，不再内联 407 KiB tailwind.js
            "tailwind_js": "",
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
