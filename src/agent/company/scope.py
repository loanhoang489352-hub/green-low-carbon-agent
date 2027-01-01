"""Role-scoped context slicing with token budget."""
from __future__ import annotations

import json
from typing import Any, Iterable

from agent.context_compactor import estimate_tokens

ROLE_WHITELIST: dict[tuple[str, str], tuple[str, ...]] = {
    ("travel", "intake"): ("message", "slots", "user_location", "location_consent"),
    ("travel", "verify_places"): ("places", "location", "slots"),
    ("travel", "routes"): ("origin", "destination", "depart_at", "modes", "slots", "location"),
    ("travel", "carbon_cost"): ("routes", "factors_ref", "slots"),
    ("travel", "reviewer"): ("candidates", "constraints", "evidence_refs", "slots"),
    ("travel", "presenter"): ("options", "recommendation", "artifacts", "confirmed", "slots"),
    ("energy", "intake"): ("message", "household", "period", "constraints", "delegation_level", "slots"),
    ("energy", "estimate"): ("household", "usage", "factors_ref", "delegation_level"),
    ("energy", "candidates"): ("estimate", "constraints", "delegation_level", "evidence_refs"),
    ("energy", "reviewer"): ("candidates", "constraints", "evidence_refs", "delegation_level"),
    ("energy", "weekly"): ("plan", "today", "tracker"),
    ("energy", "presenter"): ("plan", "alternatives", "sources", "evidence_refs"),
}

_STRING_TRUNCATION_STEPS = (400, 200, 120)


def _serialize(result: dict) -> str:
    return json.dumps(result, ensure_ascii=False, separators=(",", ":"), default=str)


def _tokens(result: dict) -> int:
    return estimate_tokens(_serialize(result))


def _truncate_strings(value: Any, limit: int) -> Any:
    if isinstance(value, str):
        return value[:limit]
    if isinstance(value, dict):
        return {k: _truncate_strings(v, limit) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_truncate_strings(v, limit) for v in value]
    return value


def scoped_context(
    role: str,
    inputs: dict,
    *,
    evidence_refs: Iterable = (),
    max_tokens: int = 800,
    department: str = "travel",
) -> dict:
    inputs = inputs or {}
    whitelist = ROLE_WHITELIST.get((department, role))
    if whitelist is None:
        keys = [k for k in inputs.keys() if k not in ("role", "evidence_refs")]
    else:
        keys = [k for k in whitelist if k in inputs and k not in ("role", "evidence_refs")]

    result: dict[str, Any] = {"role": role, "evidence_refs": list(evidence_refs or ())}
    for key in keys:
        result[key] = inputs[key]

    if _tokens(result) <= max_tokens:
        return result

    for limit in _STRING_TRUNCATION_STEPS:
        for key in keys:
            result[key] = _truncate_strings(result[key], limit)
        if _tokens(result) <= max_tokens:
            return result

    for key in reversed(keys):
        result.pop(key, None)
        if _tokens(result) <= max_tokens:
            return result

    refs = result["evidence_refs"]
    while refs and _tokens(result) > max_tokens:
        refs.pop()
    return result
