"""Travel department service wiring (deterministic guards only; no LLM/network/DB).

Wired roles: ``reviewer`` (plan_check parity), ``carbon_cost`` (comparable_carbon
same-basis choice) and ``presenter`` (pass-through of existing artifacts).
``intake`` / ``verify_places`` / ``routes`` require the full domain stack
(LLM / provider), so they are intentionally not wired in this slice -- no
fallback here pretends to be a real service.

All outputs are plain dicts carrying ``status`` / ``summary`` / ``evidence_refs``.
Internal exception text never leaks into ``summary`` or ``data``.
"""
from __future__ import annotations

import re
from typing import Any, Callable, Optional

from agent.travel import comparable_carbon, plan_check

SUMMARY_MAX = 200
_REASON_BAD_CHARS = re.compile(r"[^A-Z0-9_:-]+")
_REASON_MAX_LEN = 64


def _as_dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _as_refs(value: Any) -> list:
    if isinstance(value, (list, tuple)):
        return list(value)
    return []


def _as_list(value: Any) -> list:
    if isinstance(value, (list, tuple)):
        return list(value)
    return []


def _short(text: str) -> str:
    return str(text)[:SUMMARY_MAX]


def _reason_code(value: Any, default: str = "BLOCKED") -> str:
    """Normalize a status/problem token into ``[A-Z0-9_:-]{1,64}``."""
    raw = str(value or "").strip().upper()
    cleaned = _REASON_BAD_CHARS.sub("_", raw).strip("_:-")
    cleaned = cleaned[:_REASON_MAX_LEN].strip("_:-")
    return cleaned or default


def _plan_check_payload(result: Any) -> dict:
    return {
        "status": str(result.status),
        "problems": [str(p) for p in (result.problems or ())],
        "recommended_index": result.recommended_index,
        "eligible_indexes": [int(i) for i in (result.eligible_indexes or ())],
    }


def reviewer_service(ctx: dict) -> dict:
    """Review candidates against the deterministic plan_check contract."""
    ctx = _as_dict(ctx)
    refs = _as_refs(ctx.get("evidence_refs"))
    slots = _as_dict(ctx.get("slots"))
    data = {
        "routes": _as_list(ctx.get("candidates")),
        "recommended": slots.get("recommended") or slots.get("recommendation"),
        "weather": slots.get("weather") or {},
    }
    try:
        result = plan_check.check_plan(data)
        payload = _plan_check_payload(result)
    except Exception:
        return {
            "status": "blocked",
            "reason_code": "PLAN_CHECK_ERROR",
            "summary": "方案校验不可用",
            "evidence_refs": refs,
            "data": {"plan_check": None},
        }

    passed = payload["status"] == "complete" and not payload["problems"]
    if passed:
        idx = payload["recommended_index"]
        summary = (
            f"方案校验通过：推荐第{idx + 1}条路线"
            if isinstance(idx, int)
            else "方案校验通过"
        )
        return {
            "status": "ok",
            "summary": _short(summary),
            "evidence_refs": refs,
            "data": {"plan_check": payload},
        }

    problems = payload["problems"]
    if problems:
        code = _reason_code(problems[0], default="PLAN_CHECK_FAILED")
        summary = "方案校验未通过：" + "、".join(problems)
    else:
        code = _reason_code(payload["status"], default="PLAN_CHECK_FAILED")
        summary = f"方案校验未通过：{payload['status'] or 'partial'}"
    return {
        "status": "blocked",
        "reason_code": code,
        "summary": _short(summary),
        "evidence_refs": refs,
        "data": {"plan_check": payload},
    }


def carbon_service(ctx: dict) -> dict:
    """Pick the lower-emission option only among same-basis peers."""
    ctx = _as_dict(ctx)
    refs = _as_refs(ctx.get("evidence_refs"))
    routes = ctx.get("routes")
    if not isinstance(routes, list) or not routes:
        return {
            "status": "blocked",
            "reason_code": "MISSING_ROUTES",
            "summary": "缺少可比较的路线",
            "evidence_refs": refs,
            "data": {},
        }
    try:
        winner = comparable_carbon.choose_carbon(routes)
        label = comparable_carbon.route_label(winner) if isinstance(winner, dict) else None
        if isinstance(winner, dict) and not label:
            winner = None
    except Exception:
        return {
            "status": "blocked",
            "reason_code": "CARBON_COMPARE_ERROR",
            "summary": "碳排比较不可用",
            "evidence_refs": refs,
            "data": {},
        }

    options = list(routes)
    if isinstance(winner, dict):
        return {
            "status": "ok",
            "summary": _short(f"共{len(options)}条路线，同口径更低排放：{label}"),
            "evidence_refs": refs,
            "data": {
                "options": options,
                "recommendation": winner,
                "carbon_choice": label,
            },
        }
    return {
        "status": "ok",
        "summary": _short(f"共{len(options)}条路线，同口径候选不足，保留分段值"),
        "evidence_refs": refs,
        "data": {
            "options": options,
            "recommendation": None,
            "carbon_choice": None,
        },
    }


def presenter_service(ctx: dict) -> dict:
    """Pass through existing options and ref-backed artifacts; never fabricate."""
    ctx = _as_dict(ctx)
    refs = _as_refs(ctx.get("evidence_refs"))
    options = _as_list(ctx.get("options"))
    artifacts = ctx.get("artifacts")
    safe_artifacts = []
    if isinstance(artifacts, (list, tuple)):
        for item in artifacts:
            if not isinstance(item, dict):
                continue
            ref = item.get("ref")
            if not ref or (isinstance(ref, str) and not ref.strip()):
                continue
            safe_artifacts.append(item)
    return {
        "status": "ok",
        "summary": _short(f"已整理 {len(options)} 个候选方案"),
        "evidence_refs": refs,
        "data": {
            "options": options,
            "recommendation": ctx.get("recommendation"),
            "confirmed": bool(ctx.get("confirmed")),
            "artifacts": safe_artifacts,
        },
    }


_BASE_SERVICES: dict[str, Callable[[dict], dict]] = {
    "reviewer": reviewer_service,
    "carbon_cost": carbon_service,
    "presenter": presenter_service,
}


def build_services(overrides: Optional[dict] = None) -> dict[str, Callable[[dict], dict]]:
    """Return a fresh service table; non-empty dict overrides replace same keys."""
    services = dict(_BASE_SERVICES)
    if isinstance(overrides, dict) and overrides:
        services.update(overrides)
    return services
