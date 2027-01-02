"""E01: Unified 3-state & 6-state behavior adherence review engine.

Built on top of PlannedOpportunity and compute_adherence_metrics in
src/agent/energy/baseline_contracts.py.

Key behavioral science & research invariants (docs/design/green-agent-research-20270102.md):
- Canonical 6-state mutually exclusive outcomes:
  full_execution, partial_execution, explicit_not_done, no_opportunity, no_reply, technical_missing
  with alias normalization (completed -> full_execution, partial -> partial_execution,
  no_response -> no_reply, etc.).
- Dual-encoded 3-state display badges (symbol + Chinese label):
  ✓ 完整执行 / ◐ 部分执行 / ○ 未回复
- Strict formula & note:
  adherence_rate = completed / eligible_planned_opportunities
  formula_note = "坚持率 = 完整执行 / 应执行项；未回复单列，不计入成功或失败"
- Never cross-action backfill; zero opportunities -> adherence_rate = None (cannot compute).
- Silence (no_reply) or no_opportunity NEVER lowers capability score (capability_penalty = 0.0).
- Withdrawn / unsubscribed users get pending_reminders_cancelled = True and 0 new reminders;
  unconsented users are never assigned to research groups.
"""
from __future__ import annotations

from typing import Any, Collection, Dict, List, Mapping, Optional, Sequence, Set, Union

from .baseline_contracts import (
    ADHERENCE_FORMULA_NOTE,
    ADHERENCE_THREE_STATE_LABELS,
    PlannedOpportunity,
    VALID_OUTCOMES,
    compute_adherence_metrics,
)


OUTCOME_ALIASES: Dict[str, str] = {
    # full_execution
    "full_execution": "full_execution",
    "completed": "full_execution",
    "complete": "full_execution",
    "full": "full_execution",
    "done": "full_execution",
    "完整执行": "full_execution",
    # partial_execution
    "partial_execution": "partial_execution",
    "partial": "partial_execution",
    "half": "partial_execution",
    "部分执行": "partial_execution",
    # explicit_not_done
    "explicit_not_done": "explicit_not_done",
    "not_done": "explicit_not_done",
    "skipped": "explicit_not_done",
    "none": "explicit_not_done",
    "明确未做": "explicit_not_done",
    # no_opportunity
    "no_opportunity": "no_opportunity",
    "no_chance": "no_opportunity",
    "unavailable": "no_opportunity",
    "无机会": "no_opportunity",
    # no_reply
    "no_reply": "no_reply",
    "no_response": "no_reply",
    "silent": "no_reply",
    "silence": "no_reply",
    "unanswered": "no_reply",
    "未回复": "no_reply",
    # technical_missing
    "technical_missing": "technical_missing",
    "tech_missing": "technical_missing",
    "system_missing": "technical_missing",
    "技术缺失": "technical_missing",
}

WITHDRAWN_CONSENT_STATES = frozenset({
    "withdrawn",
    "unsubscribed",
    "revoked",
    "opted_out",
    "declined",
})

GRANTED_CONSENT_STATES = frozenset({
    "granted",
    "consented",
    "active",
    "opted_in",
})

THREE_STATE_BADGE_SPECS = (
    ("full_execution", "completed", "完整执行", "✓"),
    ("partial_execution", "partial", "部分执行", "◐"),
    ("no_reply", "no_response", "未回复", "○"),
)


def normalize_outcome(outcome: str) -> str:
    """Normalize canonical 6-state or alias outcome string to canonical VALID_OUTCOMES."""
    if not isinstance(outcome, str) or not outcome.strip():
        raise ValueError("outcome must be a nonempty string")
    raw = outcome.strip()
    key = raw.lower()
    if key in OUTCOME_ALIASES:
        return OUTCOME_ALIASES[key]
    if raw in OUTCOME_ALIASES:
        return OUTCOME_ALIASES[raw]
    raise ValueError(
        f"Unsupported outcome {outcome!r}; expected one of {sorted(VALID_OUTCOMES)} or known alias"
    )


def build_three_state_badges(counts: Mapping[str, int]) -> List[Dict[str, Any]]:
    """Build dual-encoded 3-state display badges (symbol + label + count)."""
    badges: List[Dict[str, Any]] = []
    for canonical, state, label, symbol in THREE_STATE_BADGE_SPECS:
        badges.append({
            "state": state,
            "canonical_outcome": canonical,
            "label": label,
            "symbol": symbol,
            "display": f"{symbol} {label}",
            "count": int(counts.get(canonical, 0)),
        })
    return badges


