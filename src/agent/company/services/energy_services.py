"""Energy department service wiring for the company adapter.

Pure synchronous functions only: no LLM, no network, no database. Each service
receives the scope-trimmed role context from ``scope.scoped_context`` and always
returns a dict carrying ``status`` / ``summary`` / ``evidence_refs``. Internal
exception text is never copied into the returned dict.

Wired here:
  - ``reviewer``: delegates to ``agent.energy.constraint_application.evaluate_candidates``
    (existing household hard-constraint rules, no new ranking).
  - ``estimate``: delegates to ``agent.energy.estimation.household_electricity_scenario``
    when the ctx carries a household dict (or HouseholdProfile).
  - ``presenter``: passes plan/alternatives/sources through; optionally attaches a
    display-only summary from ``agent.energy.presentation.energy_presentation`` when
    the plan object exposes a profile snapshot. It never fabricates a response
    object or artifact and never claims anything was written or executed.

Not wired in this slice (no fake fallback is registered):
  - ``intake``: depends on the full domain intake stack (profile store, slot
    state, questionnaire queue).
  - ``candidates``: depends on the planner + profile/model stack to generate ranked
    candidate actions.
  - ``weekly``: depends on the weekly tracker/plan persistence stack.
"""
from __future__ import annotations

from typing import Any, Callable, Mapping, Optional

from agent.energy import constraint_application, estimation, presentation, policies
from agent.energy.delegation import should_ask_confirmation
from agent.energy.models import HouseholdProfile

_REVIEWER_SUMMARY_EMPTY = "没有可审核的候选行动"
_REVIEWER_SUMMARY_ALL_EXCLUDED = "所有候选均被家庭约束排除"
_PRESENTER_SUMMARY = "已整理节能方案"


def _ctx(ctx: Any) -> dict:
    return ctx if isinstance(ctx, dict) else {}


def _evidence_refs(ctx: dict) -> list:
    return list(ctx.get("evidence_refs") or [])


def _blocked(reason_code: str, summary: str, evidence_refs: list, data: Optional[dict] = None) -> dict:
    out = {
        "status": "blocked",
        "reason_code": reason_code,
        "summary": summary,
        "evidence_refs": evidence_refs,
    }
    if data is not None:
        out["data"] = data
    return out


def _extract_ids(candidates: Any) -> list:
    ids: list = []
    seen: set = set()
    if not isinstance(candidates, (list, tuple)):
        return ids
    for item in candidates:
        value = None
        if isinstance(item, str):
            value = item
        elif isinstance(item, dict):
            raw = item.get("id")
            if not raw:
                raw = item.get("candidate_id")
            if isinstance(raw, str):
                value = raw
        if value is None or value in seen:
            continue
        seen.add(value)
        ids.append(value)
    return ids


def _profile_from_constraints(constraints: Any) -> Any:
    if isinstance(constraints, dict):
        return constraints
    if isinstance(constraints, list) and all(isinstance(item, str) for item in constraints):
        return {"excluded_actions": list(constraints)}
    return {}


def reviewer_service(ctx: dict) -> dict:
    """Review candidate actions against existing household hard constraints."""
    ctx = _ctx(ctx)
    evidence_refs = _evidence_refs(ctx)
    try:
        ids = _extract_ids(ctx.get("candidates"))
        if not ids:
            return _blocked("NO_CANDIDATES", _REVIEWER_SUMMARY_EMPTY, evidence_refs)
        if any(item not in policies.APPLIANCE_SAVINGS for item in ids):
            return _blocked("INVALID_CANDIDATES", "候选行动标识无效", evidence_refs)
        profile = _profile_from_constraints(ctx.get("constraints"))
        kept, application = constraint_application.evaluate_candidates(ids, profile)
        kept_ids = list(kept)
        if not kept_ids:
            return _blocked(
                "ALL_EXCLUDED",
                _REVIEWER_SUMMARY_ALL_EXCLUDED,
                evidence_refs,
                data={"application": application},
            )
        level = ctx.get("delegation_level")
        needs_confirmation = bool(
            isinstance(level, int)
            and not isinstance(level, bool)
            and should_ask_confirmation(level)
        )
        return {
            "status": "ok",
            "summary": f"审核通过 {len(kept_ids)}/{len(ids)} 项",
            "evidence_refs": evidence_refs,
            "data": {
                "kept_ids": kept_ids,
                "application": application,
                "needs_confirmation": needs_confirmation,
            },
        }
    except ValueError:
        return _blocked("INVALID_CANDIDATES", "候选行动标识无效", evidence_refs)
    except Exception:
        return _blocked("REVIEW_ERROR", "约束审核不可用", evidence_refs)


