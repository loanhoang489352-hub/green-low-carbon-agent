"""E02 & H02: Adaptive Behavior Intervention, Anti-Harassment Cooldown, and RCT Grouping.

Built on top of:
- src/agent/energy/adherence_review.py (review_adherence, BehaviorAdherenceReviewEngine, normalize_outcome)
- src/agent/energy/baseline_contracts.py (PlannedOpportunity, ADHERENCE_FORMULA_NOTE)

Design & research invariants (docs/design/green-agent-delivery-20270102.md &
docs/design/green-agent-research-20270102.md):
1. Combines TTM stage (precontemplation / contemplation / preparation / action / maintenance),
   3-state adherence history (completed / partial / no_response), and reported barrier
   (forgot / family_disagreement / comfort_loss / budget / none).
2. Anti-harassment cooldown: tracks consecutive trailing no_response outcomes; when
   consecutive_no_response >= cooldown_threshold (default 2), enters cooldown_active=True,
   reminder_action="pause_and_cooldown", new_reminders_scheduled=0, and capability_penalty=0.0
   (silence NEVER lowers capability score).
3. Barrier-specific strategies:
   - forgot -> user-chosen existing habit cue (if_then_habit_cue)
   - family_disagreement -> individual small non-intrusive action
   - comfort_loss -> scale down action intensity or pause
   - budget -> zero-cost behavioral option
   - none -> maintain autonomy plan
4. Consent & withdrawal enforcement: unsubscribed=True, paused=True, or consent_status != "granted"
   sets pending_reminders_cancelled=True, new_reminders_scheduled=0, reminders_allowed=False,
   and re-checks permission before any send/callback.
5. RCT Protocol (H02/E02):
   - Unconsented households are strictly rejected and NEVER placed in control or intervention.
   - Deterministic, idempotent household-level stratified assignment (no duplicates, no cross-arm drift).
   - Withdrawal cancels all future reminders.
   - Arm summary aggregates strictly at household level (never treating repeated days of the same
     household as independent samples), reports mean adherence per arm, difference in means, 95% CI,
     and explicit disclaimer (proves_real_world_effect=False for synthetic traces).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import hashlib
import inspect
import math
from typing import Any, Callable, Collection, Dict, List, Mapping, Optional, Sequence, Set, Tuple, Union

from .adherence_review import (
    BehaviorAdherenceReviewEngine,
    normalize_outcome,
    review_adherence,
)
from .baseline_contracts import ADHERENCE_FORMULA_NOTE, PlannedOpportunity


# ========== Canonical Vocabularies ==========

TTM_STAGES: Tuple[str, ...] = (
    "precontemplation",
    "contemplation",
    "preparation",
    "action",
    "maintenance",
)

_TTM_STAGE_ALIASES: Dict[str, str] = {
    "precontemplation": "precontemplation",
    "无意向": "precontemplation",
    "contemplation": "contemplation",
    "意向": "contemplation",
    "preparation": "preparation",
    "准备": "preparation",
    "action": "action",
    "行动": "action",
    "maintenance": "maintenance",
    "维持": "maintenance",
}

TTM_STAGE_SCAFFOLDS: Dict[str, Dict[str, Any]] = {
    "precontemplation": {
        "stage_zh": "无意向",
        "scaffold_type": "cognitive_reframe",
        "directive": "先不施压，展示与个人最相关的低门槛切入点，由用户自主决定是否了解。",
        "target_intensity": "minimal",
    },
    "contemplation": {
        "stage_zh": "意向",
        "scaffold_type": "tradeoff_comparison",
        "directive": "透明对比省钱、舒适度与操作成本，建议先做一次低后悔小试水。",
        "target_intensity": "low",
    },
    "preparation": {
        "stage_zh": "准备",
        "scaffold_type": "implementation_intention",
        "directive": "制定具体的「如果-就」微计划与遇阻备选，降低首次启动摩擦。",
        "target_intensity": "low_to_moderate",
    },
    "action": {
        "stage_zh": "行动",
        "scaffold_type": "barrier_troubleshooting",
        "directive": "围绕实际障碍排障并缩小步幅，保持可持续节奏，不指责未完成。",
        "target_intensity": "adaptive",
    },
    "maintenance": {
        "stage_zh": "维持",
        "scaffold_type": "autonomy_consolidation",
        "directive": "巩固自主掌控感、防范反弹，按用户意愿决定是否保留低频复盘或进阶。",
        "target_intensity": "user_paced",
    },
}

BARRIER_TYPES: Tuple[str, ...] = (
    "forgot",
    "family_disagreement",
    "comfort_loss",
    "budget",
    "none",
)

_BARRIER_ALIASES: Dict[str, str] = {
    "forgot": "forgot",
    "forgotten": "forgot",
    "forget": "forgot",
    "忘记": "forgot",
    "遗忘": "forgot",
    "family_disagreement": "family_disagreement",
    "family": "family_disagreement",
    "family_conflict": "family_disagreement",
    "家人不同意": "family_disagreement",
    "家庭意见不一致": "family_disagreement",
    "comfort_loss": "comfort_loss",
    "comfort": "comfort_loss",
    "discomfort": "comfort_loss",
    "舒适度受损": "comfort_loss",
    "不舒服": "comfort_loss",
    "budget": "budget",
    "cost": "budget",
    "too_expensive": "budget",
    "预算": "budget",
    "太贵": "budget",
    "none": "none",
    "": "none",
    "无": "none",
}

VALID_RCT_ARMS: Tuple[str, ...] = ("control", "intervention")

SYNTHETIC_RCT_DISCLAIMER = (
    "合成轨迹仅用于验证分组逻辑与家庭层统计口径，不构成真实世界行为或减排效果证明；"
    "真实招募与策略上线须另行完成伦理审查、知情同意与实验预注册。"
)

# Two-tailed 95% Student-t critical values (alpha = 0.05) for Welch-Satterthwaite df
_T_CRIT_95_TABLE: Tuple[Tuple[float, float], ...] = (
    (1.0, 12.706205),
    (2.0, 4.302653),
    (3.0, 3.182446),
    (4.0, 2.776445),
    (5.0, 2.570582),
    (6.0, 2.446912),
    (7.0, 2.364624),
    (8.0, 2.306004),
    (9.0, 2.262157),
    (10.0, 2.228139),
    (12.0, 2.178813),
    (15.0, 2.131450),
    (20.0, 2.085963),
    (25.0, 2.059539),
    (30.0, 2.042272),
    (40.0, 2.021075),
    (60.0, 2.000298),
    (120.0, 1.979930),
    (1000.0, 1.962339),
)
_Z_CRIT_95 = 1.959964


def _require_nonempty_str(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a nonempty string")
    return value.strip()


def normalize_ttm_stage(stage: str) -> str:
    """Normalize English or Chinese TTM stage to canonical lowercase stage name."""
    raw = _require_nonempty_str(stage, "ttm_stage")
    key = raw.lower()
    if key in _TTM_STAGE_ALIASES:
        return _TTM_STAGE_ALIASES[key]
    if raw in _TTM_STAGE_ALIASES:
        return _TTM_STAGE_ALIASES[raw]
    raise ValueError(f"Unsupported ttm_stage {stage!r}; expected one of {TTM_STAGES}")


def normalize_barrier(barrier: Optional[str]) -> str:
    """Normalize reported barrier string to canonical barrier type."""
    if barrier is None:
        return "none"
    if not isinstance(barrier, str):
        raise ValueError("reported_barrier must be a string or None")
    raw = barrier.strip()
    key = raw.lower()
    if key in _BARRIER_ALIASES:
        return _BARRIER_ALIASES[key]
    if raw in _BARRIER_ALIASES:
        return _BARRIER_ALIASES[raw]
    raise ValueError(f"Unsupported reported_barrier {barrier!r}; expected one of {BARRIER_TYPES}")


def _parse_iso_datetime(ts: Union[str, datetime]) -> datetime:
    if isinstance(ts, datetime):
        return ts if ts.tzinfo is not None else ts.replace(tzinfo=timezone.utc)
    raw = _require_nonempty_str(ts, "timestamp")
    norm = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
    if "T" in norm or " " in norm:
        dt = datetime.fromisoformat(norm)
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    d = date.fromisoformat(norm)
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)


def _parse_iso_sort_key(ts: str) -> float:
    return _parse_iso_datetime(ts).timestamp()


def _t_critical_95(df: float) -> float:
    """Interpolate two-tailed 95% Student-t critical value for df >= 1."""
    if not math.isfinite(df) or df <= 0:
        return _Z_CRIT_95
    if df <= 1.0:
        return _T_CRIT_95_TABLE[0][1]
    if df >= _T_CRIT_95_TABLE[-1][0]:
        return _Z_CRIT_95
    for idx in range(len(_T_CRIT_95_TABLE) - 1):
        x0, y0 = _T_CRIT_95_TABLE[idx]
        x1, y1 = _T_CRIT_95_TABLE[idx + 1]
        if x0 <= df <= x1:
            # Linear interpolation in 1/df is very accurate for Student-t quantiles
            inv0, inv1, inv = 1.0 / x0, 1.0 / x1, 1.0 / df
            frac = (inv - inv0) / (inv1 - inv0)
            return y0 + frac * (y1 - y0)
    return _Z_CRIT_95


# ========== E02: Adaptive Behavior Intervention Engine ==========

class AdaptiveInterventionEngine:
    """Adaptive behavior intervention engine with anti-harassment cooldown & consent gating (E02)."""

    def __init__(
        self,
        *,
        cooldown_threshold: int = 2,
        cooldown_hours: float = 48.0,
        max_reminders_per_cycle: int = 1,
    ) -> None:
        if isinstance(cooldown_threshold, bool) or not isinstance(cooldown_threshold, int) or cooldown_threshold < 1:
            raise ValueError("cooldown_threshold must be an integer >= 1")
        if (
            isinstance(cooldown_hours, bool)
            or not isinstance(cooldown_hours, (int, float))
            or not math.isfinite(float(cooldown_hours))
            or float(cooldown_hours) <= 0
        ):
            raise ValueError("cooldown_hours must be a finite number > 0")
        if (
            isinstance(max_reminders_per_cycle, bool)
            or not isinstance(max_reminders_per_cycle, int)
            or max_reminders_per_cycle < 0
        ):
            raise ValueError("max_reminders_per_cycle must be an integer >= 0")
        self.cooldown_threshold = cooldown_threshold
        self.cooldown_hours = float(cooldown_hours)
        self.max_reminders_per_cycle = max_reminders_per_cycle
        self._adherence_engine = BehaviorAdherenceReviewEngine()
        # Shared policy/delivery cache keyed strictly by (experiment_id, household_alias)
        self._policy_cache: Dict[Tuple[str, str], Dict[str, Any]] = {}
        self._dispatched_keys: Set[Tuple[str, str, str]] = set()

    def _trailing_no_response_info(
        self,
        opportunities: Sequence[Union[PlannedOpportunity, Mapping[str, Any]]],
        *,
        action_id: Optional[str] = None,
    ) -> Tuple[int, Optional[datetime]]:
        """Return (consecutive_trailing_no_reply, latest_no_reply_datetime) after deduplicating replays."""
        normalized = [self._adherence_engine.normalize_opportunity(item) for item in opportunities]
        if action_id is not None:
            target = _require_nonempty_str(action_id, "action_id")
            normalized = [o for o in normalized if o.action_id == target]

        # Deduplicate by opportunity_id keeping highest revision (suppresses duplicate deliveries / replays)
        latest: Dict[str, Tuple[int, PlannedOpportunity]] = {}
        for idx, opp in enumerate(normalized):
            existing = latest.get(opp.opportunity_id)
            if existing is None or opp.revision > existing[1].revision:
                latest[opp.opportunity_id] = (idx, opp)
            elif opp.revision == existing[1].revision and opp.outcome != existing[1].outcome:
                raise ValueError(
                    f"Conflicting outcomes for opportunity_id={opp.opportunity_id!r} at revision={opp.revision}"
                )

        ordered = sorted(
            latest.values(),
            key=lambda pair: (_parse_iso_sort_key(pair[1].scheduled_at), pair[0]),
        )

        streak = 0
        latest_ts: Optional[datetime] = None
        for _, opp in reversed(ordered):
            if opp.outcome == "no_reply":
                if latest_ts is None:
                    ts_str = opp.event_time or opp.scheduled_at
                    latest_ts = _parse_iso_datetime(ts_str)
                streak += 1
            else:
                break
        return streak, latest_ts

    def count_consecutive_no_response(
        self,
        opportunities: Sequence[Union[PlannedOpportunity, Mapping[str, Any]]],
        *,
        action_id: Optional[str] = None,
    ) -> int:
        """Count consecutive trailing no_reply/no_response outcomes in chronological order."""
        streak, _ = self._trailing_no_response_info(opportunities, action_id=action_id)
        return streak

    def recommend_barrier_strategy(
        self,
        reported_barrier: Optional[str],
        *,
        action_id: Optional[str] = None,
        user_chosen_habit_cue: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Return barrier-specific intervention strategy without lowering capability score."""
        barrier = normalize_barrier(reported_barrier)
        clean_cue = (
            user_chosen_habit_cue.strip()
            if isinstance(user_chosen_habit_cue, str) and user_chosen_habit_cue.strip()
            else None
        )

        if barrier == "forgot":
            if clean_cue:
                prompt = f"使用你自选的原有习惯作为触发点：每当「{clean_cue}」时，顺手执行该动作。"
            else:
                prompt = "请由你自选一个每天已有的稳定习惯作为触发点（例如睡前关灯或晚饭后收拾），建立「如果-就」提示。"
            return {
                "barrier": "forgot",
                "strategy_code": "if_then_habit_cue",
                "title": "绑定自选原有习惯触发点",
                "user_chosen_habit_cue": clean_cue,
                "requires_user_habit_choice": clean_cue is None,
                "if_then_plan": {
                    "if_habit": clean_cue or "待用户自选原有习惯",
                    "then_action": action_id or "当前低碳微行动",
                    "user_chosen": clean_cue is not None,
                },
                "guidance": prompt,
                "capability_penalty": 0.0,
            }

        if barrier == "family_disagreement":
            return {
                "barrier": "family_disagreement",
                "strategy_code": "individual_small_non_intrusive_action",
                "title": "切换为个人可独立完成的小行动",
                "solo_only": True,
                "non_intrusive": True,
                "action_scope": "individual_only",
                "guidance": "不要求改变公共区域或他人习惯，改选仅由个人独立完成、零打扰的小动作（如关闭个人书桌插排或个人通勤调整）。",
                "capability_penalty": 0.0,
            }

        if barrier == "comfort_loss":
            return {
                "barrier": "comfort_loss",
                "strategy_code": "scale_down_or_pause",
                "title": "缩小行动幅度或随时暂停",
                "intensity_adjustment": "scale_down_or_pause",
                "allow_pause": True,
                "guidance": "舒适度优先：立即缩小步幅（例如缩短执行时长、降低温控幅度）或先暂停该项，不计入失败也不降低能力评分。",
                "capability_penalty": 0.0,
            }

        if barrier == "budget":
            return {
                "barrier": "budget",
                "strategy_code": "zero_cost_behavioral_option",
                "title": "优先零成本行为选项",
                "zero_upfront_cost": True,
                "guidance": "仅保留零额外花销的日常行为调整，不推荐需要购置新设备的方案。",
                "capability_penalty": 0.0,
            }

        return {
            "barrier": "none",
            "strategy_code": "maintain_autonomy_plan",
            "title": "维持当前自主节奏",
            "guidance": "按你当前的节奏继续执行；可随时自行修改计划、暂停提醒或退出。",
            "capability_penalty": 0.0,
        }

    def check_send_permission(
        self,
        *,
        consent_status: Optional[str] = "granted",
        unsubscribed: bool = False,
        paused: bool = False,
        cooldown_active: bool = False,
        cooldown_until: Optional[Union[str, datetime]] = None,
        now: Optional[Union[str, datetime]] = None,
        household_alias: Optional[str] = None,
        assignment_store: Optional["ExperimentAssignmentStore"] = None,
        experiment_id: Optional[str] = None,
        require_intervention_arm: bool = True,
    ) -> Dict[str, Any]:
        """Re-check consent, pause, unsubscribe, withdrawal, arm, and cooldown before any send/callback."""
        norm_consent = (
            consent_status.strip().lower()
            if isinstance(consent_status, str) and consent_status.strip()
            else "unknown"
        )

        store_withdrawn = False
        assigned_arm: Optional[str] = None
        if (
            assignment_store is not None
            and household_alias is not None
            and experiment_id is not None
        ):
            store_withdrawn = assignment_store.is_withdrawn(experiment_id, household_alias)
            rec = assignment_store.get_assignment(experiment_id, household_alias)
            if rec is not None:
                assigned_arm = rec.get("arm")

        if unsubscribed or store_withdrawn or norm_consent in {"withdrawn", "unsubscribed", "revoked", "opted_out"}:
            return {
                "allowed": False,
                "reminders_allowed": False,
                "pending_reminders_cancelled": True,
                "new_reminders_scheduled": 0,
                "reason": "withdrawn_or_unsubscribed",
                "rechecked_before_dispatch": True,
            }

        if paused:
            return {
                "allowed": False,
                "reminders_allowed": False,
                "pending_reminders_cancelled": True,
                "new_reminders_scheduled": 0,
                "reason": "paused_by_user",
                "rechecked_before_dispatch": True,
            }

        if norm_consent != "granted":
            return {
                "allowed": False,
                "reminders_allowed": False,
                "pending_reminders_cancelled": True,
                "new_reminders_scheduled": 0,
                "reason": f"consent_not_granted:{norm_consent}",
                "rechecked_before_dispatch": True,
            }

        if (
            assignment_store is not None
            and household_alias is not None
            and experiment_id is not None
            and require_intervention_arm
        ):
            if assigned_arm is None:
                return {
                    "allowed": False,
                    "reminders_allowed": False,
                    "pending_reminders_cancelled": True,
                    "new_reminders_scheduled": 0,
                    "reason": "household_not_assigned",
                    "rechecked_before_dispatch": True,
                }
            if assigned_arm != "intervention":
                return {
                    "allowed": False,
                    "reminders_allowed": False,
                    "pending_reminders_cancelled": False,
                    "new_reminders_scheduled": 0,
                    "reason": "control_arm_no_intervention_nudge",
                    "rechecked_before_dispatch": True,
                }

        # Check explicit or cached per-household cooldown window [t, t + cooldown_hours)
        effective_cooldown_active = bool(cooldown_active)
        eff_until_dt: Optional[datetime] = _parse_iso_datetime(cooldown_until) if cooldown_until is not None else None
        if eff_until_dt is None and household_alias is not None:
            cache_key = (experiment_id or "__default__", household_alias)
            cached = self._policy_cache.get(cache_key)
            if cached and cached.get("cooldown_until") is not None:
                eff_until_dt = _parse_iso_datetime(cached["cooldown_until"])
        if eff_until_dt is not None and now is not None:
            now_dt = _parse_iso_datetime(now)
            effective_cooldown_active = now_dt < eff_until_dt

        if effective_cooldown_active:
            return {
                "allowed": False,
                "reminders_allowed": False,
                "pending_reminders_cancelled": False,
                "new_reminders_scheduled": 0,
                "reason": "anti_harassment_cooldown",
                "rechecked_before_dispatch": True,
            }

        return {
            "allowed": True,
            "reminders_allowed": True,
            "pending_reminders_cancelled": False,
            "new_reminders_scheduled": self.max_reminders_per_cycle,
            "reason": "permitted",
            "rechecked_before_dispatch": True,
        }

    def execute_reminder_callback(
        self,
        callback: Callable[..., Any],
        *,
        payload: Optional[Mapping[str, Any]] = None,
        consent_status: Optional[str] = "granted",
        unsubscribed: bool = False,
        paused: bool = False,
        cooldown_active: bool = False,
        cooldown_until: Optional[Union[str, datetime]] = None,
        now: Optional[Union[str, datetime]] = None,
        household_alias: Optional[str] = None,
        assignment_store: Optional["ExperimentAssignmentStore"] = None,
        experiment_id: Optional[str] = None,
        require_intervention_arm: bool = True,
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Re-verify permission & idempotency right before invoking a reminder send/callback."""
        perm = self.check_send_permission(
            consent_status=consent_status,
            unsubscribed=unsubscribed,
            paused=paused,
            cooldown_active=cooldown_active,
            cooldown_until=cooldown_until,
            now=now,
            household_alias=household_alias,
            assignment_store=assignment_store,
            experiment_id=experiment_id,
            require_intervention_arm=require_intervention_arm,
        )
        if not perm["allowed"]:
            return {
                "dispatched": False,
                "deduplicated": False,
                "callback_invoked": False,
                "callback_result": None,
                "reminders_allowed": False,
                "pending_reminders_cancelled": perm["pending_reminders_cancelled"],
                "new_reminders_scheduled": 0,
                "reason": perm["reason"],
                "rechecked_before_dispatch": True,
            }

        if idempotency_key is not None:
            dedup_key = (
                experiment_id or "__default__",
                household_alias or "__default__",
                _require_nonempty_str(idempotency_key, "idempotency_key"),
            )
            if dedup_key in self._dispatched_keys:
                return {
                    "dispatched": False,
                    "deduplicated": True,
                    "callback_invoked": False,
                    "callback_result": None,
                    "reminders_allowed": True,
                    "pending_reminders_cancelled": False,
                    "new_reminders_scheduled": 0,
                    "reason": "duplicate_delivery_suppressed",
                    "rechecked_before_dispatch": True,
                }
            self._dispatched_keys.add(dedup_key)

        sig = inspect.signature(callback)
        if len(sig.parameters) == 0:
            cb_result = callback()
        else:
            cb_result = callback(dict(payload) if payload is not None else {})

        return {
            "dispatched": True,
            "deduplicated": False,
            "callback_invoked": True,
            "callback_result": cb_result,
            "reminders_allowed": True,
            "pending_reminders_cancelled": False,
            "new_reminders_scheduled": perm["new_reminders_scheduled"],
            "reason": "dispatched",
            "rechecked_before_dispatch": True,
        }

    def evaluate(
        self,
        opportunities: Sequence[Union[PlannedOpportunity, Mapping[str, Any]]],
        *,
        ttm_stage: str,
        reported_barrier: Optional[str] = "none",
        action_id: Optional[str] = None,
        household_alias: Optional[str] = None,
        consent_status: Optional[str] = "granted",
        unsubscribed: bool = False,
        paused: bool = False,
        user_chosen_habit_cue: Optional[str] = None,
        cooldown_threshold: Optional[int] = None,
        cooldown_hours: Optional[float] = None,
        now: Optional[Union[str, datetime]] = None,
        withdrawn_ids: Optional[Collection[str]] = None,
        assignment_store: Optional["ExperimentAssignmentStore"] = None,
        experiment_id: Optional[str] = None,
        require_intervention_arm: bool = True,
    ) -> Dict[str, Any]:
        """Produce adaptive intervention plan combining TTM stage, adherence history, barrier, and consent."""
        stage = normalize_ttm_stage(ttm_stage)
        barrier = normalize_barrier(reported_barrier)
        threshold = self.cooldown_threshold if cooldown_threshold is None else cooldown_threshold
        if isinstance(threshold, bool) or not isinstance(threshold, int) or threshold < 1:
            raise ValueError("cooldown_threshold must be an integer >= 1")
        eff_cooldown_hours = self.cooldown_hours if cooldown_hours is None else float(cooldown_hours)
        if not math.isfinite(eff_cooldown_hours) or eff_cooldown_hours <= 0:
            raise ValueError("cooldown_hours must be a finite number > 0")

        # Determine effective consent state for E01 review_adherence
        store_withdrawn = (
            assignment_store is not None
            and household_alias is not None
            and experiment_id is not None
            and assignment_store.is_withdrawn(experiment_id, household_alias)
        )
        effective_consent = "withdrawn" if (unsubscribed or store_withdrawn) else (consent_status or "unknown")
        adherence = review_adherence(
            opportunities,
            action_id=action_id,
            consent_state=effective_consent,
            withdrawn_ids=withdrawn_ids,
        )

        # Count trailing consecutive no_response outcomes (deduplicated against replays)
        consecutive_no_response, latest_no_response_dt = self._trailing_no_response_info(
            opportunities,
            action_id=action_id,
        )
        cooldown_until_dt: Optional[datetime] = None
        if consecutive_no_response >= threshold:
            if latest_no_response_dt is not None:
                cooldown_until_dt = latest_no_response_dt + timedelta(hours=eff_cooldown_hours)
            if now is not None and cooldown_until_dt is not None:
                cooldown_active = _parse_iso_datetime(now) < cooldown_until_dt
            else:
                cooldown_active = True
        else:
            cooldown_active = False

        # Update per-household isolated policy cache (never leaks across households)
        if household_alias is not None:
            cache_key = (experiment_id or "__default__", household_alias)
            self._policy_cache[cache_key] = {
                "consecutive_no_response": consecutive_no_response,
                "cooldown_active": cooldown_active,
                "cooldown_until": cooldown_until_dt.isoformat() if cooldown_until_dt is not None else None,
            }

        # Permission gate (consent / unsubscribe / pause / withdrawal / arm / cooldown)
        perm = self.check_send_permission(
            consent_status=consent_status,
            unsubscribed=unsubscribed,
            paused=paused,
            cooldown_active=cooldown_active,
            cooldown_until=cooldown_until_dt,
            now=now,
            household_alias=household_alias,
            assignment_store=assignment_store,
            experiment_id=experiment_id,
            require_intervention_arm=require_intervention_arm,
        )

        if perm["pending_reminders_cancelled"]:
            if unsubscribed or store_withdrawn:
                reminder_action = "cancel_all_reminders_unsubscribed"
            elif paused:
                reminder_action = "pause_by_user"
            else:
                reminder_action = "block_without_consent"
        elif perm["reason"] == "control_arm_no_intervention_nudge":
            reminder_action = "control_arm_frozen_baseline"
        elif cooldown_active:
            reminder_action = "pause_and_cooldown"
        elif consecutive_no_response == 1:
            reminder_action = "gentle_low_frequency_check_in"
        else:
            reminder_action = "schedule_adaptive_nudge"

        barrier_strategy = self.recommend_barrier_strategy(
            barrier,
            action_id=action_id,
            user_chosen_habit_cue=user_chosen_habit_cue,
        )

        return {
            "household_alias": household_alias,
            "action_id": action_id,
            "ttm_stage": stage,
            "stage_scaffold": dict(TTM_STAGE_SCAFFOLDS[stage]),
            "reported_barrier": barrier,
            "barrier_strategy": barrier_strategy,
            "adherence_review": adherence,
            "formula_note": ADHERENCE_FORMULA_NOTE,
            "consecutive_no_response": consecutive_no_response,
            "cooldown_threshold": threshold,
            "cooldown_hours": eff_cooldown_hours,
            "cooldown_until": cooldown_until_dt.isoformat() if cooldown_until_dt is not None else None,
            "cooldown_active": cooldown_active,
            "reminder_action": reminder_action,
            "reminders_allowed": perm["reminders_allowed"],
            "pending_reminders_cancelled": perm["pending_reminders_cancelled"],
            "new_reminders_scheduled": perm["new_reminders_scheduled"],
            "permission_reason": perm["reason"],
            "permission_recheck_required_before_send": True,
            "capability_penalty": 0.0,
            "silence_penalizes_capability": False,
            "consent_status": "withdrawn" if (unsubscribed or store_withdrawn) else str(consent_status or "unknown").strip().lower(),
            "unsubscribed": bool(unsubscribed or store_withdrawn),
            "paused": bool(paused),
            "user_controls": {
                "can_correct": True,
                "can_pause": True,
                "can_withdraw": True,
                "can_edit_habit_cue": True,
            },
        }


# ========== H02/E02: Household-Level Stratified RCT Store & Arm Summary ==========

class ExperimentAssignmentStore:
    """Deterministic, idempotent household-level stratified RCT assignment & summary store (H02/E02)."""

    def __init__(self) -> None:
        # Keyed by (experiment_id, household_alias)
        self._assignments: Dict[Tuple[str, str], Dict[str, Any]] = {}
        # Explicitly withdrawn households even if never assigned
        self._withdrawn: Dict[Tuple[str, str], Dict[str, Any]] = {}
        self._adherence_engine = BehaviorAdherenceReviewEngine()

    @staticmethod
    def _deterministic_arm_and_receipt(
        *,
        seed: str,
        experiment_id: str,
        strata_key: str,
        household_alias: str,
    ) -> Tuple[str, str]:
        payload = f"{seed}|{experiment_id}|{strata_key}|{household_alias}".encode("utf-8")
        digest = hashlib.sha256(payload).digest()
        arm = "control" if (digest[0] % 2 == 0) else "intervention"
        receipt_hash = hashlib.sha256(
            f"{seed}|{experiment_id}|{strata_key}|{household_alias}|{arm}".encode("utf-8")
        ).hexdigest()[:16]
        return arm, f"rct-{receipt_hash}"

    def assign_household(
        self,
        household_alias: str,
        *,
        consented: bool,
        strata_key: str,
        experiment_id: str,
        seed: str = "rct-v1",
    ) -> Dict[str, Any]:
        """Assign a consented household deterministically & idempotently to control or intervention."""
        hh = _require_nonempty_str(household_alias, "household_alias")
        strata = _require_nonempty_str(strata_key, "strata_key")
        exp_id = _require_nonempty_str(experiment_id, "experiment_id")
        seed_val = _require_nonempty_str(seed, "seed")
        if not isinstance(consented, bool):
            raise TypeError("consented must be a boolean")

        key = (exp_id, hh)

        if not consented:
            return {
                "assigned": False,
                "arm": None,
                "reason": "consent_required",
                "household_alias": hh,
                "experiment_id": exp_id,
                "strata_key": strata,
                "assignment_receipt": None,
                "consented": False,
                "withdrawn": key in self._withdrawn,
                "reminders_allowed": False,
                "pending_reminders_cancelled": key in self._withdrawn,
                "new_reminders_scheduled": 0,
                "idempotent_replay": False,
            }

        # Idempotent replay: return existing locked assignment without duplicate row or cross-arm switch
        existing = self._assignments.get(key)
        if existing is not None:
            replay = dict(existing)
            replay["idempotent_replay"] = True
            return replay

        # If household previously withdrew before assignment, do not assign
        if key in self._withdrawn:
            return {
                "assigned": False,
                "arm": None,
                "reason": "previously_withdrawn",
                "household_alias": hh,
                "experiment_id": exp_id,
                "strata_key": strata,
                "assignment_receipt": None,
                "consented": False,
                "withdrawn": True,
                "reminders_allowed": False,
                "pending_reminders_cancelled": True,
                "new_reminders_scheduled": 0,
                "idempotent_replay": False,
            }

        arm, receipt = self._deterministic_arm_and_receipt(
            seed=seed_val,
            experiment_id=exp_id,
            strata_key=strata,
            household_alias=hh,
        )
        record: Dict[str, Any] = {
            "assigned": True,
            "arm": arm,
            "reason": "assigned",
            "household_alias": hh,
            "experiment_id": exp_id,
            "strata_key": strata,
            "seed": seed_val,
            "assignment_receipt": receipt,
            "consented": True,
            "withdrawn": False,
            "reminders_allowed": True,
            "pending_reminders_cancelled": False,
            "new_reminders_scheduled": 0,
            "idempotent_replay": False,
        }
        self._assignments[key] = record
        return dict(record)

    def withdraw_household(
        self,
        experiment_id: str,
        household_alias: str,
        *,
        reason: str = "user_withdrawn",
    ) -> Dict[str, Any]:
        """Withdraw a household from the experiment and cancel all future reminders."""
        exp_id = _require_nonempty_str(experiment_id, "experiment_id")
        hh = _require_nonempty_str(household_alias, "household_alias")
        key = (exp_id, hh)

        existing = self._assignments.get(key)
        if existing is not None:
            existing["withdrawn"] = True
            existing["consented"] = False
            existing["reminders_allowed"] = False
            existing["pending_reminders_cancelled"] = True
            existing["new_reminders_scheduled"] = 0
            existing["withdrawal_reason"] = reason

        withdrawal_record = {
            "experiment_id": exp_id,
            "household_alias": hh,
            "withdrawn": True,
            "consented": False,
            "arm": existing["arm"] if existing is not None else None,
            "assignment_receipt": existing["assignment_receipt"] if existing is not None else None,
            "reminders_allowed": False,
            "pending_reminders_cancelled": True,
            "new_reminders_scheduled": 0,
            "reason": reason,
        }
        self._withdrawn[key] = withdrawal_record
        return dict(withdrawal_record)

    def get_assignment(self, experiment_id: str, household_alias: str) -> Optional[Dict[str, Any]]:
        rec = self._assignments.get((experiment_id, household_alias))
        return dict(rec) if rec is not None else None

    def list_assignments(self, experiment_id: Optional[str] = None) -> List[Dict[str, Any]]:
        if experiment_id is None:
            return [dict(v) for v in self._assignments.values()]
        return [
            dict(v)
            for (exp_id, _), v in self._assignments.items()
            if exp_id == experiment_id
        ]

    def is_withdrawn(self, experiment_id: str, household_alias: str) -> bool:
        key = (experiment_id, household_alias)
        if key in self._withdrawn:
            return True
        rec = self._assignments.get(key)
        return bool(rec and rec.get("withdrawn", False))

    def is_reminder_allowed(self, experiment_id: str, household_alias: str) -> bool:
        key = (experiment_id, household_alias)
        if key in self._withdrawn:
            return False
        rec = self._assignments.get(key)
        if rec is None:
            return False
        return bool(rec.get("consented", False) and not rec.get("withdrawn", False) and rec.get("reminders_allowed", False))

    @staticmethod
    def _arm_stats(
        household_rates: Dict[str, float],
        observation_count: int,
    ) -> Dict[str, Any]:
        n = len(household_rates)
        values = list(household_rates.values())
        if n == 0:
            return {
                "household_count": 0,
                "observation_count": observation_count,
                "mean_adherence_rate": None,
                "std_adherence_rate": None,
                "se_adherence_rate": None,
                "per_household_rates": {},
            }
        mean_val = sum(values) / n
        if n >= 2:
            var = sum((x - mean_val) ** 2 for x in values) / (n - 1)
            std_val: Optional[float] = math.sqrt(var)
            se_val: Optional[float] = std_val / math.sqrt(n)
        else:
            std_val = None
            se_val = None
        return {
            "household_count": n,
            "observation_count": observation_count,
            "mean_adherence_rate": mean_val,
            "std_adherence_rate": std_val,
            "se_adherence_rate": se_val,
            "per_household_rates": dict(household_rates),
        }

    def summarize_rct_arms(
        self,
        experiment_id: str,
        household_records: Sequence[Union[PlannedOpportunity, Mapping[str, Any]]],
        *,
        action_id: Optional[str] = None,
        is_synthetic: bool = True,
        include_withdrawn: bool = False,
    ) -> Dict[str, Any]:
        """Summarize RCT arms strictly at household level (never treating repeated days as independent)."""
        exp_id = _require_nonempty_str(experiment_id, "experiment_id")

        # Group observations by household_alias
        opps_by_hh: Dict[str, List[PlannedOpportunity]] = {}
        direct_rate_by_hh: Dict[str, float] = {}
        explicit_arm_by_hh: Dict[str, str] = {}
        obs_count_by_hh: Dict[str, int] = {}

        for item in household_records:
            if isinstance(item, PlannedOpportunity):
                hh = item.household_alias
                opps_by_hh.setdefault(hh, []).append(item)
                obs_count_by_hh[hh] = obs_count_by_hh.get(hh, 0) + 1
                continue

            if not isinstance(item, Mapping):
                raise TypeError("Each entry in household_records must be a PlannedOpportunity or Mapping")

            hh = _require_nonempty_str(item.get("household_alias"), "household_alias")
            if "arm" in item and item["arm"] in VALID_RCT_ARMS:
                explicit_arm_by_hh[hh] = str(item["arm"])

            if "opportunities" in item and isinstance(item["opportunities"], Sequence):
                for sub in item["opportunities"]:
                    opp = self._adherence_engine.normalize_opportunity(sub)
                    opps_by_hh.setdefault(hh, []).append(opp)
                    obs_count_by_hh[hh] = obs_count_by_hh.get(hh, 0) + 1
            elif "outcome" in item:
                opp = self._adherence_engine.normalize_opportunity(item)
                opps_by_hh.setdefault(hh, []).append(opp)
                obs_count_by_hh[hh] = obs_count_by_hh.get(hh, 0) + 1
            elif "adherence_rate" in item:
                rate = item["adherence_rate"]
                if rate is not None:
                    val = float(rate)
                    if not math.isfinite(val) or val < 0.0 or val > 1.0:
                        raise ValueError(f"adherence_rate for {hh!r} must be finite in [0, 1]")
                    direct_rate_by_hh[hh] = val
                    obs_count_by_hh[hh] = obs_count_by_hh.get(hh, 0) + int(item.get("observation_count", 1))
                else:
                    opps_by_hh.setdefault(hh, [])
            else:
                raise ValueError(
                    "Mapping record must contain 'outcome', 'opportunities', or 'adherence_rate'"
                )

        all_households = sorted(set(opps_by_hh.keys()) | set(direct_rate_by_hh.keys()))
        arm_rates: Dict[str, Dict[str, float]] = {"control": {}, "intervention": {}}
        arm_obs_counts: Dict[str, int] = {"control": 0, "intervention": 0}
        unassigned_excluded: List[str] = []
        withdrawn_excluded: List[str] = []
        zero_opportunity_households: List[str] = []

        for hh in all_households:
            assigned_rec = self._assignments.get((exp_id, hh))
            is_hh_withdrawn = self.is_withdrawn(exp_id, hh)

            if assigned_rec is not None:
                arm = assigned_rec["arm"]
            elif hh in explicit_arm_by_hh:
                arm = explicit_arm_by_hh[hh]
            else:
                unassigned_excluded.append(hh)
                continue

            if is_hh_withdrawn and not include_withdrawn:
                withdrawn_excluded.append(hh)
                continue

            if hh in opps_by_hh:
                opps = opps_by_hh[hh]
                if action_id is not None:
                    opps = [o for o in opps if o.action_id == action_id]
                if not opps:
                    zero_opportunity_households.append(hh)
                    continue
                # Compute single household adherence rate (full_execution / total_planned)
                hh_review = review_adherence(opps, action_id=action_id if action_id is not None else opps[0].action_id)
                rate = hh_review.get("adherence_rate")
                if rate is None:
                    zero_opportunity_households.append(hh)
                    continue
                arm_rates[arm][hh] = float(rate)
                arm_obs_counts[arm] += len(opps)
            elif hh in direct_rate_by_hh:
                arm_rates[arm][hh] = direct_rate_by_hh[hh]
                arm_obs_counts[arm] += obs_count_by_hh.get(hh, 1)
            else:
                zero_opportunity_households.append(hh)

        control_stats = self._arm_stats(arm_rates["control"], arm_obs_counts["control"])
        intervention_stats = self._arm_stats(arm_rates["intervention"], arm_obs_counts["intervention"])

        mean_c = control_stats["mean_adherence_rate"]
        mean_t = intervention_stats["mean_adherence_rate"]
        n_c = control_stats["household_count"]
        n_t = intervention_stats["household_count"]

        difference_in_means: Optional[float] = None
        se_diff: Optional[float] = None
        ci_95: Optional[List[float]] = None
        ci_status = "computed"

        if mean_c is not None and mean_t is not None:
            difference_in_means = mean_t - mean_c
            if n_c >= 2 and n_t >= 2:
                s_c = control_stats["std_adherence_rate"]
                s_t = intervention_stats["std_adherence_rate"]
                assert s_c is not None and s_t is not None
                var_c = (s_c ** 2) / n_c
                var_t = (s_t ** 2) / n_t
                se_diff = math.sqrt(var_c + var_t)
                if se_diff == 0.0:
                    ci_95 = [difference_in_means, difference_in_means]
                else:
                    denom = ((var_t ** 2) / (n_t - 1)) + ((var_c ** 2) / (n_c - 1))
                    df = ((var_t + var_c) ** 2) / denom if denom > 0 else float(n_t + n_c - 2)
                    t_crit = _t_critical_95(df)
                    margin = t_crit * se_diff
                    ci_95 = [difference_in_means - margin, difference_in_means + margin]
            else:
                ci_status = "insufficient_households_for_ci"
        else:
            ci_status = "insufficient_arms"

        return {
            "experiment_id": exp_id,
            "action_id": action_id,
            "unit_of_analysis": "household",
            "treats_repeated_days_as_independent": False,
            "arms": {
                "control": control_stats,
                "intervention": intervention_stats,
            },
            "difference_in_means": difference_in_means,
            "se_difference": se_diff,
            "ci_95": ci_95,
            "ci_status": ci_status,
            "unassigned_excluded_households": unassigned_excluded,
            "withdrawn_excluded_households": withdrawn_excluded,
            "zero_opportunity_households": zero_opportunity_households,
            "is_synthetic": bool(is_synthetic),
            "proves_real_world_effect": False,
            "research_disclaimer": SYNTHETIC_RCT_DISCLAIMER,
        }
