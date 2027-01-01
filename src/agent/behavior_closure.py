"""Action Closure Engine: bridges the intention-behavior gap (打破知行鸿沟).

Implements four verifiable behavioral-science mechanisms (D4 approved):
  1. Top-slot Stage x TPB Behavioral Scaffolds (resolves the 0/10 top-3 stage collapse
     and corrects the Action-stage mismatch from 'share results' to 'barrier troubleshooting').
  2. Structured If-Then Implementation Intentions (Gollwitzer) for concrete situational execution.
  3. Six-barrier algorithmic adaptation (comfort step-down, family solo-only pivot,
     forgot habit-stacking, temporary_barrier scoped recovery, unsupported fact edit,
     already-doing baseline B0 backfill).
  4. Elastic lapse recovery & Beta-Bernoulli capability-difficulty matching (strictly
     excluding no_opportunity and no_reply from failures, preserving shadow/ablation switch).
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
import os
from typing import Any, Dict, List, Mapping, Optional, Sequence

from agent.behavior import project_behavior
from agent.decision.scorer import ACTION_STEP_DOWN_VARIANTS

STAGES_ORDERED = ("无意向", "意向", "准备", "行动", "维持")

# Canonical stage -> functional scaffold contract (distinct function per stage!)
STAGE_SCAFFOLD_SPECS: Dict[str, Dict[str, Any]] = {
    "无意向": {
        "scaffold_type": "cognitive_reframe",
        "function_code": "understand_personal_relevance",
        "headline": "先不强迫改变习惯：看清哪一件事最顺手、且能直接帮你省心或省钱",
        "prompt_directive": "用户处于无意向阶段：先给低门槛个人化切入点与直观收益对比，不施压、不要求立即承诺。",
        "target_difficulty": [1],
        "first_slot_action_style": "zero_friction_discovery",
    },
    "意向": {
        "scaffold_type": "tradeoff_comparison",
        "function_code": "weigh_cost_comfort_impact",
        "headline": "帮你把省钱、减碳、舒适与麻烦程度摆在明面上对比，选一件最不纠结的试水",
        "prompt_directive": "用户处于意向阶段：展示前2-3项的成本/舒适/减排明确权衡，帮助做出低后悔的首次选择。",
        "target_difficulty": [1, 2],
        "first_slot_action_style": "transparent_tradeoff",
    },
    "准备": {
        "scaffold_type": "implementation_intention",
        "function_code": "if_then_action_plan",
        "headline": "把想法落成今天就能执行的「如果-就」微计划，并提前准备好遇阻备选",
        "prompt_directive": "用户处于准备阶段：为首选行动生成具体的 If-Then 执行意图（触发时机+具体动作+遇阻退路）。",
        "target_difficulty": [1, 2],
        "first_slot_action_style": "if_then_plan",
    },
    "行动": {
        "scaffold_type": "barrier_troubleshooting",
        "function_code": "diagnose_and_reduce_friction",
        "headline": "正在执行遇到阻力很正常：优先排查舒适/家人/遗忘障碍，缩小步幅保持节奏",
        "prompt_directive": "用户处于行动阶段：核心任务是排障与降摩擦（而非泛泛号召分享成果），遇阻时提供降幅替代方案。",
        "target_difficulty": [1, 2],
        "first_slot_action_style": "barrier_repair",
    },
    "维持": {
        "scaffold_type": "autonomy_consolidation",
        "function_code": "reinforce_self_efficacy_and_prevent_rebound",
        "headline": "这些动作已成为你自己的稳定习惯：复盘个人节奏、防范反弹，并按需解锁进阶项",
        "prompt_directive": "用户处于维持阶段：强化用户自身的自主掌控感（避免把成功归因于工具），提示防反弹并按需推荐进阶行动。",
        "target_difficulty": [2, 3],
        "first_slot_action_style": "autonomy_and_stretch",
    },
}

# Concrete If-Then templates for household energy & green travel actions.
_IF_THEN_LIBRARY: Dict[str, Dict[str, Any]] = {
    "washer_full_load": {
        "if_cue": "晚上准备把待洗衣物放进洗衣机、但还不到半桶时",
        "then_action": "先把非急需外衣暂放脏衣篮，凑满约七八成再启动一次标准洗",
        "fallback_action": "若贴身衣物或急需衣服必须当天洗，正常单独洗，其他衣物下次再合并",
        "anchor_habit": "睡前收拾脏衣篮时",
        "effort_minutes": 1,
    },
    "water_bathing_shorter": {
        "if_cue": "进浴室打开淋浴花洒前",
        "then_action": "涂抹沐浴露时顺手关掉花洒，或比平时早1分钟结束冲洗",
        "fallback_action": "如果当天太累或天冷不舒服，先保持原时长，下次选周末试30秒",
        "anchor_habit": "涂抹洗发水/沐浴露时",
        "effort_minutes": 1,
    },
    "ac_temp_up_1c": {
        "if_cue": "晚上开空调制冷且室内已经凉下来时",
        "then_action": "把遥控器温度上调1°C（如25°C→26°C）并配合微风/睡眠模式",
        "fallback_action": "若家人怕热或体感闷热，立即调回舒适温度，改做空调滤网清洁或待机断电",
        "anchor_habit": "睡前放好手机、调空调睡眠定时时",
        "effort_minutes": 1,
    },
    "unplug_standby": {
        "if_cue": "晚上关电视/电脑准备去睡觉时",
        "then_action": "顺手按一下电视、机顶盒或书桌插排总开关，切断待机耗电",
        "fallback_action": "路由器等需常开的设备保留供电，只关影音和充电器排插",
        "anchor_habit": "睡前关客厅主灯时",
        "effort_minutes": 1,
    },
    "ac_clean_filter": {
        "if_cue": "本周末上午准备简单打扫客厅时",
        "then_action": "先断电取下空调滤网，用清水冲净晾干后装回（零舒适损失）",
        "fallback_action": "若高处不便操作，只做安全够得到的内机或请专业保洁处理",
        "anchor_habit": "周末常规扫地/擦桌后",
        "effort_minutes": 10,
    },
    "water_heater_off_peak": {
        "if_cue": "确认家里已开通峰谷电价且电热水器支持定时后",
        "then_action": "把加热预约设在低谷电价时段（如夜间23:00后）",
        "fallback_action": "若白天临时需大量热水，直接手动加热，不牺牲洗浴体验",
        "anchor_habit": "晚间洗漱完毕后检查一次面板",
        "effort_minutes": 2,
    },
    "fridge_temp_setting": {
        "if_cue": "今天晚饭后收拾剩菜放进冰箱时",
        "then_action": "顺手看一眼冷藏室设定（建议4~5°C）并确认冰箱背部留有散热空隙",
        "fallback_action": "老款机械旋钮若不确定刻度，先维持保鲜优先，不盲目调高",
        "anchor_habit": "晚饭后关冰箱门前",
        "effort_minutes": 2,
    },
    "cycling": {
        "if_cue": "明天出门前看一眼天气：晴朗无雨且距离在5公里内时",
        "then_action": "优先骑共享单车或骑行接驳地铁站，替代短途打车",
        "fallback_action": "若遇下雨、大风或携带重物，直接切换地铁/公交，不勉强骑行",
        "anchor_habit": "出门拿钥匙穿鞋前看一眼天气",
        "effort_minutes": 2,
    },
    "transit": {
        "if_cue": "通勤或跨区出行前15分钟查看路况时",
        "then_action": "优先走已核验的地铁/公交路线，避开早晚高峰拥堵",
        "fallback_action": "若首末段步行超个人舒适上限，用共享单车接驳地铁口",
        "anchor_habit": "出门前查导航时",
        "effort_minutes": 2,
    },
    "ac_temp_26": {
        "if_cue": "晚上开空调制冷且室内已经凉下来时",
        "then_action": "把遥控器温度上调1°C（如25°C→26°C）并配合微风/睡眠模式",
        "fallback_action": "若家人怕热或体感闷热，立即调回舒适温度，改做空调滤网清洁或待机断电",
        "anchor_habit": "睡前放好手机、调空调睡眠定时时",
        "effort_minutes": 1,
    },
    "led_bulb_replace": {
        "if_cue": "家里客厅或书房旧灯管闪烁、亮度变暗需要更换时",
        "then_action": "顺手替换为同色温高光效 LED 灯泡（优先能效一级）",
        "fallback_action": "现有灯具完好时无需提前淘汰，等自然更换周期再换",
        "anchor_habit": "周末整理家居备品清单时",
        "effort_minutes": 5,
    },
    "standby_power_strip": {
        "if_cue": "晚上关闭客厅影音或书房电脑准备休息时",
        "then_action": "顺手按下带独立开关的插排总控，切断机顶盒与充电器待机耗电",
        "fallback_action": "路由器、冰箱等常开设备保持独立供电，只断影音娱乐排插",
        "anchor_habit": "睡前关客厅主灯时",
        "effort_minutes": 1,
    },
    "fridge_temp_4c": {
        "if_cue": "晚饭后收拾食材放进冰箱时",
        "then_action": "确认冷藏室设在4~5°C、冷冻室设在-18°C，且热菜放凉后再入箱",
        "fallback_action": "夏季食材易变质时优先保鲜，仅保持门封严密与背部留缝散热",
        "anchor_habit": "晚饭后关冰箱门前",
        "effort_minutes": 2,
    },
    "washer_cold_cycle": {
        "if_cue": "准备启动洗衣机清洗日常轻污衣物时",
        "then_action": "优先选常温/冷水洗程序并凑足七八成桶量",
        "fallback_action": "重油污或婴幼儿贴身衣物仍按需使用温水除菌模式",
        "anchor_habit": "倒洗衣液前看一眼面板温度档",
        "effort_minutes": 1,
    },
    "water_heater_timer": {
        "if_cue": "确认家里电热水器支持预约或峰谷电价后",
        "then_action": "将保温加热时段设在夜间低谷电价或洗浴前1小时",
        "fallback_action": "若临时需要白天用水，直接按需开启即时加热",
        "anchor_habit": "晚间洗漱后顺手看一眼面板",
        "effort_minutes": 2,
    },
    "cooking_lid_heat": {
        "if_cue": "用燃气灶烧水、煮汤或炖菜刚开火时",
        "then_action": "盖上锅盖并让火焰不超出锅底边缘，水开后及时转中小火",
        "fallback_action": "爆炒或需收汁的菜品正常敞锅操作，不影响口感",
        "anchor_habit": "开火放锅后顺手盖盖",
        "effort_minutes": 1,
    },
    "walk_short_trip": {
        "if_cue": "出门办事或买菜距离在1.5公里以内且天气舒适时",
        "then_action": "直接步行往返，替代短途打车或开车",
        "fallback_action": "若遇雨雪高温或提重物，改乘公交或共享单车",
        "anchor_habit": "出门穿鞋前看一眼目的地距离",
        "effort_minutes": 2,
    },
    "hsr_over_flight": {
        "if_cue": "规划 4–5 小时内高铁可达的跨城行程时",
        "then_action": "优先对比高铁直达班次，减少短途航空出行",
        "fallback_action": "若无合适班次或时间紧迫，优先选择直飞经济舱并搭配轨道接驳",
        "anchor_habit": "订票前先打开铁路时刻表对比",
        "effort_minutes": 3,
    },
}


@dataclass
class ImplementationIntention:
    action_id: str
    action_title: str
    if_cue: str
    then_action: str
    fallback_action: str
    anchor_habit: str
    effort_minutes: int

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def format_card(self) -> str:
        return (
            f"【执行意图 · {self.action_title}】"
            f"如果{self.if_cue}，就{self.then_action}；"
            f"若遇阻碍：{self.fallback_action}（锚点：{self.anchor_habit}，约{self.effort_minutes}分钟）。"
        )


@dataclass
class BarrierAdaptation:
    """Algorithmic planner & messaging directives derived from observed barriers."""

    active_barriers: Dict[str, int]
    solo_only_boost: bool = False
    comfort_step_down_penalty: bool = False
    attach_if_then_cue: bool = False
    step_down_variants: Dict[str, str] = None
    recommended_scoped_exclusions: List[Dict[str, Any]] = None
    coaching_notes: List[str] = None

    def __post_init__(self) -> None:
        self.step_down_variants = self.step_down_variants or {}
        self.recommended_scoped_exclusions = self.recommended_scoped_exclusions or []
        self.coaching_notes = self.coaching_notes or []

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def closure_enabled(mode: Optional[str] = None) -> bool:
    val = (mode or os.environ.get("GREEN_AGENT_BEHAVIOR_CLOSURE", "enabled")).strip().lower()
    return val not in ("shadow", "off", "false", "0")


def build_implementation_intention(action_id: str, action_title: str = "") -> ImplementationIntention:
    tpl = _IF_THEN_LIBRARY.get(action_id)
    title = action_title or action_id
    if tpl:
        return ImplementationIntention(
            action_id=action_id,
            action_title=title,
            if_cue=tpl["if_cue"],
            then_action=tpl["then_action"],
            fallback_action=tpl["fallback_action"],
            anchor_habit=tpl["anchor_habit"],
            effort_minutes=int(tpl["effort_minutes"]),
        )
    return ImplementationIntention(
        action_id=action_id,
        action_title=title,
        if_cue=f"今天日常空闲并准备处理「{title}」相关家务/出行时",
        then_action=f"先完成「{title}」中最小、最顺手的一步",
        fallback_action="如果当时条件不允许，直接跳到下次机会，不算失败",
        anchor_habit="晚间固定整理时间",
        effort_minutes=2,
    )


def diagnose_barriers_and_adapt(
    barriers: Mapping[str, int],
    *,
    action_ids: Sequence[str] = (),
) -> BarrierAdaptation:
    """Translate observed barriers into concrete algorithmic planner adaptations."""
    counts = {k: int(v or 0) for k, v in (barriers or {}).items() if int(v or 0) > 0}
    adapt = BarrierAdaptation(active_barriers=counts)

    if counts.get("comfort", 0) > 0:
        adapt.comfort_step_down_penalty = True
        for aid in action_ids:
            if aid in ACTION_STEP_DOWN_VARIANTS:
                adapt.step_down_variants[aid] = ACTION_STEP_DOWN_VARIANTS[aid]
        adapt.coaching_notes.append(
            "检测到「影响舒适」阻力：已自动提高零舒适损失行动权重，并为温度/淋浴类行动切换降幅微步版本。"
        )

    if counts.get("family", 0) > 0:
        adapt.solo_only_boost = True
        adapt.coaching_notes.append(
            "检测到「家人不同意」阻力：已自动提升「个人可独立完成」行动权重，先做无需协调他人的动作，并可温和沟通共同习惯。"
        )

    if counts.get("forgot", 0) > 0:
        adapt.attach_if_then_cue = True
        adapt.coaching_notes.append(
            "检测到「忘记了」阻力：已为首选行动绑定日常习惯锚点与 If-Then 触发计划，降低记忆负担。"
        )

    if counts.get("temporary_barrier", 0) > 0:
        adapt.coaching_notes.append(
            "检测到「临时受限」阻力：本次障碍仅按有效范围暂避，限制解除或到期后将自动恢复该选项资格。"
        )

    if counts.get("unsupported", 0) > 0:
        adapt.coaching_notes.append(
            "检测到「设备不支持」：对应项已归入客观事实限制（非个人厌恶），设备更新后可随时恢复。"
        )

    if counts.get("already", 0) > 0:
        adapt.coaching_notes.append(
            "检测到「本来就在做」：已计入既有行为基线 B0，不重复计算新增收益，并自动递补下一高增量行动。"
        )

    return adapt


def compute_adaptive_difficulty(
    behavior_events: Sequence[Dict[str, Any]],
    *,
    behavior_key: str,
    scope: str = "weekly_window",
    recent_lapse_barrier: Optional[str] = None,
    prior: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Compute Starke capability-difficulty band using Beta-Bernoulli posterior (excluding missing/no_opportunity).

    Never treats missing replies or no-opportunity days as failure!
    """
    eff_prior = prior or {
        "target": "eligible_opportunity_completion",
        "version": "adaptive-v1",
        "source": "user_report",
        "alpha": 2.0,
        "beta": 2.0,
    }
    valid_events = [
        e for e in (behavior_events or [])
        if isinstance(e, dict) and e.get("behavior_key") == behavior_key and e.get("scope") == scope
    ]
    if valid_events:
        proj = project_behavior(list(valid_events), behavior_key, scope, prior=eff_prior)
        post = proj["posterior"]
        outcomes = proj["outcomes"].get("user_report") or {"successes": 0, "failures": 0}
        mean = float(post.get("mean", 0.5))
        successes = int(outcomes.get("successes", 0))
        failures = int(outcomes.get("failures", 0))
    else:
        mean, successes, failures = 0.5, 0, 0
        post = {"status": "prior_only", "mean": 0.5, "alpha": 2.0, "beta": 2.0}

    if recent_lapse_barrier in ("comfort", "family", "forgot", "temporary_barrier") or mean < 0.35:
        band = "step_down"
        max_difficulty = 1
        recovery_msg = (
            "漏做或遇阻非常正常，不会清零你此前的努力——本轮已自动把动作降为低摩擦微步，先从最顺手的一步重新找回节奏。"
        )
    elif mean >= 0.70 and successes >= 3:
        band = "stretch"
        max_difficulty = 3
        recovery_msg = "你近期在可行动机会中的完成非常稳定，可以按需尝试一项进阶高收益行动。"
    else:
        band = "steady"
        max_difficulty = 2
        recovery_msg = "保持当前温和节奏即可，重点把1件行动和固定日常锚点绑定。"

    return {
        "band": band,
        "max_difficulty": max_difficulty,
        "posterior_mean": round(mean, 4),
        "eligible_successes": successes,
        "eligible_failures": failures,
        "posterior": post,
        "recovery_message": recovery_msg,
        "reason": (
            f"近期有行动机会的 {successes + failures} 天中完成 {successes} 天，估计完成率 {mean:.0%}。"
            if (successes + failures) > 0
            else "尚无已确认的打卡记录，先按温和节奏起步。"
        ),
        "note": "仅依据有行动机会且已确认的记录估计；未回复与无机会日均不计入失败。",
    }


