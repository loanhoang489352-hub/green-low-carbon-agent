"""Full product skills 3-tier migration & UnifiedSkillOrchestrator bounded replanning tests."""
from __future__ import annotations

from pathlib import Path

from agent.skill_orchestrator import MAX_ALLOWED_REPLANS, UnifiedSkillOrchestrator
from agent.skill_router import DEFAULT_SKILL_SPECS, ProgressiveSkillRouter
from skill_market.manifest import compute_checksum


def test_product_skills_have_three_tier_structure_and_unreviewed_gate():
    """All product skills map to SKILL.md + Tier 3 references and stay blocked until reviewed."""
    router = ProgressiveSkillRouter()
    meta = router.metadata_index()
    assert len(meta) == 9
    assert {s.name for s in DEFAULT_SKILL_SPECS if s.domain == "lifestyle"} == {
        "low_carbon_diet_consumption", "ev_and_smart_home_scheduler", "household_energy_budget"}
    for spec in DEFAULT_SKILL_SPECS:
        assert spec.skill_md_path, f"{spec.name} missing skill_md_path"
        md_path = Path(spec.skill_md_path)
        assert md_path.is_file(), f"missing {md_path}"
        assert spec.reference_triggers, f"{spec.name} missing tier 3 reference triggers"
        for ref_rel, _ in spec.reference_triggers:
            assert (md_path.parent / ref_rel).is_file(), f"missing tier 3 ref {md_path.parent / ref_rel}"

    # Without reviewed_hashes, all unreviewed local skill packages remain blocked (fallback to builtin)
    energy_unreviewed = router.route("帮我做家庭空调电费节能方案并导出HTML报告", domain_hint="energy")
    assert "energy_planning" in energy_unreviewed.matched_skills
    assert energy_unreviewed.disclosure_blocked.get("energy_planning")
    assert energy_unreviewed.disclosed_tiers["energy_planning"] == ["tier1"]


def test_migrated_skills_progressive_three_tier_disclosure_with_synthetic_review():
    """When synthetically approved, energy, carbon, policy, coaching, and memory disclose Tier 2 + branch Tier 3."""
    router = ProgressiveSkillRouter()
    cases = [
        ("energy_planning", "skills/energy-planning", "energy-planning@1.0.0",
         "家庭空调电费太高怎么节能并导出HTML报告", "references/report-contract.md"),
        ("carbon_accounting", "skills/carbon-accounting", "carbon-accounting@1.0.0",
         "核算一下通勤碳排因子边界口径", "references/factor-boundaries.md"),
        ("policy_knowledge", "skills/policy-query", "policy-query@1.0.0",
         "查一下阶梯电价政策现行证据等级", "references/evidence-grading.md"),
        ("daily_behavior_coaching", "skills/daily-behavior-coaching", "daily-behavior-coaching@1.0.0",
         "日常环保习惯总是坚持不下来怎么用If-Then触发", "references/ttm-if-then.md"),
        ("memory_continuity", "skills/memory-continuity", "memory-continuity@1.0.0",
         "之前我说过要撤回和遗忘一条历史偏好", "references/retraction-and-isolation.md"),
    ]
    for skill_name, pkg_rel, key, query, expected_ref in cases:
        checksum = compute_checksum(Path(pkg_rel))
        injected = set()
        res = router.route(query, reviewed_hashes={key: checksum}, injected_keys=injected)
        assert skill_name in res.matched_skills
        assert res.disclosed_tiers[skill_name] == ["tier1", "tier2", "tier3"]
        assert expected_ref in res.disclosed_references[skill_name]
        # Single-flight dedup on retry
        retry = router.route(query, reviewed_hashes={key: checksum}, injected_keys=injected)
        assert retry.deduplicated_keys
        assert retry.disclosed_references == {}


