"""
P12.1: 节能规划器 — EnergyPlanner

严格无幻觉:每个 action 都从 APPLIANCE_SAVINGS 模板生成,
数值字段直接复用 source_ref,绝不二次"创作"数字。

支持:
1. generate_plan(profile) → EnergyPlan (5-10 actions, 每类至少 2 个)
2. generate_today_card(plan) → TodayCard (抽 3 个最容易执行的 + 1 个安全提醒)
3. save_plan / load_plan (落 SQLite,便于 P12.2 路由层调用)

P12 重构 — GUARD 接口契约:
  generate_plan 开头跑 4 个守卫检查;任一失败立即返回 blocked plan:
    GUARD_NO_APPLIANCES  : appliances 全空 / 全 None / 全 ""
    GUARD_UNKNOWN_CITY   : 城市不在 CITY_TIER_PRICING
    GUARD_ZERO_USAGE     : 月费用(电/水/气)全 0 或缺失
    GUARD_EXTREME_VALUES : 参数超出合理区间(负面积/0 人/天价账单)
  blocked plan 字段:status="blocked", blocked=True, warning="GUARD_XXX: ...",
  actions=[]。
"""
from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import uuid
import math
from datetime import datetime, date, timezone
from pathlib import Path
from typing import Dict, List, Optional

from paths import ENERGY_ACTIONS_DB

from .models import (
    HouseholdProfile,
    EnergyAction,
    EnergyPlan,
    TodayCard,
    PlanStatus,
)
from .policies import (
    APPLIANCE_SAVINGS,
    CITY_TIER_PRICING,
    lookup_city_pricing,
)
from .emission_factors import electricity_factor_for
from .variants import annotate_action
from .constraint_application import evaluate_candidates, blocked_application, bind_application

logger = logging.getLogger(__name__)

# ========== 标准守卫常量(契约) ==========
GUARD_UNKNOWN_CITY   = "GUARD_UNKNOWN_CITY"
GUARD_ZERO_USAGE     = "GUARD_ZERO_USAGE"
GUARD_NO_APPLIANCES  = "GUARD_NO_APPLIANCES"
GUARD_EXTREME_VALUES = "GUARD_EXTREME_VALUES"


# 只有**口径明确是"每年"**的基准量才允许折算成钱和碳。
# 其余动作的 saving_kwh_per_action 是"每次做一次"的量(清洗一次滤网、修一次滴漏…),
# 直接当年量会把数字放大好几倍且没有溯源依据 —— 宁可标"暂不估算",不编。
_ANNUAL_BASELINE_ACTIONS = frozenset(
    {"ac_temp_up_1c", "led_replace_incandescent", "unplug_standby", "washer_full_load"}
)

# 2026-10:年度基准量的缩放口径(修"同城同结果")。
# 基准值仍来自知识库/国标(见 APPLIANCE_SAVINGS.source_ref),这里只按家庭参数**等比缩放**,
# 不引入任何新的外部数字。每项 = 取值 + 标定基准 + 人类可读单位。
_SCALE_DIMENSIONS: Dict[str, Dict] = {
    "area": {
        "label": "户内面积", "unit": "㎡", "baseline": 90.0,
        "value": lambda p: p.home_size_sqm,
    },
    "family_size": {
        "label": "常住人口", "unit": "人", "baseline": 3.0,
        "value": lambda p: p.family_size,
    },
    "appliance_count": {
        "label": "已登记电器", "unit": "件", "baseline": 6.0,
        "value": lambda p: len(p.appliances or []),
    },
    "incandescent_count": {
        "label": "白炽灯", "unit": "个", "baseline": 5.0,
        # 画像目前只记"有没有",没记件数:有就按知识库标定的 5 个算。
        "value": lambda p: getattr(p, "incandescent_count", None) or (5 if p.has_incandescent else None),
    },
}

# 系数夹取范围:防止"2000㎡ 别墅"或脏数据把节省量放大到荒谬值。
_SCALE_FACTOR_MIN, _SCALE_FACTOR_MAX = 0.2, 4.0

# 年/月口径判别阈值:居民年用电量不可能只有几百 kWh。
_ANNUAL_THRESHOLD_FLOOR = 600.0