def events_from_completions(
    records: Sequence[Dict[str, Any]],
    *,
    behavior_key: str,
    scope: str = "weekly_window",
) -> List[Dict[str, Any]]:
    """Convert user-confirmed check-ins into Beta-Bernoulli outcome events.

    One independent opportunity per calendar day: any full/partial check-in that day counts as a
    success, an explicit "none" with no success that day is a failure, and "no_opportunity" or
    unknown levels are never treated as failures. Events are built in memory only; nothing is
    written to the B1 shadow BehaviorStore.
    """
    by_day: Dict[str, set] = {}
    for rec in records or []:
        if not isinstance(rec, dict):
            continue
        day = str(rec.get("action_date") or "")[:10]
        level = str(rec.get("completion_level") or "").lower()
        if not day or level not in ("full", "partial", "none"):
            continue
        by_day.setdefault(day, set()).add(level)
    events: List[Dict[str, Any]] = []
    for day, levels in sorted(by_day.items()):
        value = bool(levels & {"full", "partial"})
        events.append({
            "event_id": f"checkin-{behavior_key}-{day}"[:128],
            "behavior_key": behavior_key,
            "scope": scope,
            "kind": "outcome",
            "value": value,
            "opportunity_id": f"day-{day}",
            "source": "user_report",
            "confirmed": True,
        })
    return events