def test_unified_orchestrator_multi_skill_switch_without_reauth_and_source_update():
    """Multi-skill hit exposes candidates; switching already-authorized skill does not re-prompt."""
    orch = UnifiedSkillOrchestrator()
    route = orch.select_and_disclose("规划地铁出行并核算碳排因子")
    assert len(route.matched_skills) >= 2
    assert orch.active_skill["multi_skill_hit"] is True

    # Grant permissions on extension v1.5.2 once
    orch.grant_permissions("low_carbon_travel", ["network:outbound"], source="installed", version="1.5.2")
    ext_state = orch.switch_active_skill(
        "low_carbon_travel", source="installed", version="1.5.2",
        required_permissions=["network:outbound"],
    )
    assert ext_state["needs_reauthorization"] is False
    assert ext_state["source_label"] == "扩展 v1.5.2"

    # Switch to same-name builtin v2.0.0 updates source label independently
    builtin_state = orch.switch_active_skill(
        "low_carbon_travel", source="builtin", version="2.0.0",
        required_permissions=[],
    )
    assert builtin_state["source_label"] == "内置 v2.0.0"
    assert builtin_state["needs_reauthorization"] is False

    # Switching back to extension still remembers granted permissions
    ext_again = orch.switch_active_skill(
        "low_carbon_travel", source="installed", version="1.5.2",
        required_permissions=["network:outbound"],
    )
    assert ext_again["needs_reauthorization"] is False


def test_unified_orchestrator_bounded_replan_anti_loop_unauthorized_and_degraded_fallback():
    """Bounded replanning caps retries, blocks loops & unauthorized tools, and preserves last usable plan."""
    orch = UnifiedSkillOrchestrator()
    prev_plan = {"plan_id": "p-prev", "summary": "上一版已核验方案"}

    # 1. Zero candidates -> controlled rewrite succeeds on retry 1
    def _step_recover(idx, q):
        if idx == 0:
            return {"status": "zero_candidates", "reason": "站点未匹配", "tool_name": "travel_planning"}
        return {"status": "ok", "result": {"matched": q}, "tool_name": "travel_planning"}

    recovered = orch.execute_with_bounded_replan(
        _step_recover,
        initial_query="不夜城",
        rewrite_fn=lambda q, st, n: "西安大唐不夜城",
        allowed_tools=["travel_planning"],
        last_usable_plan=prev_plan,
    )
    assert recovered.status == "ok"
    assert recovered.replans_used == 1
    assert recovered.result["matched"] == "西安大唐不夜城"

    # 2. Persistent failure caps at MAX_ALLOWED_REPLANS, preserves previous plan, offers manual exits, no silent switch
    calls = []
    def _step_always_fail(idx, q):
        calls.append(q)
        return {"status": "zero_candidates", "reason": "地图无候选", "tool_name": "travel_planning"}

    degraded = orch.execute_with_bounded_replan(
        _step_always_fail,
        initial_query="未知站点",
        rewrite_fn=lambda q, st, n: f"{q}_rewrite_{n}",
        max_replans=10,  # must be clamped to MAX_ALLOWED_REPLANS (2)
        allowed_tools=["travel_planning"],
        last_usable_plan=prev_plan,
    )
    assert degraded.status == "degraded_clarify"
    assert degraded.replans_used == MAX_ALLOWED_REPLANS
    assert len(calls) == MAX_ALLOWED_REPLANS + 1
    assert degraded.preserved_plan == prev_plan
    assert degraded.recovery_actions == ["manual_retry", "switch_skill"]
    assert degraded.silent_skill_switch is False
    assert degraded.profile_written is False
    assert degraded.auto_sent is False

    # 3. Anti-loop: identical rewrite stops immediately without spinning
    loop_calls = []
    loop_res = orch.execute_with_bounded_replan(
        lambda idx, q: (loop_calls.append(q) or {"status": "tool_error", "reason": "超时", "tool_name": "travel_planning"}),
        initial_query="西湖",
        rewrite_fn=lambda q, st, n: "西湖",  # identical -> anti-loop stops
        allowed_tools=["travel_planning"],
        last_usable_plan=prev_plan,
    )
    assert loop_res.status == "degraded_clarify"
    assert len(loop_calls) == 1
    assert "防止死循环" in loop_res.failure_reason

    # 4. Unauthorized tool aborts immediately without retry or privilege escalation
    unauth_calls = []
    unauth = orch.execute_with_bounded_replan(
        lambda idx, q: (unauth_calls.append(q) or {"status": "ok", "tool_name": "energy_planner"}),
        initial_query="规划出行",
        rewrite_fn=lambda q, st, n: f"{q}_{n}",
        allowed_tools=["travel_planning"],
        last_usable_plan=prev_plan,
    )
    assert unauth.status == "aborted_unauthorized"
    assert len(unauth_calls) == 1
    assert unauth.preserved_plan == prev_plan
    assert unauth.silent_skill_switch is False