def _parse_consent_state(consent_state: Any) -> Dict[str, Any]:
    """Normalize consent_state (None, str, or Mapping) into structured flags."""
    if consent_state is None:
        return {
            "status": "unknown",
            "is_withdrawn": False,
            "is_granted": False,
            "research_grouping_allowed": False,
        }
    if isinstance(consent_state, str):
        norm = consent_state.strip().lower()
        is_withdrawn = norm in WITHDRAWN_CONSENT_STATES
        is_granted = norm in GRANTED_CONSENT_STATES
        return {
            "status": norm or "unknown",
            "is_withdrawn": is_withdrawn,
            "is_granted": is_granted,
            "research_grouping_allowed": is_granted and not is_withdrawn,
        }
    if isinstance(consent_state, Mapping):
        raw_status = str(consent_state.get("status", "unknown") or "unknown").strip().lower()
        explicit_withdrawn = bool(consent_state.get("withdrawn", False)) or bool(
            consent_state.get("unsubscribed", False)
        )
        is_withdrawn = explicit_withdrawn or (raw_status in WITHDRAWN_CONSENT_STATES)
        is_granted = (raw_status in GRANTED_CONSENT_STATES) and not is_withdrawn
        allow_grouping = (
            bool(consent_state.get("research_grouping_allowed", is_granted))
            and is_granted
            and not is_withdrawn
        )
        return {
            "status": "withdrawn" if is_withdrawn else raw_status,
            "is_withdrawn": is_withdrawn,
            "is_granted": is_granted,
            "research_grouping_allowed": allow_grouping,
        }
    raise TypeError("consent_state must be None, str, or Mapping")