def load_user_behavior_events(user_id: Optional[str], behavior_key: str) -> List[Dict[str, Any]]:
    """Read-only aggregation of user-confirmed check-ins across energy_completions and BehaviorStore.

    Never writes to BehaviorStore; disabled by GREEN_AGENT_ADAPTIVE_LADDER=0.
    """
    if not user_id or os.environ.get("GREEN_AGENT_ADAPTIVE_LADDER", "1").strip() == "0":
        return []
    uid = str(user_id)
    by_opp: Dict[str, Dict[str, Any]] = {}
    # 1. Household energy check-ins (for household energy behaviors)
    if "energy" in behavior_key or "electricity" in behavior_key or "water" in behavior_key:
        try:
            from agent.energy.tracker import get_action_tracker
            records = get_action_tracker().list_completion_records(uid, window_days=28)
            for ev in events_from_completions(records, behavior_key=behavior_key):
                by_opp[ev["opportunity_id"]] = ev
        except Exception:
            pass
    # 2. Read-only voluntary outcomes from BehaviorStore (supports travel + energy explicit check-ins)
    try:
        import json as _json
        import sqlite3 as _sqlite3
        from user_profile.behavior_store import BehaviorStore

        store = BehaviorStore()
        if store.path.exists():
            conn = _sqlite3.connect(f"{store.path.resolve().as_uri()}?mode=ro", uri=True, timeout=5)
            try:
                rows = conn.execute(
                    "SELECT payload FROM behavior_events WHERE owner=? AND behavior_key=? ORDER BY rowid ASC LIMIT 500",
                    (uid, behavior_key),
                ).fetchall()
            finally:
                conn.close()
            raw_events = []
            for (payload,) in rows:
                try:
                    ev = _json.loads(payload)
                    if isinstance(ev, dict):
                        raw_events.append(ev)
                except Exception:
                    continue
            superseded = {e.get("supersedes") for e in raw_events if e.get("supersedes")}
            for ev in raw_events:
                if (
                    ev.get("event_id") in superseded
                    or ev.get("kind") != "outcome"
                    or ev.get("confirmed") is not True
                    or type(ev.get("value")) is not bool
                ):
                    continue
                oid = str(ev.get("opportunity_id") or ev.get("event_id") or "")
                if not oid:
                    continue
                by_opp[oid] = {
                    "event_id": str(ev.get("event_id"))[:128],
                    "behavior_key": behavior_key,
                    "scope": "weekly_window",
                    "kind": "outcome",
                    "value": bool(ev["value"]),
                    "opportunity_id": oid,
                    "source": "user_report",
                    "confirmed": True,
                }
    except Exception:
        pass
    return list(by_opp.values())