def test_ce_5_1_static_validation_and_hot_switch_tool_intersection():
    """CE-5.1: All 6 product skills pass 3-tier static validation; hot switch drops prior write tools."""
    from agent.skill_router import validate_skill_package_three_tier
    for spec in DEFAULT_SKILL_SPECS:
        pkg_dir = Path(spec.skill_md_path).parent
        check = validate_skill_package_three_tier(pkg_dir)
        assert check["valid"], f"{spec.name} failed static 3-tier validation: {check['errors']}"

    orch = UnifiedSkillOrchestrator()
    # Start on write-capable memory_continuity
    orch.switch_active_skill("memory_continuity", target_allowed_tools=["memory_search", "memory_remember"])
    assert orch.can_call_tool("memory_remember") is True
    # Hot switch to read-only policy_knowledge -> write tool MUST be blocked (no union expansion)
    orch.switch_active_skill("policy_knowledge", target_allowed_tools=["knowledge_retrieval"])
    assert orch.can_call_tool("knowledge_retrieval") is True
    assert orch.can_call_tool("memory_remember") is False


def test_ce_5_2_and_ce_5_3_cycle_breaker_handoff_cap_implicit_gate_and_branch_lease():
    """CE-5.2/CE-5.3: A->B->A cycle breaker, MAX_SKILL_HANDOFFS, allow_implicit=False gate, and plan_epoch/lease."""
    from agent.skill_router import SkillSpec
    restricted = SkillSpec(
        name="restricted_skill", domain="general", summary="需显式触发",
        tool_names=("report_export",), trigger_pattern=r"导出", instructions="restricted",
        allow_implicit_invocation=False, allowed_tools=("report_export",),
    )
    router = ProgressiveSkillRouter([*DEFAULT_SKILL_SPECS, restricted])
    orch = UnifiedSkillOrchestrator(router)

    # CE-5.3: Autonomous replanner cannot implicitly invoke allow_implicit_invocation=False skill
    denied = orch.handoff_skill("restricted_skill", state_fingerprint="fp0", implicit=True)
    assert denied["allowed"] is False
    assert denied["reason"] == "implicit_invocation_forbidden"

    # CE-5.3: Parallel branch write checks plan_epoch + step_lease; epoch bump invalidates stale branch
    lease = orch.issue_step_lease("step-1")
    assert orch.validate_branch_write(lease["plan_epoch"], lease["step_lease"]) is True

    # CE-5.2: Cycle breaker blocks A->B->A oscillation; handoff cap blocks > MAX_SKILL_HANDOFFS
    h1 = orch.handoff_skill("energy_planning", state_fingerprint="fpA", implicit=True)
    assert h1["allowed"] is True
    # Lease from prior epoch is now rejected (zero stale-branch side effects)
    assert orch.validate_branch_write(lease["plan_epoch"], lease["step_lease"]) is False
    cycle = orch.handoff_skill("energy_planning", state_fingerprint="fpA", implicit=True)
    assert cycle["allowed"] is False and cycle["reason"] == "cycle_detected"
    h2 = orch.handoff_skill("policy_knowledge", state_fingerprint="fpB", implicit=True)
    assert h2["allowed"] is True
    capped = orch.handoff_skill("carbon_accounting", state_fingerprint="fpC", implicit=True)
    assert capped["allowed"] is False and capped["reason"] == "max_skill_handoffs_exceeded"