class BehaviorAdherenceReviewEngine:
    """Unified 3-state & 6-state behavior adherence review engine (E01)."""

    def normalize_opportunity(
        self,
        item: Union[PlannedOpportunity, Mapping[str, Any]],
    ) -> PlannedOpportunity:
        """Convert a PlannedOpportunity or dict (with alias outcome) into canonical PlannedOpportunity."""
        if isinstance(item, PlannedOpportunity):
            return item
        if isinstance(item, Mapping):
            canonical_outcome = normalize_outcome(str(item.get("outcome", "")))
            return PlannedOpportunity(
                household_alias=str(item["household_alias"]),
                action_id=str(item["action_id"]),
                plan_version=str(item.get("plan_version", "v1")),
                scheduled_at=str(item["scheduled_at"]),
                opportunity_id=str(item["opportunity_id"]),
                decision_id=str(item.get("decision_id", f"dec-{item['opportunity_id']}")),
                outcome=canonical_outcome,
                event_time=item.get("event_time"),
                revision=int(item.get("revision", 1)),
            )
        raise TypeError("Each opportunity must be a PlannedOpportunity or Mapping")

    def evaluate_capability_penalty(
        self,
        opportunities: Sequence[PlannedOpportunity],
    ) -> float:
        """Silence (no_reply) and no_opportunity NEVER penalize capability score."""
        # Explicitly invariant: neither no_reply nor no_opportunity reduces capability score.
        _ = opportunities
        return 0.0

    def evaluate_reminder_gate(
        self,
        household_alias: Optional[str] = None,
        *,
        consent_state: Any = None,
        withdrawn_ids: Optional[Collection[str]] = None,
    ) -> Dict[str, Any]:
        """Check whether reminders may be sent; withdrawn/unsubscribed users get 0 new reminders."""
        consent = _parse_consent_state(consent_state)
        withdrawn_set: Set[str] = {str(x) for x in (withdrawn_ids or ())}
        household_withdrawn = (
            household_alias is not None and str(household_alias) in withdrawn_set
        )
        is_withdrawn = consent["is_withdrawn"] or household_withdrawn
        return {
            "consent_status": "withdrawn" if is_withdrawn else consent["status"],
            "is_withdrawn": is_withdrawn,
            "reminders_allowed": (not is_withdrawn) and consent["is_granted"],
            "pending_reminders_cancelled": is_withdrawn,
            "new_reminders_scheduled": 0,
            "research_grouping_allowed": consent["research_grouping_allowed"] and not is_withdrawn,
        }

    def _enrich_action_metrics(
        self,
        metrics: Dict[str, Any],
        *,
        consent_info: Dict[str, Any],
        withdrawn_triggered: bool,
        withdrawn_excluded_count: int,
    ) -> Dict[str, Any]:
        counts = metrics["counts"]
        total_planned = int(metrics["total_planned"])
        full_count = int(counts["full_execution"])
        partial_count = int(counts["partial_execution"])
        not_done_count = int(counts["explicit_not_done"])
        responded_valid = int(metrics["responded_valid_count"])

        full_planned_rate = metrics["full_adherence_rate"]
        adherence_rate = full_planned_rate
        responded_adherence_rate: Optional[float] = (
            None if responded_valid == 0 else full_count / responded_valid
        )
        response_rate: Optional[float] = (
            None if total_planned == 0 else responded_valid / total_planned
        )
        cannot_compute = total_planned == 0
        display_status = "暂无有效回复" if responded_valid == 0 else "已计算"

        badges = build_three_state_badges(counts)
        enriched = dict(metrics)
        enriched.update({
            "eligible_planned_opportunities": total_planned,
            "completed_count": full_count,
            "partial_count": partial_count,
            "explicit_not_done_count": not_done_count,
            "adherence_numerator": full_count,
            "adherence_denominator": responded_valid,
            "responded_adherence_rate": responded_adherence_rate,
            "response_rate": response_rate,
            "full_planned_rate": full_planned_rate,
            "adherence_rate": adherence_rate,
            "display_status": display_status,
            "cannot_compute": cannot_compute,
            "cannot_compute_reason": "zero_planned_opportunities" if cannot_compute else None,
            "three_state_badges": badges,
            "display_labels": dict(ADHERENCE_THREE_STATE_LABELS),
            "formula_note": ADHERENCE_FORMULA_NOTE,
            "cross_action_backfill": False,
            "capability_penalty": 0.0,
            "silence_penalizes_capability": False,
            "no_opportunity_penalizes_capability": False,
            "consent_status": "withdrawn" if withdrawn_triggered else consent_info["status"],
            "research_grouping_allowed": (
                consent_info["research_grouping_allowed"] and not withdrawn_triggered
            ),
            "pending_reminders_cancelled": withdrawn_triggered,
            "new_reminders_scheduled": 0,
            "reminders_allowed": (not withdrawn_triggered) and consent_info["is_granted"],
            "withdrawn_excluded_count": withdrawn_excluded_count,
            "checkin_to_kwh_conversion": False,
        })
        enriched["export_payload"] = self.build_export_payload(enriched)
        return enriched

    def build_export_payload(self, review_result: Mapping[str, Any]) -> Dict[str, Any]:
        """Build strictly consistent API / UI / export payload."""
        return {
            "action_id": review_result.get("action_id"),
            "adherence_numerator": review_result.get("adherence_numerator"),
            "adherence_denominator": review_result.get("adherence_denominator"),
            "responded_adherence_rate": review_result.get("responded_adherence_rate"),
            "response_rate": review_result.get("response_rate"),
            "full_planned_rate": review_result.get("full_planned_rate"),
            "adherence_rate": review_result.get("adherence_rate"),
            "legacy_encouragement_rate": review_result.get("legacy_encouragement_rate"),
            "display_status": review_result.get("display_status"),
            "three_state_badges": list(review_result.get("three_state_badges") or []),
            "formula_note": review_result.get("formula_note", ADHERENCE_FORMULA_NOTE),
            "capability_penalty": review_result.get("capability_penalty", 0.0),
            "pending_reminders_cancelled": review_result.get("pending_reminders_cancelled", False),
            "new_reminders_scheduled": review_result.get("new_reminders_scheduled", 0),
        }

    def review(
        self,
        opportunities: Sequence[Union[PlannedOpportunity, Mapping[str, Any]]],
        *,
        action_id: Optional[str] = None,
        consent_state: Any = None,
        withdrawn_ids: Optional[Collection[str]] = None,
    ) -> Dict[str, Any]:
        """Run unified 3-state & 6-state adherence review without cross-action backfill."""
        normalized = [self.normalize_opportunity(item) for item in opportunities]
        consent_info = _parse_consent_state(consent_state)
        withdrawn_set: Set[str] = {str(x) for x in (withdrawn_ids or ())}

        # Identify withdrawn records (by household_alias or opportunity_id)
        active_opps: List[PlannedOpportunity] = []
        withdrawn_excluded = 0
        for opp in normalized:
            if opp.household_alias in withdrawn_set or opp.opportunity_id in withdrawn_set:
                withdrawn_excluded += 1
            else:
                active_opps.append(opp)

        withdrawn_triggered = (
            consent_info["is_withdrawn"]
            or withdrawn_excluded > 0
            or bool(withdrawn_set and not normalized)
        )

        # If consent_state itself is withdrawn/unsubscribed, cancel pending reminders and emit 0 new reminders
        eval_opps = [] if consent_info["is_withdrawn"] else active_opps
        if consent_info["is_withdrawn"]:
            withdrawn_excluded = len(normalized)

        # Single action requested or zero active opportunities
        if action_id is not None:
            base = compute_adherence_metrics(eval_opps, action_id=action_id)
            return self._enrich_action_metrics(
                base,
                consent_info=consent_info,
                withdrawn_triggered=withdrawn_triggered,
                withdrawn_excluded_count=withdrawn_excluded,
            )

        if not eval_opps:
            empty_counts = {k: 0 for k in sorted(VALID_OUTCOMES)}
            empty_base = {
                "action_id": None,
                "total_planned": 0,
                "counts": empty_counts,
                "full_adherence_rate": None,
                "legacy_encouragement_rate": None,
                "responded_valid_count": 0,
                "no_reply_count": 0,
                "no_reply_rate": None,
                "no_opportunity_count": 0,
                "technical_missing_count": 0,
                "sensitivity_bounds": {
                    "lower_bound_rate": None,
                    "upper_bound_rate": None,
                },
                "three_state_summary": {
                    ADHERENCE_THREE_STATE_LABELS["full_execution"]: 0,
                    ADHERENCE_THREE_STATE_LABELS["partial_execution"]: 0,
                    ADHERENCE_THREE_STATE_LABELS["no_reply"]: 0,
                },
                "by_action": {},
            }
            return self._enrich_action_metrics(
                empty_base,
                consent_info=consent_info,
                withdrawn_triggered=withdrawn_triggered,
                withdrawn_excluded_count=withdrawn_excluded,
            )

        base = compute_adherence_metrics(eval_opps)
        if base.get("action_id") is not None:
            enriched = self._enrich_action_metrics(
                base,
                consent_info=consent_info,
                withdrawn_triggered=withdrawn_triggered,
                withdrawn_excluded_count=withdrawn_excluded,
            )
            only_act = base["action_id"]
            enriched["by_action"] = {only_act: dict(enriched)}
            return enriched

        # Multiple distinct actions: enrich each action independently, NO cross-action backfill
        enriched_by_action: Dict[str, Dict[str, Any]] = {}
        for act_id, act_metrics in base["by_action"].items():
            act_copy = dict(act_metrics)
            act_copy["action_id"] = act_id
            enriched_by_action[act_id] = self._enrich_action_metrics(
                act_copy,
                consent_info=consent_info,
                withdrawn_triggered=withdrawn_triggered,
                withdrawn_excluded_count=withdrawn_excluded,
            )

        return {
            "action_id": None,
            "adherence_rate": None,
            "cross_action_backfill": False,
            "by_action": enriched_by_action,
            "display_labels": dict(ADHERENCE_THREE_STATE_LABELS),
            "formula_note": ADHERENCE_FORMULA_NOTE,
            "capability_penalty": 0.0,
            "silence_penalizes_capability": False,
            "no_opportunity_penalizes_capability": False,
            "consent_status": "withdrawn" if withdrawn_triggered else consent_info["status"],
            "research_grouping_allowed": (
                consent_info["research_grouping_allowed"] and not withdrawn_triggered
            ),
            "pending_reminders_cancelled": withdrawn_triggered,
            "new_reminders_scheduled": 0,
            "reminders_allowed": (not withdrawn_triggered) and consent_info["is_granted"],
            "withdrawn_excluded_count": withdrawn_excluded,
            "checkin_to_kwh_conversion": False,
        }


_DEFAULT_ENGINE = BehaviorAdherenceReviewEngine()


def review_adherence(
    opportunities: Sequence[Union[PlannedOpportunity, Mapping[str, Any]]],
    *,
    action_id: Optional[str] = None,
    consent_state: Any = None,
    withdrawn_ids: Optional[Collection[str]] = None,
) -> Dict[str, Any]:
    """Convenience entrypoint for E01 behavior adherence review."""
    return _DEFAULT_ENGINE.review(
        opportunities,
        action_id=action_id,
        consent_state=consent_state,
        withdrawn_ids=withdrawn_ids,
    )
