"""Explainable multi-attribute utility scoring across Household Energy & Travel.

Mathematical contract (approved D2, answering thesis review items 02 & 07):
  1. Feasibility filtering (F \\ B0 \\ C_active) is strictly separated from preference ranking.
  2. Within the feasible set A_elig, each candidate a is scored by:
         S(a | W) = sum_{j in {cost, carbon, comfort, effort}} w_j * x_tilde_j(a)
     where w in Delta^3 are normalized preference weights and x_tilde_j(a) in [0, 1].
  3. Missing quantification is NEVER treated as zero savings:
     - Unquantified cost/carbon axes are marked None in `raw_attributes` and tagged
       `quantification_status='qualitative_only'`.
     - During weighted aggregation, an unquantified axis receives a conservative
       unverified neutral prior (0.20) rather than full renormalization onto comfort/effort,
       preventing qualitative items from falsely outranking verified high-CO2/CNY actions
       when the user explicitly prioritizes carbon or money.
  4. `ranking_mode` supports fair thesis ablation on the exact same feasible pool:
     - 'utility_v2'   : full multi-attribute utility S(a | W) (new default)
     - 'equal_weight' : uniform w = [0.25, 0.25, 0.25, 0.25]
     - 'rule_v1'      : legacy planner rule (money -> -cny; all others -> difficulty, id)
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from user_profile.belief_ledger import (
    PRIORITY_WEIGHT_PRESETS,
    WEIGHT_AXES,
    BeliefProjection,
    normalize_weights,
    weights_for_priority,
)

RANKING_MODES = frozenset({"utility_v2", "equal_weight", "rule_v1"})

# Neutral prior assigned ONLY during composite scoring when a quantifiable axis
# lacks verified data (never displayed as 0 savings; qualitative items are separated).
UNVERIFIED_NEUTRAL_PRIOR = 0.20

# Comfort-preservation scores (1.0 = zero thermal/routine comfort loss; lower = noticeable tradeoff).
ACTION_COMFORT_SCORES: Dict[str, float] = {
    "ac_clean_filter": 1.00,
    "fridge_temp_setting": 1.00,
    "unplug_standby": 0.95,
    "led_replace_incandescent": 1.00,
    "water_repair_drip": 1.00,
    "water_low_flow_shower": 0.85,
    "toilet_dual_flush": 0.95,
    "gas_stove_pot_match": 1.00,
    "gas_stove_flame_adjust": 1.00,
    "gas_water_heater_insulation": 1.00,
    "washer_full_load": 0.85,
    "dishwasher_off_peak": 0.85,
    "water_heater_off_peak": 0.85,
    "rice_cooker_insulation": 0.85,
    "range_hood_short_use": 0.80,
    "water_bathing_shorter": 0.35,
    "ac_temp_up_1c": 0.25,
    "water_heater_temp_down": 0.30,
    "electric_heater_temp": 0.25,
}

# Whether an action can be done independently ("solo") or requires household coordination ("shared").
# Used by Pillar 3 when user reports 'family' barrier.
ACTION_AUTONOMY_SCOPE: Dict[str, str] = {
    "ac_clean_filter": "solo",
    "fridge_temp_setting": "solo",
    "unplug_standby": "solo",
    "led_replace_incandescent": "solo",
    "water_repair_drip": "solo",
    "water_low_flow_shower": "shared",
    "toilet_dual_flush": "solo",
    "gas_stove_pot_match": "solo",
    "gas_stove_flame_adjust": "solo",
    "gas_water_heater_insulation": "solo",
    "washer_full_load": "shared",
    "dishwasher_off_peak": "shared",
    "water_heater_off_peak": "shared",
    "rice_cooker_insulation": "solo",
    "range_hood_short_use": "solo",
    "water_bathing_shorter": "solo",
    "ac_temp_up_1c": "shared",
    "water_heater_temp_down": "shared",
    "electric_heater_temp": "shared",
}

# Gentle step-down micro-variants when user reports 'comfort' barrier or lapse.
ACTION_STEP_DOWN_VARIANTS: Dict[str, str] = {
    "ac_temp_up_1c": "仅在入睡后或人离开房间前30分钟开启定时/微调0.5~1°C，白天保持舒适温度。",
    "water_bathing_shorter": "先从本周选2次淋浴各缩短30秒开始，体感不适随时恢复原时长。",
    "water_heater_temp_down": "保持洗澡水温舒适，仅检查闲置时段是否可关闭持续保温。",
    "electric_heater_temp": "保持人在房内时舒适取暖，仅在离房超过20分钟时调低档位。",
    "washer_full_load": "优先合并非贴身外衣/床品，贴身或急需衣物照常单独洗。",
}

# Travel mode -> target canonical key mapping for scoped constraints.
_TRAVEL_TYPE_TO_TARGET: Dict[str, str] = {
    "骑行": "cycling",
    "步行": "walking",
    "公交": "transit",
    "地铁": "transit",
    "公交+地铁": "transit",
    "公共交通": "transit",
    "自驾": "driving",
    "驾车": "driving",
    "打车": "driving",
}


# Ongoing behavioral friction multiplier (Starke et al. effort-cost distinction:
# one-time setup/check << weekly routine adjustment << daily repeated habit change).
ACTION_FREQUENCY_EASE: Dict[str, float] = {
    "fridge_temp_setting": 1.00,       # one-time 2-min check
    "led_replace_incandescent": 0.90,  # one-time replacement
    "water_low_flow_shower": 0.85,     # one-time fixture swap
    "toilet_dual_flush": 0.95,         # passive hardware habit
    "water_repair_drip": 0.90,         # one-time fix
    "ac_clean_filter": 0.55,           # requires breaker-off, panel disassembly & washing
    "water_heater_off_peak": 0.96,     # one-time timer button press
    "unplug_standby": 0.82,            # simple switch-off routine
    "washer_full_load": 0.78,          # weekly laundry batching
    "dishwasher_off_peak": 0.85,       # timer press
    "gas_stove_pot_match": 0.85,       # passive pot selection
    "gas_stove_flame_adjust": 0.80,    # cooking check
    "gas_water_heater_insulation": 0.80,
    "range_hood_short_use": 0.75,
    "rice_cooker_insulation": 0.72,
    "ac_temp_up_1c": 0.62,             # repeated daily thermal habit
    "water_bathing_shorter": 0.55,     # daily 365x behavioral self-control
    "water_heater_temp_down": 0.65,
    "electric_heater_temp": 0.62,
}


def _effort_score(difficulty: Any, action_id: str = "") -> float:
    try:
        d = int(difficulty)
    except (TypeError, ValueError):
        d = 2
    base = 1.00 if d <= 1 else (0.65 if d == 2 else 0.30)
    freq = ACTION_FREQUENCY_EASE.get(action_id, 0.80)
    return round(0.55 * base + 0.45 * freq, 4)


def _get(obj: Any, key: str, default: Any = None) -> Any:
    return obj.get(key, default) if isinstance(obj, Mapping) else getattr(obj, key, default)


@dataclass
class ScoredCandidate:
    action_id: str
    utility_score: float
    rank: int
    quantification_status: str  # "quantified" | "partial_quantified" | "qualitative_only"
    normalized_attributes: Dict[str, float]
    raw_attributes: Dict[str, Any]
    attribute_contributions: Dict[str, float]
    autonomy_scope: str = "solo"
    rationale: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ScoringResult:
    ranking_mode: str
    priority: str
    weights: Dict[str, float]
    ordered_ids: List[str]
    scored: List[ScoredCandidate]
    quantified_ids: List[str]
    qualitative_only_ids: List[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ranking_mode": self.ranking_mode,
            "priority": self.priority,
            "weights": dict(self.weights),
            "ordered_ids": list(self.ordered_ids),
            "quantified_ids": list(self.quantified_ids),
            "qualitative_only_ids": list(self.qualitative_only_ids),
            "scored": [s.to_dict() for s in self.scored],
        }


def score_energy_actions(
    actions: Sequence[Any],
    *,
    priority: str = "balanced",
    weights: Optional[Mapping[str, float]] = None,
    ranking_mode: str = "utility_v2",
    solo_only_boost: bool = False,
    comfort_step_down_penalty: bool = False,
    max_difficulty: Optional[int] = None,
) -> Tuple[List[Any], ScoringResult]:
    """Score and sort feasible household energy actions with full attribution transparency."""
    if ranking_mode not in RANKING_MODES:
        raise ValueError(f"unsupported ranking_mode: {ranking_mode!r}")

    items = list(actions)
    if ranking_mode == "equal_weight":
        eff_weights = dict(PRIORITY_WEIGHT_PRESETS["balanced"])
    elif weights is not None:
        eff_weights = normalize_weights(weights, fallback=priority)
    else:
        eff_weights = weights_for_priority(priority)

    if not items:
        return [], ScoringResult(ranking_mode, priority, eff_weights, [], [], [], [])

    # Legacy rule_v1 ablation arm: exact pre-upgrade planner.py:262-265 sort
    if ranking_mode == "rule_v1":
        if priority == "money":
            ordered = sorted(
                items,
                key=lambda a: (-float(_get(a, "estimated_saving_cny", 0.0) or 0.0),
                               int(_get(a, "difficulty", 2) or 2),
                               str(_get(a, "id", ""))),
            )
        else:
            ordered = sorted(
                items,
                key=lambda a: (int(_get(a, "difficulty", 2) or 2), str(_get(a, "id", ""))),
            )
        scored_rows: List[ScoredCandidate] = []
        q_ids, qual_ids = [], []
        for idx, act in enumerate(ordered, 1):
            aid = str(_get(act, "id", ""))
            qfields = set(_get(act, "quantified_fields", []) or [])
            has_cny = "estimated_saving_cny" in qfields
            has_co2 = "estimated_saving_co2_kg" in qfields
            qstatus = "quantified" if (has_cny and has_co2) else ("partial_quantified" if (has_cny or has_co2) else "qualitative_only")
            (q_ids if qstatus != "qualitative_only" else qual_ids).append(aid)
            scored_rows.append(ScoredCandidate(
                action_id=aid,
                utility_score=round(1.0 / idx, 4),
                rank=idx,
                quantification_status=qstatus,
                normalized_attributes={},
                raw_attributes={
                    "saving_cny": _get(act, "estimated_saving_cny") if has_cny else None,
                    "saving_co2_kg": _get(act, "estimated_saving_co2_kg") if has_co2 else None,
                    "difficulty": _get(act, "difficulty"),
                },
                attribute_contributions={},
                autonomy_scope=ACTION_AUTONOMY_SCOPE.get(aid, "solo"),
                rationale="rule_v1 baseline ordering",
            ))
        return ordered, ScoringResult(ranking_mode, priority, eff_weights, [s.action_id for s in scored_rows], scored_rows, q_ids, qual_ids)

    # Compute normalization maxima strictly over actions WITH verified quantified_fields
    quant_cny_vals = []
    quant_co2_vals = []
    for act in items:
        qfields = set(_get(act, "quantified_fields", []) or [])
        if "estimated_saving_cny" in qfields:
            val = float(_get(act, "estimated_saving_cny", 0.0) or 0.0)
            if val > 0:
                quant_cny_vals.append(val)
        if "estimated_saving_co2_kg" in qfields:
            val = float(_get(act, "estimated_saving_co2_kg", 0.0) or 0.0)
            if val > 0:
                quant_co2_vals.append(val)

    max_cny = max(quant_cny_vals) if quant_cny_vals else 1.0
    max_co2 = max(quant_co2_vals) if quant_co2_vals else 1.0

    scored_pairs: List[Tuple[float, int, str, Any, ScoredCandidate]] = []
    for act in items:
        aid = str(_get(act, "id", ""))
        qfields = set(_get(act, "quantified_fields", []) or [])
        has_cny = "estimated_saving_cny" in qfields
        has_co2 = "estimated_saving_co2_kg" in qfields

        raw_cny = float(_get(act, "estimated_saving_cny", 0.0) or 0.0) if has_cny else None
        raw_co2 = float(_get(act, "estimated_saving_co2_kg", 0.0) or 0.0) if has_co2 else None
        raw_comfort = ACTION_COMFORT_SCORES.get(aid, 0.80)
        raw_effort = _effort_score(_get(act, "difficulty", 2), aid)
        autonomy = ACTION_AUTONOMY_SCOPE.get(aid, "solo")

        # Normalize verified cost/carbon into [0.25, 1.0] so verified positive savings
        # strictly beat unverified neutral prior (0.20) on quantified-dominant goals.
        norm_cost = (0.25 + 0.75 * min(1.0, raw_cny / max_cny)) if raw_cny is not None else UNVERIFIED_NEUTRAL_PRIOR
        norm_carbon = (0.25 + 0.75 * min(1.0, raw_co2 / max_co2)) if raw_co2 is not None else UNVERIFIED_NEUTRAL_PRIOR
        norm_comfort = raw_comfort * (0.75 if (comfort_step_down_penalty and raw_comfort < 0.5) else 1.0)
        norm_effort = raw_effort

        norm_attrs = {
            "cost": round(norm_cost, 4),
            "carbon": round(norm_carbon, 4),
            "comfort": round(norm_comfort, 4),
            "effort": round(norm_effort, 4),
        }
        contribs = {
            axis: round(eff_weights[axis] * norm_attrs[axis], 4)
            for axis in WEIGHT_AXES
        }
        total_score = sum(contribs.values())

        # Optional Pillar 3 barrier-closed-loop boost for 'family' barrier (prefer solo actions)
        if solo_only_boost and autonomy == "solo":
            total_score += 0.12
        elif solo_only_boost and autonomy == "shared":
            total_score -= 0.12

        # Wave 3 Level 3 RSI: Upstream adaptive difficulty gating (soft penalty for actions above max_difficulty)
        difficulty_gated = False
        if max_difficulty is not None:
            try:
                _act_diff = int(_get(act, "difficulty", 2) or 2)
                _cap = int(max_difficulty)
                if _act_diff > _cap:
                    total_score -= 0.18 * (_act_diff - _cap)
                    difficulty_gated = True
            except (TypeError, ValueError):
                pass

        total_score = round(max(0.0, min(1.0, total_score)), 4)

        if has_cny and has_co2:
            qstatus = "quantified"
        elif has_cny or has_co2:
            qstatus = "partial_quantified"
        else:
            qstatus = "qualitative_only"

        # Explain dominant contributor cleanly
        top_axis = max(WEIGHT_AXES, key=lambda ax: contribs[ax])
        axis_cn = {"cost": "节费收益", "carbon": "可比减排", "comfort": "舒适保持", "effort": "低摩擦易执行"}[top_axis]
        rationale = f"综合效用 {total_score:.3f}（主要贡献：{axis_cn} {contribs[top_axis]:.3f}）"
        if difficulty_gated:
            rationale += "；超出当前适应难度阶梯，已温和后置"
        if qstatus == "qualitative_only":
            rationale += "；缺可比量化基线，按定性建议单列参考"

        cand = ScoredCandidate(
            action_id=aid,
            utility_score=total_score,
            rank=0,
            quantification_status=qstatus,
            normalized_attributes=norm_attrs,
            raw_attributes={
                "saving_cny": raw_cny,
                "saving_co2_kg": raw_co2,
                "comfort_score": raw_comfort,
                "difficulty": _get(act, "difficulty", 2),
            },
            attribute_contributions=contribs,
            autonomy_scope=autonomy,
            rationale=rationale,
        )
        # Tie-breaker: higher utility -> quantified before qualitative -> lower difficulty -> deterministic id
        q_tier = 0 if qstatus != "qualitative_only" else 1
        scored_pairs.append((-total_score, q_tier, int(_get(act, "difficulty", 2) or 2), aid, act, cand))

    scored_pairs.sort(key=lambda row: (row[0], row[1], row[2], row[3]))

    ordered_actions: List[Any] = []
    scored_list: List[ScoredCandidate] = []
    quantified_ids: List[str] = []
    qualitative_ids: List[str] = []

    for rank_idx, (_, _, _, _, act, cand) in enumerate(scored_pairs, 1):
        cand.rank = rank_idx
        ordered_actions.append(act)
        scored_list.append(cand)
        if cand.quantification_status == "qualitative_only":
            qualitative_ids.append(cand.action_id)
        else:
            quantified_ids.append(cand.action_id)

    return ordered_actions, ScoringResult(
        ranking_mode=ranking_mode,
        priority=priority,
        weights=eff_weights,
        ordered_ids=[c.action_id for c in scored_list],
        scored=scored_list,
        quantified_ids=quantified_ids,
        qualitative_only_ids=qualitative_ids,
    )


def travel_weights_from_belief(
    projection: Optional[BeliefProjection] = None,
    *,
    priority: Optional[str] = None,
) -> Dict[str, float]:
    """Map 4D preference weights [cost, carbon, comfort, effort] onto travel route axes.

    Travel axes: {carbon, cost, duration, weather} (compatible with TravelPlanningTool._recommend_route).
    """
    if projection is not None:
        w = projection.effective_weights
    elif priority:
        w = weights_for_priority(priority)
    else:
        return {"carbon": 0.4, "cost": 0.2, "duration": 0.2, "weather": 0.2}

    raw = {
        "carbon": float(w.get("carbon", 0.25)),
        "cost": float(w.get("cost", 0.25)),
        # Faster/less-effort maps to duration; comfort maps strongly to weather & walk/transfer ease
        "duration": round(0.65 * float(w.get("effort", 0.25)) + 0.35 * float(w.get("comfort", 0.25)), 4),
        "weather": round(0.65 * float(w.get("comfort", 0.25)) + 0.35 * float(w.get("effort", 0.25)), 4),
    }
    total = sum(raw.values()) or 1.0
    out = {k: round(v / total, 4) for k, v in raw.items()}
    drift = round(1.0 - sum(out.values()), 4)
    if drift:
        top = max(out, key=lambda k: out[k])
        out[top] = round(out[top] + drift, 4)
    return out


def _extract_walk_km(route: Mapping[str, Any]) -> Optional[float]:
    rtype = str(route.get("type") or "")
    if rtype == "步行":
        dist = route.get("distance_km")
        return float(dist) if dist is not None else None
    walk_m = route.get("walking_m") or route.get("walk_distance_m")
    if walk_m is not None:
        try:
            return round(float(walk_m) / 1000.0, 3)
        except (TypeError, ValueError):
            pass
    line = str(route.get("line") or "")
    m = re.search(r"步行(\d+(?:\.\d+)?)\s*(米|公里|km)", line, re.I)
    if m:
        val = float(m.group(1))
        return round(val / 1000.0, 3) if m.group(2) == "米" else val
    return None


def _normalize_travel_weights(raw: Mapping[str, float]) -> Dict[str, float]:
    """Map mixer/saved travel weights (cost/carbon/time/comfort or duration/weather) to route axes."""
    mapped = {
        "carbon": float(raw.get("carbon", 0.0) or 0.0),
        "cost": float(raw.get("cost", 0.0) or 0.0),
        "duration": float(raw.get("duration", raw.get("time", 0.0)) or 0.0),
        "weather": float(raw.get("weather", raw.get("comfort", 0.0)) or 0.0),
    }
    mapped = {k: max(0.0, v) for k, v in mapped.items()}
    total = sum(mapped.values())
    if total <= 0:
        return travel_weights_from_belief(None)
    out = {k: round(v / total, 4) for k, v in mapped.items()}
    drift = round(1.0 - sum(out.values()), 4)
    if drift:
        top = max(out, key=lambda k: out[k])
        out[top] = round(out[top] + drift, 4)
    return out


def score_travel_routes(
    routes: Sequence[Dict[str, Any]],
    *,
    projection: Optional[BeliefProjection] = None,
    weather: Optional[Mapping[str, Any]] = None,
    priority: Optional[str] = None,
    weights: Optional[Mapping[str, float]] = None,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    """Apply scoped travel constraints (F & C_active) and personalized weights (W) to route candidates.

    Returns (eligible_routes, excluded_records, metadata).
    """
    excluded: List[Dict[str, Any]] = []
    eligible: List[Dict[str, Any]] = []

    active_exclusions = projection.active_exclusions if projection else {}
    active_facts = projection.active_facts if projection else {}
    max_walk_ev = active_facts.get("max_walk_km")
    max_walk_km = float(max_walk_ev.value) if (max_walk_ev and isinstance(max_walk_ev.value, (int, float))) else None
    has_bike_ev = active_facts.get("has_bike")
    has_bike = has_bike_ev.value if has_bike_ev is not None else None

    if weights is not None:
        eff_weights = _normalize_travel_weights(weights)
    else:
        eff_weights = travel_weights_from_belief(projection, priority=priority)
    weights = eff_weights

    from agent.travel.outdoor import restriction
    outdoor_reason = restriction((weather or {}).get("outdoor"))
    for raw in routes:
        route = dict(raw)
        rtype = str(route.get("type") or "")
        target = _TRAVEL_TYPE_TO_TARGET.get(rtype, rtype)
        if outdoor_reason and rtype in ("骑行", "步行"):
            excluded.append({"route_type": rtype, "target": target, "reason": outdoor_reason,
                             "scope_type": "weather", "valid_until": None, "undo_event_id": None})
            continue

        # 1. Active scoped constraint exclusion (e.g., rain/temporary knee injury/standing dislike)
        if target in active_exclusions:
            ev = active_exclusions[target]
            excluded.append({
                "route_type": rtype,
                "target": target,
                "reason": f"scoped_constraint:{ev.attribution}",
                "scope_type": ev.scope_type,
                "valid_until": ev.valid_until,
                "condition": ev.condition,
                "undo_event_id": ev.event_id,
            })
            continue

        # 2. Personal walking limit (objective fact F)
        walk_km = _extract_walk_km(route)
        if max_walk_km is not None and walk_km is not None and walk_km > max_walk_km:
            excluded.append({
                "route_type": rtype,
                "target": "walking",
                "reason": f"exceeds_personal_max_walk_km({walk_km:.2f}>{max_walk_km:.2f})",
                "scope_type": "standing",
                "valid_until": None,
                "undo_event_id": max_walk_ev.event_id if max_walk_ev else None,
            })
            continue

        # 3. Resource fact note (no personal bike -> do not treat as dislike; note shared bike)
        if target == "cycling" and has_bike is False:
            route["resource_note"] = "画像记录家中无自有自行车，此方案按共享单车可行性参考。"

        eligible.append(route)

    # Multi-attribute personalized scoring on eligible routes
    known_carbons = [float(r["carbon_kg"]) for r in eligible if r.get("carbon_kg") is not None]
    max_c = max(known_carbons) if known_carbons and max(known_carbons) > 0 else 1.0
    known_costs = [float(r["cost_yuan"]) for r in eligible if r.get("cost_yuan") is not None]
    max_cost = max(known_costs) if known_costs and max(known_costs) > 0 else 1.0
    max_dur = max((float(r.get("duration_min") or 0.0) for r in eligible), default=1.0) or 1.0

    from agent.travel.plan_check import evaluate_cycling_weather
    _cyc_ok, _ = evaluate_cycling_weather(weather)
    bad_weather = (_cyc_ok is False) or bool(
        weather and any(k in str(weather.get("condition") or weather.get("description") or "") for k in ("雨", "雪", "雷", "台风", "暴"))
    )

    for r in eligible:
        if r.get("carbon_kg") is None:
            c_score = None
        elif len(known_carbons) == 1:
            c_score = 0.75
        else:
            c_score = 0.25 + 0.75 * (1.0 - float(r["carbon_kg"]) / max_c)
        if r.get("cost_yuan") is None:
            cost_score = UNVERIFIED_NEUTRAL_PRIOR
        elif len(known_costs) == 1:
            cost_score = 0.75
        else:
            cost_score = 0.25 + 0.75 * (1.0 - float(r["cost_yuan"]) / max_cost)
        dur_score = 0.15 + 0.85 * (1.0 - float(r.get("duration_min") or 0.0) / max_dur)
        w_pen = 0.85 if (bad_weather and r.get("type") in ("骑行", "步行")) else 0.0
        # Physical exertion & fatigue-safety comfort penalties
        dist_km = float(r.get("distance_km") or 0.0)
        dur_min = float(r.get("duration_min") or 0.0)
        if r.get("type") == "骑行" and dist_km > 3.0:
            w_pen = min(1.0, w_pen + 0.35)
        elif r.get("type") == "步行" and dist_km > 1.5:
            w_pen = min(1.0, w_pen + 0.45)
        elif r.get("type") in ("自驾", "驾车") and (dur_min >= 480.0 or dist_km >= 500.0):
            # Ultra-long solo driving (>=8h or >=500km) carries severe fatigue-driving & carbon risk
            w_pen = min(1.0, w_pen + 0.70)
        w_score = 1.0 - w_pen

        dims = {"carbon": c_score, "cost": cost_score, "duration": dur_score, "weather": w_score}
        eff = {k: round(weights[k], 4) for k in dims}
        score = sum(
            (float(v) if v is not None else UNVERIFIED_NEUTRAL_PRIOR) * eff[k]
            for k, v in dims.items()
        )

        r["personalized_score"] = round(score, 4)
        r["score"] = round(score, 3)
        r["effective_weights"] = eff
        r["score_breakdown"] = {k: (None if v is None else round(v, 2)) for k, v in dims.items()}

    eligible.sort(key=lambda r: (-float(r.get("personalized_score", 0.0)), float(r.get("duration_min") or 0.0)))

    meta = {
        "weights": weights,
        "priority": projection.effective_priority if projection else (priority or "balanced"),
        "max_walk_km": max_walk_km,
        "expired_or_lifted": list(projection.expired_or_lifted_constraints) if projection else [],
    }
    return eligible, excluded, meta


def _project_trust_region_simplex(
    candidate: Mapping[str, float],
    anchor: Mapping[str, float],
    *,
    trust_radius: float = 0.15,
    min_axis: float = 0.05,
    max_axis: float = 0.70,
) -> Dict[str, float]:
    """Project weight vector onto B_inf(anchor, trust_radius) intersect [min_axis, max_axis]^4 intersect Delta^3."""
    bounds = {
        ax: (
            max(min_axis, float(anchor.get(ax, 0.25)) - trust_radius),
            min(max_axis, float(anchor.get(ax, 0.25)) + trust_radius),
        )
        for ax in WEIGHT_AXES
    }
    w = {
        ax: max(bounds[ax][0], min(bounds[ax][1], float(candidate.get(ax, 0.25))))
        for ax in WEIGHT_AXES
    }
    # Iterative water-filling projection onto sum(w) == 1.0 within box bounds
    for _ in range(16):
        total = sum(w.values())
        diff = 1.0 - total
        if abs(diff) < 1e-6:
            break
        free = [
            ax for ax in WEIGHT_AXES
            if (diff > 0 and w[ax] < bounds[ax][1] - 1e-9) or (diff < 0 and w[ax] > bounds[ax][0] + 1e-9)
        ]
        if not free:
            break
        step = diff / len(free)
        for ax in free:
            w[ax] = max(bounds[ax][0], min(bounds[ax][1], w[ax] + step))
    total = sum(w.values()) or 1.0
    return {ax: round(w[ax] / total, 4) for ax in WEIGHT_AXES}


def _energy_action_feature_vec(action_id: str) -> Dict[str, float]:
    """Deterministic normalized attribute vector phi(a) in [0,1]^4 for Plackett-Luce updates."""
    comfort = ACTION_COMFORT_SCORES.get(action_id, 0.80)
    effort = _effort_score(2, action_id)
    # High-impact energy-saving actions vs low-effort habits
    high_saving = action_id in ("ac_temp_up_1c", "led_replace_incandescent", "water_heater_off_peak", "unplug_standby", "washer_full_load")
    cost_f = 0.85 if high_saving else 0.45
    carbon_f = 0.85 if high_saving else 0.45
    return {"cost": cost_f, "carbon": carbon_f, "comfort": comfort, "effort": effort}


def _travel_mode_feature_vec(mode: str) -> Dict[str, float]:
    """Wave 10B (RQ2): Deterministic normalized attribute vector over [carbon, cost, duration, weather] for Travel."""
    m = str(mode or "").strip()
    table = {
        "步行": {"carbon": 1.00, "cost": 1.00, "duration": 0.25, "weather": 0.30},
        "骑行": {"carbon": 1.00, "cost": 0.95, "duration": 0.55, "weather": 0.35},
        "共享单车": {"carbon": 1.00, "cost": 0.90, "duration": 0.55, "weather": 0.35},
        "地铁": {"carbon": 0.85, "cost": 0.80, "duration": 0.80, "weather": 0.95},
        "公交": {"carbon": 0.80, "cost": 0.85, "duration": 0.60, "weather": 0.85},
        "公共交通": {"carbon": 0.85, "cost": 0.80, "duration": 0.75, "weather": 0.90},
        "公共交通（含铁路）": {"carbon": 0.85, "cost": 0.70, "duration": 0.80, "weather": 0.95},
        "驾车": {"carbon": 0.15, "cost": 0.25, "duration": 0.90, "weather": 1.00},
        "打车": {"carbon": 0.15, "cost": 0.15, "duration": 0.90, "weather": 1.00},
    }
    return dict(table.get(m, {"carbon": 0.50, "cost": 0.50, "duration": 0.50, "weather": 0.50}))


def learn_online_preference_weights(
    user_id: str,
    domain: str,
    base_weights: Mapping[str, float],
    *,
    ledger: Any = None,
    eta: float = 0.08,
    beta: float = 4.0,
    trust_radius: float = 0.15,
    min_axis: float = 0.05,
    max_axis: float = 0.70,
    enabled: Optional[bool] = None,
) -> Tuple[Dict[str, float], Dict[str, Any]]:
    """Wave 3 Level 1 RSI: Bounded Projected Plackett-Luce Online Preference Weight Learning.

    Updates soft attribute weights from closed ExposureChoiceLedger choices while enforcing:
      - Feature flag GREEN_AGENT_RSI_ONLINE_PREF ('on' by default; set 'off' for RQ2 ablation)
      - Trust-region box clamp |w_i - w0_i| <= trust_radius (0.15) & [0.05, 0.70] simplex invariant
      - Never overrides hard constraints or explicit user slider overrides.
    """
    import math
    import os

    axes = ("carbon", "cost", "duration", "weather") if domain == "travel" else WEIGHT_AXES
    feat_fn = _travel_mode_feature_vec if domain == "travel" else _energy_action_feature_vec
    anchor = {ax: float(base_weights.get(ax, 0.25)) for ax in axes}
    is_enabled = enabled if enabled is not None else (
        os.getenv("GREEN_AGENT_RSI_ONLINE_PREF", "on").strip().lower() != "off"
    )
    audit: Dict[str, Any] = {
        "enabled": is_enabled,
        "applied": False,
        "sample_count": 0,
        "base_weights": dict(anchor),
        "learned_weights": dict(anchor),
        "l1_shift": 0.0,
        "trust_region_radius": trust_radius,
    }
    if not is_enabled or not user_id:
        return anchor, audit

    try:
        if ledger is None:
            from agent.decision.exposure_ledger import ExposureChoiceLedger
            ledger = ExposureChoiceLedger()
        records = ledger.list_records(str(user_id), domain=domain, limit=30)
    except Exception:
        return anchor, audit

    chosen_records = [
        r for r in reversed(records)
        if getattr(r, "choice_status", "") == "chosen"
        and getattr(r, "selected_ids", None)
        and len(getattr(r, "shown_top_k", None) or getattr(r, "feasible", None) or []) >= 2
    ]
    if not chosen_records:
        return anchor, audit

    w = dict(anchor)
    applied_samples = 0
    for rec in chosen_records:
        pool = list(rec.shown_top_k or rec.feasible or [])
        chosen_id = str(rec.selected_ids[0])
        if chosen_id not in pool:
            continue
        feats = {aid: feat_fn(str(aid)) for aid in pool}
        logits = {aid: beta * sum(w[ax] * feats[aid][ax] for ax in axes) for aid in pool}
        max_l = max(logits.values())
        exps = {aid: math.exp(logits[aid] - max_l) for aid in pool}
        z = sum(exps.values()) or 1.0
        probs = {aid: exps[aid] / z for aid in pool}
        expected_phi = {
            ax: sum(probs[aid] * feats[aid][ax] for aid in pool)
            for ax in axes
        }
        chosen_phi = feats[chosen_id]
        raw_next = {
            ax: w[ax] + eta * (chosen_phi[ax] - expected_phi[ax])
            for ax in axes
        }
        if domain == "travel":
            # Same box trust-region projection on travel axes
            bounds = {ax: (max(min_axis, anchor[ax] - trust_radius), min(max_axis, anchor[ax] + trust_radius)) for ax in axes}
            w = {ax: max(bounds[ax][0], min(bounds[ax][1], raw_next[ax])) for ax in axes}
            for _ in range(16):
                diff = 1.0 - sum(w.values())
                if abs(diff) < 1e-6:
                    break
                free = [ax for ax in axes if (diff > 0 and w[ax] < bounds[ax][1] - 1e-9) or (diff < 0 and w[ax] > bounds[ax][0] + 1e-9)]
                if not free:
                    break
                step = diff / len(free)
                for ax in free:
                    w[ax] = max(bounds[ax][0], min(bounds[ax][1], w[ax] + step))
            tot = sum(w.values()) or 1.0
            w = {ax: round(w[ax] / tot, 4) for ax in axes}
        else:
            w = _project_trust_region_simplex(
                raw_next, anchor, trust_radius=trust_radius, min_axis=min_axis, max_axis=max_axis
            )
        applied_samples += 1

    if applied_samples > 0:
        l1 = round(sum(abs(w[ax] - anchor[ax]) for ax in axes), 4)
        audit.update({
            "applied": True,
            "sample_count": applied_samples,
            "learned_weights": dict(w),
            "l1_shift": l1,
        })
    return w, audit


__all__ = [
    "RANKING_MODES",
    "UNVERIFIED_NEUTRAL_PRIOR",
    "ACTION_COMFORT_SCORES",
    "ACTION_AUTONOMY_SCOPE",
    "ACTION_STEP_DOWN_VARIANTS",
    "ScoredCandidate",
    "ScoringResult",
    "score_energy_actions",
    "score_travel_routes",
    "travel_weights_from_belief",
    "learn_online_preference_weights",
]