# 家庭画像 → 推荐 action_keys 的映射(每类至少 2 个)
# 关键:不靠 LLM 推断,全部用查表
_PROFILE_TO_ACTIONS: Dict[str, List[str]] = {
    "ac_present": [
        "ac_temp_up_1c",
        "ac_clean_filter",
    ],
    "water_heater_present": [
        "water_heater_off_peak",
        "water_heater_temp_down",
    ],
    "fridge_present": [
        "fridge_temp_setting",
    ],
    "washer_present": [
        "washer_full_load",
    ],
    "lighting": [
        "led_replace_incandescent",
        "unplug_standby",
    ],
    "water_baseline": [
        "water_repair_drip",
        "water_bathing_shorter",
    ],
    "water_upgrade": [
        "water_low_flow_shower",
    ],
    "gas_baseline": [
        "gas_stove_pot_match",
        "gas_stove_flame_adjust",
    ],
    "gas_upgrade": [
        "gas_water_heater_insulation",
    ],
    # P12 任务3: 扩充电器族
    "dishwasher_present": [
        "dishwasher_off_peak",
    ],
    "electric_heater_present": [
        "electric_heater_temp",
    ],
    "range_hood_present": [
        "range_hood_short_use",
    ],
    "rice_cooker_present": [
        "rice_cooker_insulation",
    ],
    "toilet_present": [
        "toilet_dual_flush",
    ],
}

# appliance 关键词 → profile key 的映射
_APPLIANCE_KEYWORD_MAP: Dict[str, str] = {
    "空调": "ac_present",
    "ac": "ac_present",
    "air_conditioner": "ac_present",
    "热水器": "water_heater_present",
    "电热水器": "water_heater_present",
    "water_heater": "water_heater_present",
    "冰箱": "fridge_present",
    "fridge": "fridge_present",
    "冰柜": "fridge_present",
    "洗衣机": "washer_present",
    "washer": "washer_present",
    "灯": "lighting",
    "灯具": "lighting",
    "lighting": "lighting",
    # P12 任务3: 扩充电器关键词
    "洗碗机": "dishwasher_present",
    "dishwasher": "dishwasher_present",
    "电暖器": "electric_heater_present",
    "取暖器": "electric_heater_present",
    "electric_heater": "electric_heater_present",
    "油烟机": "range_hood_present",
    "抽油烟机": "range_hood_present",
    "range_hood": "range_hood_present",
    "电饭煲": "rice_cooker_present",
    "rice_cooker": "rice_cooker_present",
    "马桶": "toilet_present",
    "toilet": "toilet_present",
    "燃气灶": "gas_baseline",
    "gas_stove": "gas_baseline",
}


