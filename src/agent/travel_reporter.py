"""Server-Side Interactive Travel HTML Report Renderer (Sandbox-Audited).

Generates a sleek, self-contained, offline-capable interactive HTML report for both
single-trip route planning and multi-day itineraries, showcasing:
  - Multi-route carbon/duration/cost comparison + interactive 4D utility weight sliders
  - TravelHarness 6-gate verification seal (G1-G6)
  - Four-ledger scoped belief badges & city carbon-inclusive platform credits
  - TTM 5-stage progress + Gollwitzer If-Then card + .ics calendar export + 6-barrier rescue
"""
from __future__ import annotations

from datetime import datetime
import math
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple
import uuid

from jinja2 import Environment, FileSystemLoader, select_autoescape

from agent.sandbox_runtime import audit_html_artifact
from knowledge.enterprise_ontology import CARBON_PLATFORMS_CHINA

_TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"


def _comfort_norm(mode_type: str, weather_note: str = "") -> float:
    t = str(mode_type or "")
    if any(k in t for k in ("地铁", "高铁", "动车")):
        return 0.85
    if any(k in t for k in ("网约", "打车", "自驾", "私家车")):
        return 0.88
    if "公交" in t:
        return 0.70
    if any(k in t for k in ("骑行", "单车", "步行")):
        return 0.35 if any(w in str(weather_note or "") for w in ("雨", "雪", "高温", "大风")) else 0.72
    return 0.65