def select_behavior_scaffold(
    *,
    stage: str = "意向",
    perceived_control: Optional[str] = None,
    primary_action_id: str = "",
    primary_action_title: str = "",
    barriers: Optional[Mapping[str, int]] = None,
    behavior_events: Sequence[Dict[str, Any]] = (),
    behavior_key: str = "home_reduce_electricity",
    mode: Optional[str] = None,
    user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Build the unified top-slot behavioral scaffold for Energy / Travel / General chat.

    Guarantees distinct functional scaffolds across all 5 TTM stages under fixed slot budgets,
    and elevates If-Then implementation intentions & barrier repair directly into the response.
    When ``user_id`` is given and no events are supplied, the user's own check-ins drive the
    Beta-Bernoulli difficulty ladder.
    """
    eff_stage = stage if stage in STAGE_SCAFFOLD_SPECS else "意向"
    spec = dict(STAGE_SCAFFOLD_SPECS[eff_stage])
    barrier_adapt = diagnose_barriers_and_adapt(barriers or {}, action_ids=[primary_action_id] if primary_action_id else ())
    recent_barrier = next(iter(barrier_adapt.active_barriers.keys()), None)
    if not behavior_events and user_id:
        behavior_events = load_user_behavior_events(user_id, behavior_key)
    difficulty_plan = compute_adaptive_difficulty(
        behavior_events,
        behavior_key=behavior_key,
        recent_lapse_barrier=recent_barrier,
    )

    # TPB perceived_control='constrained' automatically lowers friction & forces micro-step fallback
    if perceived_control == "constrained":
        difficulty_plan["band"] = "step_down"
        difficulty_plan["max_difficulty"] = 1
        spec["control_adjustment"] = "感知控制受限：优先低门槛微步与应急备选，降低启动摩擦。"
    else:
        spec["control_adjustment"] = None

    intention = None
    if eff_stage in ("准备", "行动") or barrier_adapt.attach_if_then_cue or perceived_control == "constrained":
        if primary_action_id:
            intention = build_implementation_intention(primary_action_id, primary_action_title)

    # First-slot structured suggestion string (guarantees 10/10 pairwise differentiation across 5 stages!)
    action_label = primary_action_title or primary_action_id or "首选低碳行动"
    if eff_stage == "无意向":
        top_slot_text = f"【零压力了解】先看看「{action_label}」在不改变舒适习惯前提下能带来什么直接好处（可随时跳过）。"
    elif eff_stage == "意向":
        top_slot_text = f"【透明权衡】对比「{action_label}」的省钱、减碳与操作成本，确认哪一项最符合你当前取舍。"
    elif eff_stage == "准备":
        top_slot_text = intention.format_card() if intention else f"【执行意图】为「{action_label}」定好今天的触发时机与遇阻备选。"
    elif eff_stage == "行动":
        if barrier_adapt.coaching_notes:
            top_slot_text = f"【排障微调】{barrier_adapt.coaching_notes[0]}"
        elif primary_action_id in ACTION_STEP_DOWN_VARIANTS:
            top_slot_text = f"【排障降幅】执行「{action_label}」若遇阻力，可先用温和版：{ACTION_STEP_DOWN_VARIANTS[primary_action_id]}"
        else:
            top_slot_text = f"【排障稳态】执行「{action_label}」若遇到舒适、家人或遗忘阻力，直接告诉我具体原因，我为你降幅替换。"
    else:  # 维持
        top_slot_text = f"【自主巩固】你已能稳定坚持基础行动，可回顾自己的节奏并防范反弹，再按需决定是否进阶挑战「{action_label}」。"

    active = closure_enabled(mode)
    if_then_plan = (
        {
            "cue": intention.if_cue,
            "action": intention.then_action,
            "fallback": intention.fallback_action,
            "anchor_habit": intention.anchor_habit,
            "effort_minutes": intention.effort_minutes,
        }
        if intention
        else None
    )
    return {
        "enabled": active,
        "mode": "enabled" if active else "shadow",
        "stage": eff_stage,
        "perceived_control": perceived_control or "unknown",
        "scaffold_type": spec["scaffold_type"],
        "function_code": spec["function_code"],
        "headline": spec["headline"],
        "prompt_directive": spec["prompt_directive"],
        "top_slot_suggestion": top_slot_text,
        "implementation_intention": intention.to_dict() if intention else None,
        "if_then_plan": if_then_plan,
        "barrier_adaptation": barrier_adapt.to_dict(),
        "adaptive_difficulty": difficulty_plan,
        "control_adjustment": spec["control_adjustment"],
    }


# Wave 10A (RQ3): Bounded Contextual Thompson Sampling Framing Bandit
FRAMING_ARMS: Dict[str, Dict[str, str]] = {
    "economic_frame": {
        "label": "节费收益切入",
        "cue": "优先展示可核验的电费/燃气费节省区间，降低行动心理门槛。",
    },
    "carbon_frame": {
        "label": "减碳贡献切入",
        "cue": "强调可比口径的碳减排贡献，强化环保自我认同。",
    },
    "comfort_micro_step": {
        "label": "零不适微步切入",
        "cue": "明确承诺不牺牲体感舒适，先从 1 分钟低摩擦微习惯起步。",
    },
    "if_then_habit_anchor": {
        "label": "情境触发锚定切入",
        "cue": "将行动绑定到已有日常锚点（如睡前/出门前），减少遗忘摩擦。",
    },
}


class ContextualFramingBandit:
    """Zero-LLM bounded Beta-Bernoulli Thompson Sampling bandit over 4 verified framing arms."""

    def __init__(self, db_path: Optional[Any] = None) -> None:
        from pathlib import Path
        import sqlite3
        if db_path is None:
            from paths import DATA_DIR
            db_path = Path(DATA_DIR) / "framing_bandit.db"
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(str(self.db_path), timeout=5) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute(
                """CREATE TABLE IF NOT EXISTS framing_posteriors (
                    user_id TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    arm_id TEXT NOT NULL,
                    alpha REAL NOT NULL DEFAULT 2.0,
                    beta REAL NOT NULL DEFAULT 2.0,
                    pulls INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (user_id, stage, arm_id)
                )"""
            )
            conn.commit()

    def _get_posteriors(self, user_id: str, stage: str) -> Dict[str, tuple[float, float, int]]:
        import sqlite3
        out = {arm: (2.0, 2.0, 0) for arm in FRAMING_ARMS}
        with sqlite3.connect(str(self.db_path), timeout=5) as conn:
            rows = conn.execute(
                "SELECT arm_id, alpha, beta, pulls FROM framing_posteriors WHERE user_id=? AND stage=?",
                (str(user_id), str(stage)),
            ).fetchall()
        for arm_id, a, b, p in rows:
            if arm_id in out:
                out[arm_id] = (max(0.5, float(a)), max(0.5, float(b)), int(p))
        return out

    def select_arm(
        self,
        user_id: str,
        stage: str,
        *,
        seed: Optional[int] = None,
        enabled: Optional[bool] = None,
    ) -> Dict[str, Any]:
        import random
        eff_stage = stage if stage in STAGES_ORDERED else "准备"
        is_on = enabled if enabled is not None else (
            os.getenv("GREEN_AGENT_RSI_FRAMING_BANDIT", "on").strip().lower() != "off"
        )
        default_arm = {
            "无意向": "economic_frame",
            "意向": "comfort_micro_step",
            "准备": "if_then_habit_anchor",
            "行动": "comfort_micro_step",
            "维持": "carbon_frame",
        }.get(eff_stage, "comfort_micro_step")
        if not is_on or not user_id:
            return {
                "enabled": False,
                "stage": eff_stage,
                "arm_id": default_arm,
                **FRAMING_ARMS[default_arm],
                "posterior_mean": 0.5,
                "pulls": 0,
            }
        post = self._get_posteriors(str(user_id), eff_stage)
        rng = random.Random(seed) if seed is not None else random
        sampled = {arm: rng.betavariate(ab[0], ab[1]) for arm, ab in post.items()}
        best = max(sampled.keys(), key=lambda k: (sampled[k], k == default_arm))
        a, b, pulls = post[best]
        return {
            "enabled": True,
            "stage": eff_stage,
            "arm_id": best,
            **FRAMING_ARMS[best],
            "posterior_mean": round(a / (a + b), 4),
            "pulls": pulls,
        }

    def record_outcome(
        self,
        user_id: str,
        stage: str,
        arm_id: str,
        *,
        outcome: str,
    ) -> bool:
        """Update Beta posterior from closed-loop outcome; strictly ignores no_opportunity/no_reply."""
        import sqlite3
        if arm_id not in FRAMING_ARMS or outcome in ("no_opportunity", "no_reply"):
            return False
        reward_map = {"completed": 1.0, "chosen": 0.35, "partial": 0.5, "lapse": 0.0}
        if outcome not in reward_map:
            return False
        r = reward_map[outcome]
        eff_stage = stage if stage in STAGES_ORDERED else "准备"
        post = self._get_posteriors(str(user_id), eff_stage)
        a, b, pulls = post[arm_id]
        # Bounded shrinkage cap prevents unbounded confidence lock-in
        new_a = min(40.0, round(a + r, 4))
        new_b = min(40.0, round(b + (1.0 - r), 4))
        with sqlite3.connect(str(self.db_path), timeout=5) as conn:
            conn.execute(
                """INSERT INTO framing_posteriors (user_id, stage, arm_id, alpha, beta, pulls)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(user_id, stage, arm_id) DO UPDATE SET
                     alpha=excluded.alpha, beta=excluded.beta, pulls=excluded.pulls""",
                (str(user_id), eff_stage, arm_id, new_a, new_b, pulls + 1),
            )
            conn.commit()
        return True


__all__ = [
    "STAGES_ORDERED",
    "STAGE_SCAFFOLD_SPECS",
    "FRAMING_ARMS",
    "ContextualFramingBandit",
    "ImplementationIntention",
    "BarrierAdaptation",
    "closure_enabled",
    "build_implementation_intention",
    "diagnose_barriers_and_adapt",
    "compute_adaptive_difficulty",
    "events_from_completions",
    "load_user_behavior_events",
    "select_behavior_scaffold",
]