class EnergyPlanner:
    """节能方案生成器

    使用方式:
        planner = EnergyPlanner()
        plan = planner.generate_plan(profile)
        card = planner.generate_today_card(plan)
        planner.save_plan(plan)   # 落 SQLite
    """

    def __init__(
        self,
        db_path: Optional[Path] = None,
        ranking_transport=None,
        *,
        ranking_mode: Optional[str] = None,
        comfort_soft_preference: Optional[bool] = None,
        tariff_profile: Optional[str] = None,
    ) -> None:
        self.db_path = db_path or ENERGY_ACTIONS_DB
        self.ranking_transport = ranking_transport
        self.ranking_mode = ranking_mode
        self.comfort_soft_preference = comfort_soft_preference
        self.tariff_profile = tariff_profile

    def _effective_ranking_mode(self) -> str:
        mode = (self.ranking_mode or os.environ.get("GREEN_AGENT_RANKING_MODE", "utility_v2")).strip().lower()
        return mode if mode in ("utility_v2", "equal_weight", "rule_v1") else "utility_v2"

    def _comfort_hard_exclude(self, ranking_mode: str) -> bool:
        if self.comfort_soft_preference is not None:
            return not bool(self.comfort_soft_preference)
        env_flag = os.environ.get("GREEN_AGENT_COMFORT_SOFT_PREF")
        if env_flag is not None:
            return env_flag.strip().lower() not in ("1", "true", "yes", "on")
        return ranking_mode == "rule_v1"

    def _lookup_city_pricing(self, city: str):
        pricing = lookup_city_pricing(city)
        profile_mode = (self.tariff_profile or os.environ.get("GREEN_AGENT_TARIFF_PROFILE", "default")).strip().lower()
        if profile_mode == "beijing_drc_2026" and pricing and pricing.city == "beijing":
            from .policies import CityTierPricing, TierPrice
            return CityTierPricing(
                city="beijing",
                city_aliases=list(pricing.city_aliases),
                tiers=[
                    TierPrice("tier1", 0, 0.4883, "1-240 kWh/月(北京市发改委公开居民阶梯一档)"),
                    TierPrice("tier2", 240, 0.5383, "241-400 kWh/月(北京市发改委公开居民阶梯二档)"),
                    TierPrice("tier3", 400, 0.7883, "400+ kWh/月(北京市发改委公开居民阶梯三档)"),
                ],
                source_ref="official:https://fgw.beijing.gov.cn/bmcx/djcx/jzldj/202110/t20211025_2520169.htm(北京市居民生活用电电价表)",
            )
        return pricing

    # ========== 方案生成 ==========

    def generate_plan(
        self,
        profile: HouseholdProfile,
        *,
        belief_projection=None,
        ranking_mode: Optional[str] = None,
        solo_only_boost: bool = False,
        comfort_step_down_penalty: bool = False,
        max_difficulty: Optional[int] = None,
    ) -> EnergyPlan:
        """根据画像生成 5-10 个 action 的方案

        步骤:
          0. 4 个标准 GUARD 检查(任何一条失败 → blocked plan)
          1. 根据 city 查阶梯电价 → 修正节省元数据
          2. 根据 appliances 推节能潜力(查表,不编造)
          3. 拼装 action(每类至少 2 个,确保 5-10 个)
          4. 总节省直接对 actions 求和
        """
        # ===== 0. 守卫检查(按 GUARD_NO_APPLIANCES → GUARD_UNKNOWN_CITY →
        #                GUARD_ZERO_USAGE → GUARD_EXTREME_VALUES 顺序) =====
        blocked_plan = self._check_guards(profile)
        if blocked_plan is not None:
            blocked_plan.constraint_application = blocked_application(blocked_plan.id, blocked_plan.warning)
            logger.info(
                "[planner] blocked plan for user=%s warning=%s",
                profile.user_id, blocked_plan.warning,
            )
            return blocked_plan

        # 1. 阶梯电价(用于后续可能的"高耗电家庭建议错峰"提示)
        city_pricing = self._lookup_city_pricing(profile.city)
        logger.info(
            "[planner] user=%s city=%s pricing=%s",
            profile.user_id, profile.city, city_pricing.city if city_pricing else None,
        )

        # 2. 推 action_keys
        action_keys: List[str] = []
        app_keys = list(dict.fromkeys(self._match_appliance_key(a) for a in profile.appliances if isinstance(a, str) and a))
        baseline_keys = ["water_baseline"]
        if profile.has_incandescent is True:
            action_keys.append("led_replace_incandescent")
        for k in baseline_keys:
            action_keys.extend(_PROFILE_TO_ACTIONS.get(k, []))
        for k in app_keys:
            if k:
                action_keys.extend(_PROFILE_TO_ACTIONS.get(k, []))
        # 去重保序
        seen = set()
        deduped = []
        for ak in action_keys:
            if ak not in seen and ak in APPLIANCE_SAVINGS:
                seen.add(ak)
                deduped.append(ak)
        action_keys = deduped

        # 3. 严格可行性与基线门禁 (F \ B0 \ C_active)
        eff_mode = ranking_mode or self._effective_ranking_mode()
        hard_comfort = self._comfort_hard_exclude(eff_mode)
        action_keys, constraint_application = evaluate_candidates(
            action_keys, profile, comfort_hard_exclude=hard_comfort
        )

        # 4. 拼装 EnergyAction
        actions: List[EnergyAction] = []
        for ak in action_keys:
            saving = APPLIANCE_SAVINGS[ak]
            action = self._action_from_template(ak, saving, profile, city_pricing)
            if ak == "water_bathing_shorter":
                self._estimate_shower(action, profile, city_pricing)
            details = annotate_action(action.to_dict(), profile.to_dict())
            action.fit_reason = details["fit_reason"]
            action.missing_information = details["missing_information"]
            actions.append(action)

        # Layer 2: Multi-attribute utility scoring S(a | W) over [cost, carbon, comfort, effort]
        from agent.decision.scorer import score_energy_actions, learn_online_preference_weights
        use_belief_weights = (
            belief_projection is not None
            and (belief_projection.priority_provenance or {}).get("source") != "default"
            and belief_projection.effective_priority == (profile.priority or "balanced")
        )
        pref_weights = getattr(self, "saved_preference_weights", None)
        if pref_weights is None and use_belief_weights:
            pref_weights = belief_projection.effective_weights
        if pref_weights is None and profile.user_id and eff_mode == "utility_v2":
            from user_profile.belief_ledger import weights_for_priority
            _base_w = weights_for_priority(profile.priority or "balanced")
            _learned_w, _rsi_audit = learn_online_preference_weights(
                profile.user_id, "energy", _base_w
            )
            if _rsi_audit.get("applied"):
                pref_weights = _learned_w
        actions, scoring_result = score_energy_actions(
            actions,
            priority=profile.priority or "balanced",
            weights=pref_weights,
            ranking_mode=eff_mode,
            solo_only_boost=solo_only_boost,
            comfort_step_down_penalty=comfort_step_down_penalty,
            max_difficulty=max_difficulty,
        )
        if eff_mode != "rule_v1":
            scored_by_id = {s.action_id: s.to_dict() for s in scoring_result.scored}
            for act in actions:
                if act.id in scored_by_id:
                    act.personalization_rank = scored_by_id[act.id]

        # Optional semantic ranking only reorders this guarded, code-owned list.
        # Savings values and hard applicability checks remain entirely deterministic.
        from .jev_ranker import rank_actions
        actions, _ranking_applied = rank_actions(actions, profile, transport=self.ranking_transport)

        # 5. 合计
        total_cny = sum(a.estimated_saving_cny for a in actions)
        total_co2 = sum(a.estimated_saving_co2_kg for a in actions)

        # 6. 缩 plan id
        plan_id = f"plan-{uuid.uuid4().hex[:10]}"

        return EnergyPlan(
            id=plan_id,
            user_id=profile.user_id,
            profile_snapshot=profile,
            actions=actions,
            total_estimated_saving_cny=round(total_cny, 2),
            total_estimated_saving_co2_kg=round(total_co2, 2),
            created_at=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            status=PlanStatus.ACTIVE.value,
            constraint_application=bind_application(constraint_application, plan_id=plan_id),
            scoring_summary=scoring_result.to_dict(),
        )

    def _tier_threshold_is_annual(self, city_pricing) -> bool:
        """档位阈值写的是 kWh/年(北京 2520/4800)还是 kWh/月(广州 200/400)。

        数据里没有显式字段,只能按量级判断:居民年用电量不会只有几百 kWh。
        """
        thresholds = []
        for tier in city_pricing.tiers or []:
            try:
                thresholds.append(float(tier.kwh_threshold))
            except (TypeError, ValueError):
                continue
        return bool(thresholds) and max(thresholds) > _ANNUAL_THRESHOLD_FLOOR

    def _pick_electricity_tier(self, profile, city_pricing):
        """按家庭月电费判断落在哪一档电价,不再永远用第一档。

        返回 (unit_price_cny, tier, note)。缺月电费时回落第一档并注明——不猜。
        """
        if not city_pricing or not city_pricing.tiers:
            return None, None, ""
        tiers = city_pricing.tiers
        bill = profile.monthly_electricity_bill
        try:
            bill_value = float(bill) if bill is not None else 0.0
        except (TypeError, ValueError):
            bill_value = 0.0
        if bill_value <= 0:
            return (tiers[0].unit_price_cny, tiers[0],
                    f"未提供月电费，按第一档 {tiers[0].unit_price_cny} 元/kWh 计算")

        annual = self._tier_threshold_is_annual(city_pricing)
        sorted_tiers = sorted(
            tiers,
            key=lambda t: float(t.kwh_threshold) if t.kwh_threshold is not None else 0.0,
        )
        total_bill = bill_value * 12.0 if annual else bill_value
        remaining_bill = total_bill
        chosen = sorted_tiers[0]
        # 按分段阶梯电价精确反演累计电费对应的边际档位，单调无振荡。
        for idx, tier in enumerate(sorted_tiers):
            chosen = tier
            try:
                price_i = float(tier.unit_price_cny)
            except (TypeError, ValueError):
                break
            if price_i <= 0:
                break
            if idx + 1 < len(sorted_tiers):
                try:
                    curr_th = float(tier.kwh_threshold)
                    next_th = float(sorted_tiers[idx + 1].kwh_threshold)
                except (TypeError, ValueError):
                    break
                band_kwh = max(0.0, next_th - curr_th)
                band_cost = band_kwh * price_i
                if remaining_bill <= band_cost + 1e-9:
                    break
                remaining_bill -= band_cost
        return (chosen.unit_price_cny, chosen,
                f"按月电费 {bill_value:g} 元估算落在 {chosen.tier}"
                f"（{chosen.description}，{chosen.unit_price_cny} 元/kWh）")

    def _scale_annual_kwh(self, action_key: str, saving, profile):
        """把知识库的年度基准节电量按家庭参数等比缩放。

        Returns:
            (kwh, note)。缺参数时回落基准值(系数 1.0)并在 note 里说明,不猜。
        """
        base = float(saving.saving_kwh_per_action)
        dimension = getattr(saving, "scales_with", "") or ""
        rule = _SCALE_DIMENSIONS.get(dimension)
        if not rule or base <= 0:
            return base, ""
        try:
            raw = rule["value"](profile)
        except Exception:
            raw = None
        if raw is None:
            return base, f"{rule['label']}未知，按知识库基准量 {base:g} kWh/年 估算"
        try:
            value = float(raw)
        except (TypeError, ValueError):
            return base, f"{rule['label']}无法解析，按知识库基准量 {base:g} kWh/年 估算"
        if value <= 0:
            return base, f"{rule['label']}为 0，按知识库基准量 {base:g} kWh/年 估算"
        baseline = float(rule["baseline"])
        factor = max(_SCALE_FACTOR_MIN, min(_SCALE_FACTOR_MAX, value / baseline))
        return base * factor, (
            f"按{rule['label']} {value:g}{rule['unit']} 缩放"
            f"（基准 {baseline:g}{rule['unit']}，系数 {factor:.2f}）"
        )

    def _action_from_template(self, action_key: str, saving, profile, city_pricing) -> EnergyAction:
        """从 APPLIANCE_SAVINGS 模板构造一个 EnergyAction
        不修改任何数值字段 — 数值 = 政策/标准溯源
        """
        annual = action_key in {"ac_temp_up_1c", "led_replace_incandescent", "unplug_standby", "washer_full_load"}
        descriptions = {
            "ac_temp_up_1c": "制冷时可在保持舒适的前提下尝试调高1°C；制热情景不套用此年度参考量。",
            "ac_clean_filter": "按设备说明书检查和清洁滤网，操作前断电；不套用冰箱标准估算空调节省量。",
            "fridge_temp_setting": "按冰箱说明书检查温度和散热空间，兼顾食物保鲜。",
            "water_heater_off_peak": "只有确认自家峰谷套餐和设备定时功能后，才考虑调整加热时段；错峰不等于省电。",
            "water_heater_temp_down": "按热水器说明书检查适合的运行模式，保留必要的卫生与安全设置，不统一要求降低储水温度。",
            "dishwasher_off_peak": "按说明书合理装载；如有峰谷套餐，可核对适用时段后再安排运行。",
            "range_hood_short_use": "按设备说明书保持足够排烟并清洁油网，不为省电牺牲通风。",
            "rice_cooker_insulation": "按设备说明书安排烹饪与用餐时间，减少不必要的保温，同时保证食物安全。",
            "gas_stove_flame_adjust": "观察燃气灶运行是否正常，异常时停止使用并联系专业人员，不自行拆调燃气部件。",
            "gas_water_heater_insulation": "需要管道保温时先咨询专业人员，勿遮挡排烟、进气和检修部位。",
            "water_repair_drip": "确认存在滴漏后安排维修；未测流量和持续时间前不估算节省量。",
        }
        electricity_factor = electricity_factor_for(profile.city)
        annual_kwh = 0.0
        unit_price = None
        scale_note = ""
        tier_note = ""
        if annual:
            # 基准量来自知识库,按家庭参数缩放 + 按实际月电费选档(2026-10:修"同城同结果")
            annual_kwh, scale_note = self._scale_annual_kwh(action_key, saving, profile)
            unit_price, _tier, tier_note = self._pick_electricity_tier(profile, city_pricing)
        annual_cny = annual_kwh * unit_price if unit_price is not None else 0.0
        annual_co2 = annual_kwh * electricity_factor.kg_co2_per_kwh
        source_ref = saving.source_ref
        if annual:
            source_ref += (
                f" + official:{electricity_factor.source_url}"
                f"({electricity_factor.reporting_year}年{electricity_factor.geography}电力平均因子"
                f" {electricity_factor.kg_co2_per_kwh}kgCO2/kWh)"
            )
            if city_pricing:
                source_ref += f" + official:{city_pricing.source_ref}"
        when_text = saving.when_to_do
        if action_key == "ac_temp_up_1c" and profile.ac_temp_setting is not None:
            try:
                _target_c = int(round(float(profile.ac_temp_setting) + 1))
                if 18 <= _target_c <= 30:
                    when_text = f"今天晚上(调到 {_target_c}°C)"
            except (TypeError, ValueError):
                pass
        return EnergyAction(
            id=action_key,  # action_id 直接用模板 key,稳定
            category=saving.category,
            title=saving.title,
            description=descriptions.get(action_key, saving.description),
            estimated_saving_kwh=round(annual_kwh, 3),
            estimated_saving_cny=round(annual_cny, 2),
            estimated_saving_co2_kg=round(annual_co2, 3),
            difficulty=saving.difficulty,
            when_to_do=when_text,
            source_ref=source_ref,
            estimate_period="year" if annual else "unknown",
            estimate_kind="calculated" if annual else "qualitative",
            estimate_note=(
                "；".join(part for part in (
                    f"估算口径：知识库年度基准节电量 {saving.saving_kwh_per_action:g} kWh"
                    + (f"，{scale_note}" if scale_note else "")
                    + f"，得 {round(annual_kwh, 3)} kWh/年",
                    f"费用按{unit_price}元/kWh计算，{tier_note}" if unit_price is not None
                    else "未取得适用电价，不估算费用",
                    f"减排按生态环境部、国家统计局发布的"
                    f"{electricity_factor.reporting_year}年{electricity_factor.geography}因子"
                    f"{electricity_factor.kg_co2_per_kwh}kgCO2/kWh计算",
                    "以上均为**按家庭参数估算，不是实测**，实际以账单和电表为准",
                ) if part) if annual else "旧模板缺少明确周期或可验证数值依据，不计算收益。"
            ),
            quantified_fields=(["estimated_saving_kwh", "estimated_saving_co2_kg"]
                               + (["estimated_saving_cny"] if unit_price is not None else [])) if annual else [],
        )

    def _estimate_shower(self, action, profile, city_pricing=None):
        from .estimation import shower_scenario
        action.title = "尝试缩短一次淋浴"
        action.description = "在保持舒适的前提下，本周尝试把每次淋浴缩短1分钟；已经很短则保持原习惯。"
        price, _, _ = self._pick_electricity_tier(profile, city_pricing)
        estimate = shower_scenario(profile, price)
        if estimate is None:
            action.estimate_note = "补充家庭人数后可给出显式假设的用水情景估算。"
            return
        action.estimate_details = estimate
        action.estimated_saving_water_m3 = estimate["water_m3"]
        action.estimate_period = "year"
        action.estimate_kind = "reference" if estimate["status"] == "estimated_scenario" else "calculated"
        action.quantified_fields = ["estimated_saving_water_m3"]
        if estimate.get("saving_cny") is not None:
            action.estimated_saving_cny = estimate["saving_cny"]
            action.quantified_fields.append("estimated_saving_cny")
        if estimate.get("carbon_kg") is not None:
            action.estimated_saving_kwh = estimate["electricity_kwh"]
            action.estimated_saving_co2_kg = estimate["carbon_kg"]
            action.quantified_fields.extend(["estimated_saving_kwh", "estimated_saving_co2_kg"])
        action.source_ref = estimate["source"] + " + profile:已填写值优先，未填参数采用已注明假设"
        if estimate.get("factor"):
            action.source_ref += " + official:" + estimate["factor"]["source_url"]
        water_range = estimate["water_m3_range"]
        action.estimate_note = (
            f"估算口径：{estimate['formula']}；年节水情景约{water_range['low']:g}～{water_range['high']:g}m³；"
            + "；".join(estimate["assumptions"])
        )
        if estimate.get("carbon_kg_range"):
            carbon_range = estimate["carbon_kg_range"]
            action.estimate_note += (f"；电热水情景年减排约{carbon_range['low']:g}～{carbon_range['high']:g}kgCO2，"
                                     + estimate["heating_formula"])

    # ========== 守卫(Guard)逻辑 ==========

    def _check_guards(self, profile: HouseholdProfile) -> Optional[EnergyPlan]:
        """4 个标准守卫检查

        任一失败 → 返回一个 blocked EnergyPlan(actions=[], warning=GUARD_XXX: ...)
        全过 → 返回 None,继续正常 plan 生成
        """
        # 1) GUARD_NO_APPLIANCES: appliances 全空 / 全 None / 全 ""
        # Reject malformed/NaN/negative inputs before arithmetic or sorting.
        ranges = {"family_size": (1, 20), "home_size_sqm": (10, 2000),
                  "monthly_electricity_bill": (0, 5000), "monthly_water_bill": (0, 1000),
                  "monthly_gas_bill": (0, 5000), "ac_temp_setting": (16, 32),
                  "shower_minutes": (0, 120), "shower_flow_lpm": (0, 50),
                  "showers_per_person_week": (0, 21), "water_price_per_m3": (0, 100)}
        try:
            for key, (low, high) in ranges.items():
                value = getattr(profile, key, None)
                if value is not None and (isinstance(value, bool) or not math.isfinite(float(value)) or not low <= float(value) <= high):
                    raise ValueError(key)
            if profile.family_size is not None and float(profile.family_size) != int(float(profile.family_size)):
                raise ValueError("family_size")
            for key in ("uses_gas", "has_incandescent", "has_drip"):
                if getattr(profile, key) is not None and not isinstance(getattr(profile, key), bool):
                    raise ValueError(key)
            for key in ("appliances", "already_doing", "excluded_actions", "confirmed_fields"):
                if not isinstance(getattr(profile, key), list) or any(not isinstance(x, str) for x in getattr(profile, key) if x is not None):
                    raise ValueError(key)
        except (TypeError, ValueError, OverflowError):
            return self._make_blocked_plan(profile, "GUARD_EXTREME_VALUES: 请检查人数、设备列表及非负有限数值")
        apps = getattr(profile, "appliances", None)
        if not apps or all(
            (a is None) or (not isinstance(a, str)) or (a.strip() == "")
            for a in apps
        ):
            return self._make_blocked_plan(
                profile,
                f"{GUARD_NO_APPLIANCES}: appliances 列表为空,无法推荐具体行动",
            )
        if profile.family_size is None:
            return self._make_blocked_plan(profile, "GUARD_MISSING_INFO: 请补充家庭人数")

        # 2) GUARD_UNKNOWN_CITY: 城市不在政策表
        city = (getattr(profile, "city", "") or "").strip()
        if city and lookup_city_pricing(city) is None:
            return self._make_blocked_plan(
                profile,
                f"{GUARD_UNKNOWN_CITY}: 城市 '{city}' 不在政策表,无法估算节省金额",
            )

        # 3) GUARD_ZERO_USAGE: 月费用(电/水/气)全 0 或缺失
        # 缺失(None)经 `or 0` 归一为 0,与 0 同等对待(修复:原来 all(... is not None) 前置让缺失直接放行)
        elec_bill = float(getattr(profile, "monthly_electricity_bill", 0) or 0)
        water_bill = float(getattr(profile, "monthly_water_bill", 0) or 0)
        gas_bill = float(getattr(profile, "monthly_gas_bill", 0) or 0)
        if elec_bill <= 0 and water_bill <= 0 and gas_bill <= 0:
            return self._make_blocked_plan(
                profile,
                f"{GUARD_ZERO_USAGE}: 月用电/水/气均为 0 或缺失,无法估算节省",
            )

        # 4) GUARD_EXTREME_VALUES: 参数超出合理区间
        family_size = int(float(getattr(profile, "family_size", 1) or 1))
        home_size = float(getattr(profile, "home_size_sqm", 90) or 90)
        if (family_size < 1 or family_size > 20
                or home_size < 10 or home_size > 2000
                or elec_bill > 5000 or water_bill > 1000 or gas_bill > 5000):
            return self._make_blocked_plan(
                profile,
                f"{GUARD_EXTREME_VALUES}: 参数超出合理区间 "
                f"(family_size={family_size}, home_size_sqm={home_size}, "
                f"bills={elec_bill}/{water_bill}/{gas_bill})",
            )

        return None

    def _make_blocked_plan(
        self,
        profile: HouseholdProfile,
        warning_message: str,
    ) -> EnergyPlan:
        """构造一个 blocked plan — 守卫失败时返回"""
        return EnergyPlan(
            id="blocked-" + uuid.uuid4().hex[:8],
            user_id=profile.user_id,
            profile_snapshot=profile,
            actions=[],
            total_estimated_saving_cny=0.0,
            total_estimated_saving_co2_kg=0.0,
            created_at=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            status=PlanStatus.BLOCKED.value,
            warning=warning_message,
            blocked=True,
        )

    def _match_appliance_key(self, appliance: str) -> Optional[str]:
        if not isinstance(appliance, str):
            return None
        a = appliance.strip().lower()
        if not a:
            return None
        if a in ("燃气热水器", "gas_water_heater"):
            return "gas_upgrade"
        for kw, key in _APPLIANCE_KEYWORD_MAP.items():
            if kw.lower() == a:
                return key
        # Substring / descriptive appliance names (e.g., "变频空调", "双开门冰箱", "滚筒洗衣机")
        if "燃气热水器" in a or "gas_water_heater" in a:
            return "gas_upgrade"
        for kw, key in sorted(_APPLIANCE_KEYWORD_MAP.items(), key=lambda kv: len(kv[0]), reverse=True):
            kw_low = kw.lower()
            if kw_low.isascii():
                if re.search(rf"(?<![a-z0-9]){re.escape(kw_low)}(?![a-z0-9])", a):
                    return key
            elif kw_low in a:
                return key
        return None

    # ========== 今日卡 ==========

    def generate_today_card(self, plan: EnergyPlan) -> TodayCard:
        """从 plan 抽今日 3 个最易执行 + 1 个安全提醒"""
        # 排序:difficulty 升序 → 按潜在节省降序
        if plan.actions and all(self._valid_ranking_metadata(a.personalization_rank) for a in plan.actions):
            ranked = list(plan.actions)
        else:
            ranked = sorted(
                plan.actions,
                key=lambda a: (a.difficulty, -a.estimated_saving_cny),
            )
        picked = ranked[:3]

        # 安全/风险提醒(根据画像中 peak_offpeak_usage)
        profile = plan.profile_snapshot
        reminder = "以舒适和设备说明书为准；峰谷时段请核对自家电价套餐。打卡只记录执行，不代表实测节省。"

        total_cny = sum(a.estimated_saving_cny for a in picked)
        total_co2 = sum(a.estimated_saving_co2_kg for a in picked)

        goal = (
            f"今天从{len(picked)}件候选中选1件尝试，记录执行感受"
        )

        return TodayCard(
            user_id=plan.user_id,
            plan_id=plan.id,
            goal=goal,
            actions=picked,
            reminder=reminder,
            when_to_do="今天 21:00 前完成",
            judge="点击反馈:全做/部分做/未做",
        )

    @staticmethod
    def _valid_ranking_metadata(metadata):
        return (isinstance(metadata, dict) and metadata.get("status") == "applied"
                and metadata.get("judgment") in ("fit", "neutral", "poor")
                and isinstance(metadata.get("confidence"), (int, float))
                and not isinstance(metadata.get("confidence"), bool)
                and math.isfinite(metadata["confidence"]) and .8 <= metadata["confidence"] <= 1
                and isinstance(metadata.get("score"), (int, float))
                and not isinstance(metadata.get("score"), bool)
                and math.isfinite(metadata["score"]) and 0 <= metadata["score"] <= 1)

    # ========== 落库 / 加载 ==========

    def _conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(str(self.db_path))
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA busy_timeout=5000")
        return c

    def save_plan(self, plan: EnergyPlan) -> None:
        """保存方案到 energy_plans 表"""
        conn = self._conn()
        try:
            conn.execute(
                """
                INSERT OR REPLACE INTO energy_plans
                  (plan_id, user_id, profile_snapshot, actions,
                   total_saving_cny, total_saving_co2_kg, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    plan.id,
                    plan.user_id,
                    json.dumps(plan.profile_snapshot.to_dict(), ensure_ascii=False),
                    json.dumps([a.to_dict() for a in plan.actions], ensure_ascii=False),
                    plan.total_estimated_saving_cny,
                    plan.total_estimated_saving_co2_kg,
                    plan.status,
                    plan.created_at,
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def load_plan(self, plan_id: str) -> Optional[EnergyPlan]:
        """按 plan_id 加载方案"""
        conn = self._conn()
        try:
            cur = conn.execute(
                "SELECT plan_id, user_id, profile_snapshot, actions, "
                "total_saving_cny, total_saving_co2_kg, status, created_at "
                "FROM energy_plans WHERE plan_id = ?",
                (plan_id,),
            )
            row = cur.fetchone()
            if not row:
                return None
            profile_dict = json.loads(row[2])
            actions_dict = json.loads(row[3])
            return EnergyPlan(
                id=row[0],
                user_id=row[1],
                profile_snapshot=HouseholdProfile.from_dict(profile_dict),
                actions=[EnergyAction(**a) for a in actions_dict],
                total_estimated_saving_cny=row[4],
                total_estimated_saving_co2_kg=row[5],
                created_at=row[7],
                status=row[6],
            )
        finally:
            conn.close()

    def list_plans(self, user_id: str) -> List[EnergyPlan]:
        """列出某用户的所有方案"""
        conn = self._conn()
        out: List[EnergyPlan] = []
        try:
            cur = conn.execute(
                "SELECT plan_id FROM energy_plans WHERE user_id = ? ORDER BY created_at DESC",
                (user_id,),
            )
            for (pid,) in cur.fetchall():
                plan = self.load_plan(pid)
                if plan:
                    out.append(plan)
        finally:
            conn.close()
        return out