def estimate_service(ctx: dict) -> dict:
    """Deterministic bill-based household electricity scenario estimate."""
    ctx = _ctx(ctx)
    evidence_refs = _evidence_refs(ctx)
    household = ctx.get("household")
    if household is None or (isinstance(household, dict) and not household):
        return _blocked("NEED_HOUSEHOLD", "缺少家庭信息", evidence_refs)
    if not isinstance(household, (dict, HouseholdProfile)):
        return _blocked("NEED_HOUSEHOLD", "缺少家庭信息", evidence_refs)
    try:
        if isinstance(household, dict):
            # HouseholdProfile.from_dict requires user_id; this service never
            # sees (or needs) the real identity, so use a neutral placeholder.
            raw = dict(household)
            raw.setdefault("user_id", "household")
            profile = HouseholdProfile.from_dict(raw)
        else:
            profile = household
        estimate = estimation.household_electricity_scenario(profile)
        if not isinstance(estimate, dict):
            return _blocked("NEED_HOUSEHOLD", "缺少可估算的家庭电费或城市信息", evidence_refs)
        return {
            "status": "ok",
            "summary": "家庭用电情景估算完成",
            "evidence_refs": evidence_refs,
            "data": {"estimate": estimate},
        }
    except Exception:
        return _blocked("ESTIMATE_ERROR", "估算不可用", evidence_refs)


def _presentation_summary(plan: Any) -> Optional[dict]:
    if plan is None or isinstance(plan, dict):
        return None
    if not callable(getattr(plan, "to_dict", None)):
        return None
    if not isinstance(getattr(plan, "actions", None), list):
        return None
    profile = getattr(plan, "profile_snapshot", None)
    if profile is None or not hasattr(profile, "priority") or not hasattr(profile, "family_size"):
        return None
    try:
        presented = presentation.energy_presentation(plan, profile)
    except Exception:
        return None
    energy = presented.get("energy") if isinstance(presented, dict) else None
    if not isinstance(energy, dict):
        return None
    variants = energy.get("variants")
    return {
        "title": energy.get("title"),
        "plan_stage": energy.get("plan_stage"),
        "plan_status": energy.get("plan_status"),
        "variant_ids": list(variants.keys()) if isinstance(variants, dict) else [],
    }


def presenter_service(ctx: dict) -> dict:
    """Pass plan/alternatives/sources through; never fabricate response or artifact."""
    ctx = _ctx(ctx)
    evidence_refs = _evidence_refs(ctx)
    plan = ctx.get("plan")
    data = {
        "plan": plan,
        "alternatives": ctx.get("alternatives") or [],
        "sources": ctx.get("sources") or [],
    }
    try:
        summary = _presentation_summary(plan)
        if summary is not None:
            data["presentation"] = summary
    except Exception:
        pass
    return {
        "status": "ok",
        "summary": _PRESENTER_SUMMARY,
        "evidence_refs": evidence_refs,
        "data": data,
    }


def build_services(overrides: Optional[Mapping[str, Callable[[dict], dict]]] = None) -> dict[str, Callable[[dict], Any]]:
    """Return wired energy role services merged with optional overrides (new dict).

    Only reviewer / estimate / presenter are wired; intake / candidates / weekly
    need the full domain stack and are intentionally left unregistered rather
    than faked.
    """
    services: dict[str, Callable[[dict], Any]] = {
        "reviewer": reviewer_service,
        "estimate": estimate_service,
        "presenter": presenter_service,
    }
    if overrides:
        services.update(dict(overrides))
    return services
