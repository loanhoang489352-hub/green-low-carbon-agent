"""Unified cross-domain skill orchestrator with progressive disclosure and bounded autonomous replanning.

Shared across travel, energy, and general QA entry points:
  1. Skill selection & 3-tier progressive disclosure (via ProgressiveSkillRouter)
  2. Multi-skill active switching without re-authorizing already-granted permissions
  3. Unified context projection & final-request token budget guard
  4. Bounded autonomous replanning (max_replans <= 2, anti-loop guard, zero privilege escalation,
     degraded fallback preserving last usable plan with explicit manual_retry / switch_skill exits)
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field, asdict
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from agent.context_budget import ContextBudgetPlan, guard_model_request
from agent.routing.task_context import minimal_task_projection
from agent.skill_router import ProgressiveSkillRouter, SkillRouteResult


MAX_ALLOWED_REPLANS = 2
MAX_REPLAN_STEPS = 2
MAX_SKILL_HANDOFFS = 2


@dataclass
class OrchestrationAttempt:
    attempt: int
    action: str
    status: str  # "ok" | "zero_candidates" | "tool_error" | "unauthorized"
    rewrite_key: str = ""
    reason: str = ""


@dataclass
class ReplanOutcome:
    status: str  # "ok" | "degraded_clarify" | "aborted_unauthorized"
    result: Any = None
    preserved_plan: Any = None
    attempts: List[OrchestrationAttempt] = field(default_factory=list)
    replans_used: int = 0
    failure_reason: str = ""
    recovery_actions: List[str] = field(default_factory=list)
    silent_skill_switch: bool = False
    profile_written: bool = False
    auto_sent: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "has_preserved_plan": self.preserved_plan is not None,
            "attempts": [asdict(a) for a in self.attempts],
            "replans_used": self.replans_used,
            "failure_reason": self.failure_reason,
            "recovery_actions": list(self.recovery_actions),
            "silent_skill_switch": self.silent_skill_switch,
            "profile_written": self.profile_written,
            "auto_sent": self.auto_sent,
        }


class UnifiedSkillOrchestrator:
    """Cross-domain orchestrator unifying skill routing, context guarding, and bounded replanning."""

    def __init__(
        self,
        router: Optional[ProgressiveSkillRouter] = None,
        *,
        granted_permissions: Optional[Dict[str, Set[str]]] = None,
    ) -> None:
        self.router = router or ProgressiveSkillRouter()
        self._granted_permissions: Dict[str, Set[str]] = {
            k: set(v) for k, v in (granted_permissions or {}).items()
        }
        self._active_skill: Optional[Dict[str, Any]] = None
        self._active_allowed_tools: Optional[Set[str]] = None
        self._plan_epoch: int = 1
        self._active_leases: Set[str] = set()
        self._handoff_count: int = 0
        self._state_fingerprints: Set[str] = set()

    @property
    def active_skill(self) -> Optional[Dict[str, Any]]:
        return deepcopy(self._active_skill) if self._active_skill else None

    @property
    def active_allowed_tools(self) -> Optional[List[str]]:
        return sorted(self._active_allowed_tools) if self._active_allowed_tools is not None else None

    @property
    def plan_epoch(self) -> int:
        return self._plan_epoch

    def issue_step_lease(self, step_id: str) -> Dict[str, Any]:
        """CE-5.3: Issue a lease bound to the current plan_epoch for parallel branch writes."""
        lease = f"ep{self._plan_epoch}:{step_id}"
        self._active_leases.add(lease)
        return {"plan_epoch": self._plan_epoch, "step_lease": lease}

    def advance_plan_epoch(self) -> int:
        """Advance plan_epoch and invalidate all prior branch leases."""
        self._plan_epoch += 1
        self._active_leases.clear()
        return self._plan_epoch

    def validate_branch_write(self, plan_epoch: int, step_lease: str) -> bool:
        """CE-5.3: Reject stale parallel branch writes whose plan_epoch or lease expired."""
        return (
            type(plan_epoch) is int
            and plan_epoch == self._plan_epoch
            and isinstance(step_lease, str)
            and step_lease in self._active_leases
        )

    def can_call_tool(self, tool_name: str) -> bool:
        """CE-5.1: Enforce current active skill's recomputed tool intersection (no union inflation)."""
        if self._active_allowed_tools is None:
            return True
        return tool_name in self._active_allowed_tools

    def select_and_disclose(
        self,
        message: str,
        *,
        available_tools: Optional[Iterable[str]] = None,
        domain_hint: Optional[str] = None,
        include_discover_meta: bool = False,
        explicit_skills: Optional[Iterable[str]] = None,
        reviewed_hashes: Optional[Dict[str, str]] = None,
        injected_keys: Optional[Set[str]] = None,
        platform_tool_caps: Optional[Dict[str, Sequence[str]]] = None,
        allowed_tools: Optional[Iterable[str]] = None,
    ) -> SkillRouteResult:
        route = self.router.route(
            message,
            available_tools=available_tools,
            domain_hint=domain_hint,
            include_discover_meta=include_discover_meta,
            explicit_skills=explicit_skills,
            reviewed_hashes=reviewed_hashes,
            injected_keys=injected_keys,
            platform_tool_caps=platform_tool_caps,
            allowed_tools=allowed_tools,
        )
        if route.allowed_tools_enforced is not None:
            # A01-2 / CE-8.1: Enforce strict allowlist (including explicit empty [])
            # even when matched_skills is empty.
            self._active_allowed_tools = set(route.allowed_tools_enforced)
        if route.matched_skills:
            primary = route.matched_skills[0]
            self._active_skill = {
                "name": primary,
                "source": "verified_local" if primary in route.skill_checksums else "builtin",
                "version": "verified" if primary in route.skill_checksums else "2.0.0",
                "candidates": list(route.matched_skills),
                "multi_skill_hit": len(route.matched_skills) > 1,
            }
            if route.allowed_tools_enforced is None:
                spec = next((s for s in self.router.specs if s.name == primary), None)
                if spec and spec.allowed_tools is not None:
                    new_allowed = set(spec.allowed_tools)
                    if available_tools is not None:
                        new_allowed &= set(available_tools)
                    self._active_allowed_tools = new_allowed
        return route

    def switch_active_skill(
        self,
        target_name: str,
        *,
        source: str = "builtin",
        version: str = "2.0.0",
        required_permissions: Sequence[str] = (),
        target_allowed_tools: Optional[Sequence[str]] = None,
        available_tools: Optional[Iterable[str]] = None,
        implicit: bool = False,
    ) -> Dict[str, Any]:
        """Switch active skill, recomputing tool intersection strictly (CE-5.1) and blocking implicit restricted skills (CE-5.3)."""
        spec = next((s for s in self.router.specs if s.name == target_name), None)
        if implicit and spec is not None and not spec.allow_implicit_invocation:
            raise PermissionError(f"skill '{target_name}' forbids implicit invocation")
        self.advance_plan_epoch()
        key = f"{target_name}@{source}:{version}"
        already_granted = self._granted_permissions.get(key, set())
        missing = [p for p in required_permissions if p not in already_granted]
        needs_auth = bool(missing)
        # CE-5.1: Recompute active tool allowlist strictly from the NEW active skill (never union with prior!)
        if target_allowed_tools is not None:
            new_tools = set(target_allowed_tools)
        elif spec is not None and spec.allowed_tools is not None:
            new_tools = set(spec.allowed_tools)
        elif spec is not None:
            new_tools = set(spec.tool_names)
        else:
            new_tools = set()
        if available_tools is not None:
            new_tools &= set(available_tools)
        self._active_allowed_tools = new_tools
        self._active_skill = {
            "name": target_name,
            "source": source,
            "version": version,
            "source_label": f"{'内置' if source == 'builtin' else '扩展'} v{version}",
            "needs_reauthorization": needs_auth,
            "missing_permissions": missing,
            "allowed_tools": sorted(new_tools),
            "plan_epoch": self._plan_epoch,
        }
        return deepcopy(self._active_skill)

    def handoff_skill(
        self,
        target_name: str,
        *,
        state_fingerprint: str,
        implicit: bool = True,
    ) -> Dict[str, Any]:
        """CE-5.2/CE-5.3: Bounded skill handoff with cycle breaker (A->B->A) and implicit-invocation gate."""
        fp_key = f"{target_name}:{state_fingerprint}"
        if fp_key in self._state_fingerprints:
            return {"allowed": False, "reason": "cycle_detected", "handoffs_used": self._handoff_count}
        if self._handoff_count >= MAX_SKILL_HANDOFFS:
            return {"allowed": False, "reason": "max_skill_handoffs_exceeded", "handoffs_used": self._handoff_count}
        spec = next((s for s in self.router.specs if s.name == target_name), None)
        if implicit and spec is not None and not spec.allow_implicit_invocation:
            return {"allowed": False, "reason": "implicit_invocation_forbidden", "handoffs_used": self._handoff_count}
        self._state_fingerprints.add(fp_key)
        self._handoff_count += 1
        switched = self.switch_active_skill(target_name, implicit=implicit)
        return {"allowed": True, "active_skill": switched, "handoffs_used": self._handoff_count}

    def grant_permissions(self, skill_name: str, permissions: Iterable[str], *, source: str = "installed", version: str = "1.5.2") -> None:
        key = f"{skill_name}@{source}:{version}"
        self._granted_permissions.setdefault(key, set()).update(str(p) for p in permissions)

    def build_guarded_request(
        self,
        messages: List[Dict[str, Any]],
        *,
        tools: Optional[List[Dict[str, Any]]] = None,
        dialogue_state: Optional[Dict[str, Any]] = None,
        domain: Optional[str] = None,
        user_id: Optional[str] = None,
        conversation_id: Optional[str] = None,
        budget_plan: Optional[ContextBudgetPlan] = None,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any], Optional[Dict[str, Any]]]:
        """Share minimal task projection + final-request token budget guard across all entry points."""
        projection = None
        if dialogue_state is not None:
            projection = minimal_task_projection(
                dialogue_state, domain, user_id=user_id, conversation_id=conversation_id
            )
        guarded, report = guard_model_request(messages, tools=tools, budget_plan=budget_plan)
        return guarded, report, projection

    def execute_with_bounded_replan(
        self,
        step_fn: Callable[[int, str], Dict[str, Any]],
        *,
        initial_query: str,
        rewrite_fn: Optional[Callable[[str, str, int], Optional[str]]] = None,
        max_replans: int = MAX_ALLOWED_REPLANS,
        allowed_tools: Optional[Iterable[str]] = None,
        last_usable_plan: Any = None,
    ) -> ReplanOutcome:
        """Execute a skill/tool step with bounded autonomous replanning.

        - Enforces max_replans <= MAX_ALLOWED_REPLANS (2).
        - Detects and stops duplicate rewrite loops.
        - Immediately aborts on unauthorized tool/script attempts without retry or privilege escalation.
        - On exhausted replans, preserves last_usable_plan and returns explicit manual_retry / switch_skill
          exits; never silently switches skills, writes profile, or auto-sends user messages.
        """
        cap = max(0, min(int(max_replans), MAX_ALLOWED_REPLANS))
        allowed_set: Optional[Set[str]] = set(allowed_tools) if allowed_tools is not None else None
        if self._active_allowed_tools is not None:
            active_set = set(self._active_allowed_tools)
            allowed_set = active_set if allowed_set is None else (allowed_set & active_set)
        attempts: List[OrchestrationAttempt] = []
        seen_queries: Set[str] = set()
        current_query = str(initial_query or "").strip()
        replans_used = 0
        last_reason = ""

        # A01-2 / CE-8.1: Explicit empty permission intersection FAILS CLOSED before invoking step_fn (handler_calls == 0).
        if allowed_set is not None and len(allowed_set) == 0:
            attempts.append(OrchestrationAttempt(
                attempt=0,
                action="precheck",
                status="unauthorized",
                rewrite_key=current_query,
                reason="empty_allowed_tools_fail_closed",
            ))
            return ReplanOutcome(
                status="aborted_unauthorized",
                preserved_plan=deepcopy(last_usable_plan),
                attempts=attempts,
                replans_used=0,
                failure_reason="当前权限交集为空，已严格拒绝执行任何工具。",
                recovery_actions=["manual_retry", "switch_skill"],
                silent_skill_switch=False,
                profile_written=False,
                auto_sent=False,
            )

        for idx in range(cap + 1):
            seen_queries.add(current_query)
            outcome = step_fn(idx, current_query) or {}
            tool_used = outcome.get("tool_name")
            if allowed_set is not None and tool_used and tool_used not in allowed_set:
                attempts.append(OrchestrationAttempt(
                    attempt=idx + 1, action="execute", status="unauthorized",
                    rewrite_key=current_query, reason=f"tool_outside_allowed:{tool_used}",
                ))
                return ReplanOutcome(
                    status="aborted_unauthorized",
                    preserved_plan=deepcopy(last_usable_plan),
                    attempts=attempts,
                    replans_used=replans_used,
                    failure_reason=f"工具 '{tool_used}' 超出已激活技能的 allowed-tools 权限范围，已中止执行。",
                    recovery_actions=["manual_retry", "switch_skill"],
                    silent_skill_switch=False,
                    profile_written=False,
                    auto_sent=False,
                )

            status = str(outcome.get("status") or ("ok" if outcome.get("success") else "tool_error"))
            reason = str(outcome.get("reason") or outcome.get("error") or "")
            attempts.append(OrchestrationAttempt(
                attempt=idx + 1,
                action="execute" if idx == 0 else "replan_retry",
                status=status,
                rewrite_key=current_query,
                reason=reason,
            ))

            if status == "ok":
                return ReplanOutcome(
                    status="ok",
                    result=outcome.get("result", outcome),
                    preserved_plan=deepcopy(last_usable_plan),
                    attempts=attempts,
                    replans_used=replans_used,
                )

            if status == "unauthorized":
                return ReplanOutcome(
                    status="aborted_unauthorized",
                    preserved_plan=deepcopy(last_usable_plan),
                    attempts=attempts,
                    replans_used=replans_used,
                    failure_reason=reason or "越权调用已被拦截。",
                    recovery_actions=["manual_retry", "switch_skill"],
                    silent_skill_switch=False,
                    profile_written=False,
                    auto_sent=False,
                )

            last_reason = reason or ("未检索到可用候选" if status == "zero_candidates" else "工具执行异常")
            if idx >= cap:
                break

            next_query = rewrite_fn(current_query, status, idx + 1) if callable(rewrite_fn) else None
            next_query = str(next_query or "").strip()
            if not next_query or next_query in seen_queries:
                last_reason = last_reason + "（受控改写未产生新候选，已停止重试防止死循环）"
                break
            current_query = next_query
            replans_used += 1

        return ReplanOutcome(
            status="degraded_clarify",
            result=None,
            preserved_plan=deepcopy(last_usable_plan),
            attempts=attempts,
            replans_used=replans_used,
            failure_reason=last_reason or "有界重规划后仍未取得可用结果，已保留上一可用方案。",
            recovery_actions=["manual_retry", "switch_skill"],
            silent_skill_switch=False,
            profile_written=False,
            auto_sent=False,
        )


__all__ = [
    "MAX_ALLOWED_REPLANS",
    "OrchestrationAttempt",
    "ReplanOutcome",
    "UnifiedSkillOrchestrator",
]