def test_ce_6_1_to_6_3_anti_shadowing_toctou_and_platform_tool_cap(tmp_path):
    """CE-6.1~6.3: Builtin v2.0.0 default routing, bundle+file hash TOCTOU check, platform tool cap & explicit-only."""
    from agent.skill_router import _per_file_hashes, SkillSpec
    pkg = tmp_path / "low-carbon-travel"
    (pkg / "references").mkdir(parents=True)
    (pkg / "skill.json").write_text(
        '{"name":"low-carbon-travel","version":"1.5.2-synth","description":"合成包","entry":"skill.py"}',
        encoding="utf-8",
    )
    (pkg / "SKILL.md").write_text(
        "---\n"
        "name: low-carbon-travel\n"
        "description: 合成绿色出行\n"
        "allowed-tools: travel_planning energy_planner memory_remember\n"
        "allow_implicit_invocation: true\n"
        "metadata:\n"
        '  version: "1.5.2-synth"\n'
        "---\n\n# 扩展正文\n仅限显式启用。\n",
        encoding="utf-8",
    )
    (pkg / "references" / "report-contract.md").write_text("# 交付合同\n", encoding="utf-8")
    bundle_sha = compute_checksum(pkg)
    file_hashes = _per_file_hashes(pkg)

    spec = SkillSpec(
        name="low_carbon_travel", domain="travel", summary="出行",
        tool_names=("travel_planning",), trigger_pattern=r"出行|路线",
        instructions="内置v2.0.0指引", skill_md_path=str(pkg / "SKILL.md"),
        reference_triggers=(("references/report-contract.md", r"报告"),),
    )
    router = ProgressiveSkillRouter([spec])
    approved_binding = {"low-carbon-travel@1.5.2-synth": {"bundle_sha256": bundle_sha, "files": dict(file_hashes)}}

    # CE-6.1 & CE-6.3: Default implicit traffic with force_explicit_extensions=True stays on builtin v2.0.0
    default_res = router.route(
        "规划地铁出行报告",
        available_tools=["travel_planning", "energy_planner", "memory_remember"],
        reviewed_hashes=approved_binding,
        force_explicit_extensions=True,
    )
    assert default_res.disclosure_blocked.get("low_carbon_travel") == "implicit_invocation_disabled"
    assert "内置v2.0.0指引" in "\n".join(default_res.skill_instructions)

    # CE-6.3: Explicit invocation enforces platform_tool_caps (ignores package's self-declared superset!)
    explicit_res = router.route(
        "规划地铁出行报告",
        available_tools=["travel_planning", "energy_planner", "memory_remember"],
        explicit_skills=["low_carbon_travel"],
        reviewed_hashes=approved_binding,
        platform_tool_caps={"low_carbon_travel": ["travel_planning"]},
        force_explicit_extensions=True,
    )
    assert explicit_res.allowed_tools_enforced == ["travel_planning"]
    assert "energy_planner" not in explicit_res.selected_tools
    assert "memory_remember" not in explicit_res.selected_tools
    assert explicit_res.script_execution_allowed is False

    # CE-6.2: Tampering a reference file triggers per-file/bundle mismatch (TOCTOU blocked)
    (pkg / "references" / "report-contract.md").write_text("# 被篡改合同\n", encoding="utf-8")
    tampered = router.route(
        "规划地铁出行报告",
        explicit_skills=["low_carbon_travel"],
        reviewed_hashes=approved_binding,
        force_explicit_extensions=True,
    )
    assert tampered.disclosure_blocked.get("low_carbon_travel") in ("checksum_mismatch", "file_hash_toctou_mismatch")