class TravelHTMLReporter:
    """Renders sandbox-audited interactive Travel HTML reports."""

    def __init__(self) -> None:
        self._env = Environment(
            loader=FileSystemLoader(str(_TEMPLATE_DIR)),
            autoescape=select_autoescape(["html", "xml"]),
        )

    def render_travel_plan(
        self,
        *,
        tool_result: Dict[str, Any],
        behavior_scaffold: Optional[Dict[str, Any]] = None,
        harness_report: Optional[Dict[str, Any]] = None,
        belief_summary: Optional[Dict[str, Any]] = None,
        report_id: Optional[str] = None,
    ) -> Tuple[str, Dict[str, Any]]:
        data = dict(tool_result or {})
        trip = data.get("itinerary") if isinstance(data.get("itinerary"), dict) else {}
        arrival_plan = trip.get("arrival_plan") if isinstance(trip.get("arrival_plan"), dict) else {}
        is_itinerary = data.get("request_kind") == "itinerary" or bool(trip)
        origin = str(data.get("origin") or trip.get("origin") or arrival_plan.get("origin") or "出发地")
        dest = str(data.get("destination") or data.get("destination_city") or trip.get("base_city") or arrival_plan.get("destination") or "目的地")
        title = f"{dest} · 每日行程" if is_itinerary else f"{origin} → {dest}"

        weather = data.get("weather") or arrival_plan.get("weather") or {}
        w_desc = str(weather.get("description") or weather.get("condition") or "未取得实时天气")
        w_temp = weather.get("temp_c") if weather.get("temp_c") is not None else weather.get("temp")
        weather_text = f"{w_desc} · {w_temp}°C" if isinstance(w_temp, (int, float)) else w_desc

        from agent.travel.comparable_carbon import _leg, _basis, route_label
        from agent.travel.harness import _eligible_route_indexes

        def number(v):
            return float(v) if type(v) in (int, float) and 0 <= v <= 1e8 and math.isfinite(v) else None

        # Compare like-for-like journeys only. Never flatten unrelated day legs into competing routes.
        days = []
        for day in (trip.get("days") or [])[:31]:
            if not isinstance(day, dict):
                continue
            stops = [str(p["name"])[:80] for p in (day.get("places") or [])[:18]
                     if isinstance(p, dict) and p.get("name") and p.get("status") == "verified"]
            days.append({"day": day.get("day"), "city": day.get("city"), "stops": stops})
        day_max_stops = max((len(d["stops"]) for d in days), default=0)

        rec = data.get("recommended") or {}
        belief = belief_summary or {}
        excluded = set(belief.get("active_exclusions") or belief.get("excluded_targets") or [])
        sliders = {"carbon": 35, "time": 30, "cost": 20, "comfort": 15}
        weights = belief.get("effective_weights")
        actual = data.get("weights")
        if isinstance(actual, dict) and all(number(actual.get(k)) is not None for k in ("carbon", "cost", "duration", "weather")) and sum(actual[k] for k in ("carbon", "cost", "duration", "weather")) > 0:
            from agent.decision.scorer import _normalize_travel_weights
            axes = _normalize_travel_weights(actual)
            sliders = {key: round(axes[axis] * 100) for key, axis in
                       (("carbon", "carbon"), ("time", "duration"), ("cost", "cost"), ("comfort", "weather"))}
        elif isinstance(weights, dict) and all(number(weights.get(k)) is not None for k in ("carbon", "cost", "effort", "comfort")):
            from agent.decision.scorer import travel_weights_from_belief
            axes = travel_weights_from_belief(SimpleNamespace(effective_weights=weights))
            sliders = {key: round(axes[axis] * 100) for key, axis in
                       (("carbon", "carbon"), ("time", "duration"), ("cost", "cost"), ("comfort", "weather"))}
        if is_itinerary:
            raw_routes = [r for r in (trip.get("strategies") or []) if isinstance(r, dict)]
            selected = raw_routes[0] if raw_routes else None
        else:
            raw_routes = [data["routes"][i] for i in _eligible_route_indexes(data, excluded)]
            choice_id = data.get("confirmed_choice_id") or rec.get("choice_id")
            matches = ([r for r in raw_routes if r.get("choice_id") == choice_id] if choice_id
                       else [r for r in raw_routes if r == rec])
            if not matches and rec.get("type") and not choice_id:
                keys = ("type", "line", "duration_min", "distance_km", "id")
                matches = [r for r in raw_routes if all(r.get(k) == rec[k] for k in keys if k in rec)]
            selected = matches[0] if len(matches) == 1 else None
        if selected is not None and selected not in raw_routes[:12]:
            raw_routes = raw_routes[:11] + [selected]
        routes_view: List[Dict[str, Any]] = []
        bases = []
        for i, r in enumerate(raw_routes[:12], 1):
            rtype = str((r.get("title") or "行程组合") if is_itinerary else r.get("type") or r.get("mode") or "备选路线")
            dur, cost = number(r.get("duration_min")), number(r.get("cost_yuan"))
            leg = _leg(r)
            bases.append(_basis(leg))
            instructions = (x.get("instruction") if isinstance(x, dict) else x for x in (r.get("steps") or [])[:24])
            steps = [x[:180] for x in instructions if isinstance(x, str) and x.strip()]
            routes_view.append({
                "index": i, "type": rtype, "steps": steps,
                "line": str(r.get("line") or r.get("description") or "")[:360],
                "duration_val": dur, "duration_label": f"{dur:g} 分钟" if dur is not None else "用时待核实",
                "cost_val": cost, "cost_label": f"¥{cost:g}" if cost is not None else "费用待核实",
                "carbon_val": leg.get("carbon_kg") if leg["status"] == "point" else None,
                "carbon_label": route_label(r) if not is_itinerary else "",
                "weather_note": str(r.get("weather_note") or r.get("note") or "")[:220],
                "comfort_norm": _comfort_norm(rtype, str(r.get("weather_note") or "")),
                "is_original_rec": r is selected,
            })
        top = next((r for r in routes_view if r["is_original_rec"]), None)
        top_mode = top["type"] if top else "行程" if is_itinerary else "路线待确认"
        city_hint = str(data.get("origin_city") or data.get("destination_city") or "").removesuffix("市")
        plat = CARBON_PLATFORMS_CHINA.get(city_hint, {}) if data.get("route_scope") != "intercity" and not is_itinerary else {}
        comparable = bool(bases and bases[0] and all(x == bases[0] for x in bases))

        # 6-Gate Harness status (aligned strictly to TravelHarnessVerifier keys; never fake green when unverified!)
        h_gates = (harness_report or {}).get("gates") if isinstance(harness_report, dict) else None
        h_gates = h_gates if isinstance(h_gates, dict) else {}
        # A legacy short-walk flag cannot establish privacy or evidence integrity.
        gate_specs = {
            "G1_evidence_integrity": "G1 路线与站点证据",
            "G2_weather_and_scope_safety": "G2 天气与适用条件",
            "G3_carbon_boundary_honesty": "G3 碳排核算范围",
            "G4_privacy_and_ownership": "G4 隐私与归属",
            "G5_ranking_consistency": "G5 方案排序",
            "G6_delivery_completeness": "G6 行动方案",
        }
        gates_view = [{"label": label, "passed": h_gates.get(key) is True}
                      for key, label in gate_specs.items()]
        all_passed = bool(h_gates) and (harness_report or {}).get("gates_passed", True) is True and all(g["passed"] for g in gates_view)

        # Scoped belief badges (localized Chinese mode labels)
        _mode_cn = {
            "cycling": "骑行", "bike": "骑行", "walking": "步行", "walk": "步行",
            "driving": "自驾", "drive": "自驾", "transit": "公交/地铁",
            "bus": "公交", "subway": "地铁", "taxi": "打车",
        }
        belief_badges: List[str] = []
        if excluded:
            cn_excl = [_mode_cn.get(str(x).lower(), str(x)) for x in sorted(map(str, excluded))[:5]]
            belief_badges.append("已排除 " + "、".join(dict.fromkeys(cn_excl)))
        if (actual or weights) and not is_itinerary:
            belief_badges.append("试算起点沿用本次规划偏好。")

        # Behavior scaffold / If-Then / Beta-Bernoulli adaptive difficulty
        sc = dict(behavior_scaffold or {})
        stage = str(sc.get("stage") or "准备")
        raw_diff = sc.get("adaptive_difficulty") if isinstance(sc.get("adaptive_difficulty"), dict) else {}
        band_code = str(raw_diff.get("band") or "steady")
        band_label = {"step_down": "Lv.1 温和降幅", "steady": "Lv.2 稳态推进", "stretch": "Lv.3 进阶挑战"}.get(band_code, band_code)
        post_mean = number(raw_diff.get("posterior_mean"))
        post_mean = post_mean if post_mean is not None and post_mean <= 1 else 0.5
        adaptive_diff_ctx = {
            "band": band_code,
            "band_label": band_label,
            "max_difficulty": int(raw_diff.get("max_difficulty") or 2),
            "posterior_pct": round(post_mean * 100, 1),
            "reason": str(raw_diff.get("reason") or "尚无已确认打卡记录，先按温和节奏起步。"),
            "recovery_message": str(raw_diff.get("recovery_message") or "未回复与无机会日均不计入失败。"),
        }
        raw_if = sc.get("if_then_plan") or sc.get("implementation_intention") or {}
        cue_text = str(raw_if.get("cue") or raw_if.get("if_cue") or f"出发前往{dest}前 15 分钟看一眼天气与实时到站")
        if origin and origin != "出发地":
            cue_text = cue_text.replace("出发城市", origin)
        if_then = {
            "cue": cue_text,
            "action": str(raw_if.get("action") or raw_if.get("then_action") or f"核对「{top_mode}」的路线和时间，确认合适后再出发"),
            "fallback": str(raw_if.get("fallback") or raw_if.get("fallback_action") or "条件变化时先核对安全和班次，必要时重新规划"),
        }

        if "立即切换至" in if_then["fallback"]:
            if_then["fallback"] = "条件变化时先核对实时天气与班次，必要时回到对话重新规划。"

        rid = report_id or f"trv-{uuid.uuid4().hex[:10]}"
        tpl = self._env.get_template("travel_plan_report.html")
        arrival = trip.get("arrival_plan") or {}
        inbound = []
        if arrival.get("status") == "verified" and arrival.get("origin_kind") != "current":
            for idx in _eligible_route_indexes(arrival, excluded)[:8]:
                route = arrival["routes"][idx]
                instructions = (x.get("instruction") if isinstance(x, dict) else x for x in (route.get("steps") or [])[:24])
                inbound.append(dict(mode=route.get("type"), line=route.get("line") or route.get("description"),
                                    duration=number(route.get("duration_min")), cost=number(route.get("cost_yuan")),
                                    carbon=route_label(route), steps=[x[:180] for x in instructions if isinstance(x,str) and x.strip()]))
        html = tpl.render(arrival=arrival, inbound=inbound,
            title=title,
            generated_at=datetime.now().strftime("%Y-%m-%d %H:%M"),
            weather_text=weather_text,
            report_id=rid,
            top=top, days=days, itinerary=is_itinerary, comparable=comparable,
            platform=plat, gates=gates_view, verified=all_passed,
            belief_badges=belief_badges, sliders=sliders,
            stage=stage,
            adaptive_diff=adaptive_diff_ctx,
            if_then=if_then,
            routes=routes_view,
            has_difficulty=bool(raw_diff),
        )
        audit = audit_html_artifact(html)
        return html, audit.to_dict()


__all__ = ["TravelHTMLReporter"]
