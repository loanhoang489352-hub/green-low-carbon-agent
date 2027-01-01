"""Approval policy, per-role token caps, budget guard, single-writer check."""
from __future__ import annotations

from typing import Optional

TRAVEL_APPROVALS = frozenset({"use_location", "navigate_map", "write_preference"})
ENERGY_APPROVALS = frozenset({"write_profile", "apply_delegation_level", "start_tracking"})

ROLE_TOKEN_CAPS = {
    "travel": {
        "intake": 900,
        "verify_places": 600,
        "routes": 800,
        "carbon_cost": 600,
        "reviewer": 1200,
        "presenter": 1200,
    },
    "energy": {
        "intake": 900,
        "estimate": 800,
        "candidates": 800,
        "reviewer": 1200,
        "weekly": 800,
        "presenter": 1200,
    },
}


def needs_approval(department: str, action: str) -> bool:
    if department == "travel":
        return action in TRAVEL_APPROVALS
    if department == "energy":
        return action in ENERGY_APPROVALS
    return False


def budget_guard(injected_tokens: int, budget_tokens: int) -> dict:
    return {
        "over": injected_tokens > budget_tokens,
        "remaining": max(0, budget_tokens - injected_tokens),
    }


def single_writer_ok(existing_owner: Optional[str], new_owner: Optional[str]) -> bool:
    return existing_owner is None or existing_owner == new_owner
