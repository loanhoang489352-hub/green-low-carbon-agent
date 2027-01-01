"""Deterministic recall ordering: relevance × source trust × freshness.

Tier0 summary stays pinned first. Historical questions keep at least one
archive hit right after it so ranking never pushes the requested evidence out
of the result window. Missing timestamps use a neutral freshness rather than
penalising old data without evidence.
"""
from __future__ import annotations

from datetime import datetime, timezone

HALF_LIFE_DAYS = 180.0
DEFAULT_FRESHNESS = 0.8
MIN_FRESHNESS = 0.4

_TRUST = {
    "tier0_summary": 1.0,
    "explicit": 0.95,
    "semantic": 0.9,
    "procedural": 0.85,
    "episodic": 0.75,
    "archived_user_statement": 0.6,
}


def _parse_time(value):
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def freshness(updated_at, now=None):
    parsed = _parse_time(updated_at)
    if parsed is None:
        return DEFAULT_FRESHNESS
    now = now or datetime.now(timezone.utc)
    age_days = max(0.0, (now - parsed).total_seconds() / 86400.0)
    return max(MIN_FRESHNESS, 0.5 ** (age_days / HALF_LIFE_DAYS))


def trust(item):
    value = _TRUST.get(item.get("type"), 0.7)
    ref = str(item.get("source_ref", "") or "")
    if ref.startswith(("codex:", "conversation:", "profile:")):
        value = max(value, 0.9)
    return value


def score(item, now=None):
    try:
        relevance = float(item.get("_rank_relevance", item.get("importance", 0.7)))
    except (TypeError, ValueError):
        relevance = 0.7
    relevance = max(0.0, min(1.0, relevance))
    return relevance * trust(item) * freshness(item.get("updated_at"), now)


def rank_recalled(items, *, history_query=False, now=None):
    """Return a new ordering; never mutates the input list."""
    pinned = [it for it in items if it.get("type") == "tier0_summary"]
    rest = [it for it in items if it.get("type") != "tier0_summary"]
    ranked = sorted(rest, key=lambda it: (-score(it, now), str(it.get("source_ref", ""))))
    if history_query:
        archive = next((it for it in ranked if it.get("type") == "archived_user_statement"), None)
        if archive is not None:
            ranked.remove(archive)
            ranked.insert(0, archive)
    return pinned + ranked


def strip_rank_fields(items):
    for item in items:
        if isinstance(item, dict):
            item.pop("_rank_relevance", None)
    return items
