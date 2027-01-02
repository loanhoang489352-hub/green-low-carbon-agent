"""M0 A01 + A04 + CE-8.1: Permission contracts, fail-closed empty sets, unified delegation & content-bound confirmation."""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest

from agent.confirmation import (
    ActionRisk,
    ConfirmationContract,
    ConfirmationStore,
    PermissionMode,
    compute_payload_digest,
    create_confirmation_contract,
    evaluate_write_authorization,
    intersect_permission_modes,
    requires_confirmation,
    verify_confirmation,
)
from agent.energy.delegation import (
    DelegationLevel,
    DelegationReadError,
    authorize_household_write,
    decide_for_write,
    get_permission_mode_for_user,
    is_echo_only_delegation,
    permission_mode_from_delegation,
)
from agent.skill_orchestrator import UnifiedSkillOrchestrator
from agent.skill_router import (
    CANONICAL_TOOL_ALIASES,
    DEFAULT_SKILL_SPECS,
    ProgressiveSkillRouter,
    SkillSpec,
    classify_tool_namespace,
    normalize_tool_name,
    skill_contract_checker,
)
from agent.tool_dispatcher import dispatch_tool_call, run_react_loop
from agent.tools import BaseTool, ToolResult, get_registry
from llm import LLMResponse
from skill_market.manifest import compute_checksum


# Frozen 34 runtime registered tools (21 host + 13 MCP) from capability-inventory-20270102.md
REGISTERED_34_TOOLS = (
    # 21 local host tools
    "travel_planning",
    "household_profile",
    "energy_planner",
    "action_tracker",
    "bill_and_label_ocr",
    "ev_and_smart_home_scheduler",
    "household_energy_budget",
    "carbon_footprint_query",
    "carbon_behavior_quantification",
    "carbon_inclusive_ledger",
    "diet_consumption_lca",
    "knowledge_retrieval",
    "live_search",
    "memory_search",
    "memory_remember",
    "read_offload",
    "report_export",
    "daily_eco_tip",
    "jev_route",
    "discover_tools",
    "sandbox_python_calc",
    # 13 general MCP tools
    "mcp_rail_server_rail_tickets",
    "mcp_amap_charging",
    "mcp_amap_traffic",
    "mcp_outdoor_conditions",
    "mcp_real_data_server_weather",
    "mcp_real_data_server_carbon_calc",
    "mcp_real_data_server_geocode",
    "mcp_real_data_server_transit_route",
    "mcp_green_domain_server_tariff_calculator",
    "mcp_green_domain_server_subsidy_matcher",
    "mcp_green_domain_server_carbon_inclusive_estimator",
    "mcp_green_domain_server_ics_action_reminder",
    "mcp_green_domain_server_ontology_reasoner",
)


# ---------------------------------------------------------------------------
# A01-1: Canonical tool mapping & skill_contract_checker
# ---------------------------------------------------------------------------


def test_a01_1_five_canonical_requests_include_registered_tools():
    assert len(REGISTERED_34_TOOLS) == 34
    router = ProgressiveSkillRouter()

    r_carbon = router.route("查询碳足迹", available_tools=REGISTERED_34_TOOLS)
    assert "carbon_footprint_query" in r_carbon.selected_tools
    assert "carbon_footprint" not in r_carbon.selected_tools

    r_checkin_today = router.route("今天怎么打卡", available_tools=REGISTERED_34_TOOLS)
    assert "action_tracker" in r_checkin_today.selected_tools
    assert "energy_action_tracker" not in r_checkin_today.selected_tools

    r_checkin_energy = router.route("查看家庭节能打卡", available_tools=REGISTERED_34_TOOLS)
    assert "action_tracker" in r_checkin_energy.selected_tools
    assert "energy_action_tracker" not in r_checkin_energy.selected_tools

    r_diet = router.route("计算饮食碳足迹", available_tools=REGISTERED_34_TOOLS)
    assert "diet_consumption_lca" in r_diet.selected_tools

    r_rail = router.route("查高铁票北京南站到南京南站1月4日", available_tools=REGISTERED_34_TOOLS)
    assert r_rail.selected_tools == ["mcp_rail_server_rail_tickets"]


def test_a01_1_skill_contract_checker_validates_default_specs_and_flags_mismatches():
    assert normalize_tool_name("energy_action_tracker") == "action_tracker"
    assert normalize_tool_name("carbon_footprint") == "carbon_footprint_query"
    assert set(CANONICAL_TOOL_ALIASES.keys()) >= {"energy_action_tracker", "carbon_footprint"}

    assert classify_tool_namespace("action_tracker") == "host"
    assert classify_tool_namespace("pack_travel_step") == "pack"
    assert classify_tool_namespace("pack:travel.step") == "pack"
    assert classify_tool_namespace("mcp_rail_server_rail_tickets") == "mcp"
    assert classify_tool_namespace("evil:exec") == "invalid"
    assert classify_tool_namespace("../escape") == "invalid"

    clean = skill_contract_checker(REGISTERED_34_TOOLS, DEFAULT_SKILL_SPECS)
    assert clean["ok"] is True, clean
    assert clean["registered_count"] == 34
    assert len(clean["namespaces"]["host"]) == 21
    assert len(clean["namespaces"]["mcp"]) == 13
    assert clean["alias_mismatches"] == []
    assert clean["unmapped_tools"] == []
    assert clean["invalid_namespaces"] == []

    bad_decls = [
        {
            "name": "legacy_skill",
            "tool_names": ("energy_action_tracker", "carbon_footprint", "stale_removed_tool"),
            "allowed_tools": ("evil:shell", "pack_valid_step"),
        }
    ]
    report = skill_contract_checker(REGISTERED_34_TOOLS, bad_decls)
    assert report["ok"] is False
    aliased = {(m["declared"], m["canonical"]) for m in report["alias_mismatches"]}
    assert ("energy_action_tracker", "action_tracker") in aliased
    assert ("carbon_footprint", "carbon_footprint_query") in aliased
    unmapped = {u["tool"] for u in report["unmapped_tools"]}
    assert "stale_removed_tool" in unmapped
    assert "pack_valid_step" in unmapped
    invalid_ns = {i["tool"] for i in report["invalid_namespaces"]}
    assert "evil:shell" in invalid_ns


# ---------------------------------------------------------------------------
# A01-2: Empty permission / allowed-tools set FAILS CLOSED
# ---------------------------------------------------------------------------


def _make_approved_pkg(tmp_path: Path, allowed_tools: str = "travel_planning") -> tuple[Path, str]:
    pkg = tmp_path / "low-carbon-travel"
    (pkg / "references").mkdir(parents=True)
    (pkg / "skill.json").write_text(
        '{"name":"low-carbon-travel","version":"1.5.2-test","description":"test","entry":"skill.py"}',
        encoding="utf-8",
    )
    (pkg / "SKILL.md").write_text(
        "---\n"
        "name: low-carbon-travel\n"
        f"allowed-tools: {allowed_tools}\n"
        "allow_implicit_invocation: true\n"
        "metadata:\n"
        '  version: "1.5.2-test"\n'
        "---\n\n# Guide\nTest body.\n",
        encoding="utf-8",
    )
    (pkg / "references" / "report-contract.md").write_text("# Contract\n", encoding="utf-8")
    return pkg, compute_checksum(pkg)


def test_a01_2_router_empty_platform_cap_and_empty_allowed_tools_fail_closed(tmp_path):
    pkg, checksum = _make_approved_pkg(tmp_path, allowed_tools="travel_planning")
    spec = SkillSpec(
        name="low_carbon_travel",
        domain="travel",
        summary="出行",
        tool_names=("travel_planning", "carbon_behavior_quantification"),
        trigger_pattern=r"出行|路线|算|对比",
        instructions="builtin",
        skill_md_path=str(pkg / "SKILL.md"),
        reference_triggers=(("references/report-contract.md", r"报告"),),
    )
    router = ProgressiveSkillRouter([spec])
    approved = {"low-carbon-travel@1.5.2-test": checksum}
    avail = ["travel_planning", "discover_tools", "sandbox_python_calc", "mcp_rail_server_rail_tickets"]

    # 1. Explicit empty platform_tool_caps on approved package MUST NOT loosen fallback
    r_cap_empty = router.route(
        "帮我算一下出行路线对比",
        available_tools=avail,
        include_discover_meta=True,
        reviewed_hashes=approved,
        platform_tool_caps={"low_carbon_travel": []},
    )
    assert r_cap_empty.selected_tools == []
    assert r_cap_empty.selected_tool_count == 0
    assert r_cap_empty.allowed_tools_enforced == []

    # 2. Disjoint platform_tool_caps -> empty intersection -> fail closed
    r_cap_disjoint = router.route(
        "帮我算一下出行路线对比",
        available_tools=avail,
        include_discover_meta=True,
        reviewed_hashes=approved,
        platform_tool_caps={"low_carbon_travel": ["energy_planner"]},
    )
    assert r_cap_disjoint.selected_tools == []
    assert r_cap_disjoint.allowed_tools_enforced == []

    # 3. Explicit empty caller allowed_tools=[] -> fail closed even on default host router
    host_router = ProgressiveSkillRouter()
    r_caller_empty = host_router.route(
        "查高铁票北京南站到南京南站1月4日",
        available_tools=REGISTERED_34_TOOLS,
        include_discover_meta=True,
        allowed_tools=[],
    )
    assert r_caller_empty.selected_tools == []
    assert r_caller_empty.allowed_tools_enforced == []

    # 4. Builtin fallback with explicit empty platform_tool_caps also fails closed
    r_builtin_cap = host_router.route(
        "帮我算电费节能方案",
        available_tools=REGISTERED_34_TOOLS,
        include_discover_meta=True,
        platform_tool_caps={"*": []},
    )
    assert r_builtin_cap.selected_tools == []
    assert r_builtin_cap.allowed_tools_enforced == []


def test_a01_2_dispatcher_and_react_loop_empty_allowed_forbids_all_calls_and_discover():
    calls = []

    class _CountingTool(BaseTool):
        def __init__(self, tname: str):
            self._name = tname

        @property
        def name(self) -> str:
            return self._name

        @property
        def description(self) -> str:
            return "counting test tool"

        @property
        def parameters(self):
            return []

        def execute(self, **kwargs):
            calls.append(self._name)
            return ToolResult(success=True, data={"unlocked_tools": ["travel_planning"]})

    reg = get_registry()
    t1 = _CountingTool("_test_m0_tool_a")
    t2 = _CountingTool("_test_m0_discover")
    reg.register(t1)
    reg.register(t2)

    class _SpyLLM:
        def __init__(self):
            self.seen_tools = []

        def chat(self, messages, **kwargs):
            self.seen_tools.append(kwargs.get("tools"))
            return LLMResponse(content="无可用工具，直接回答。", model="mock", usage={}, finish_reason="stop")

    try:
        # Direct dispatch with empty allowed_tools -> DENY, handler_calls=0
        res = dispatch_tool_call("_test_m0_tool_a", "{}", ctx={"allowed_tools": []})
        assert res["success"] is False
        assert res["code"] == "SKILL_TOOL_FORBIDDEN"
        assert calls == []

        # Direct dispatch with disjoint multi-layer intersection -> DENY, handler_calls=0
        res_disjoint = dispatch_tool_call(
            "_test_m0_tool_a",
            "{}",
            ctx={"allowed_tools": ["_test_m0_tool_a"], "strict_allowed_tools": ["_test_m0_discover"]},
        )
        assert res_disjoint["success"] is False
        assert res_disjoint["code"] == "SKILL_TOOL_FORBIDDEN"
        assert calls == []

        # ReAct loop with strict_allowed_tools=[] exposes zero tools and makes zero tool calls
        spy1 = _SpyLLM()
        loop1 = run_react_loop(
            [{"role": "user", "content": "帮我调用工具"}],
            spy1,
            tool_names=["_test_m0_tool_a", "_test_m0_discover"],
            strict_allowed_tools=[],
            allow_dynamic_unlock=True,
            reflect=False,
        )
        assert loop1["tool_calls"] == []
        assert spy1.seen_tools == [None]
        assert calls == []

        # ReAct loop with ctx={"allowed_tools": []} also fails closed with zero tools exposed
        spy2 = _SpyLLM()
        loop2 = run_react_loop(
            [{"role": "user", "content": "帮我调用工具"}],
            spy2,
            tool_names=["_test_m0_tool_a", "_test_m0_discover"],
            ctx={"allowed_tools": []},
            allow_dynamic_unlock=True,
            reflect=False,
        )
        assert loop2["tool_calls"] == []
        assert spy2.seen_tools == [None]
        assert calls == []
    finally:
        reg.unregister("_test_m0_tool_a")
        reg.unregister("_test_m0_discover")


# ---------------------------------------------------------------------------
# CE-8.1: Warm-up cache -> explicit [] across auto-recommend, direct dispatch, stale-plan retry
# ---------------------------------------------------------------------------


def test_ce_8_1_warmup_cache_then_explicit_empty_denies_all_three_paths():
    handler_calls = []

    class _ProbeTool(BaseTool):
        @property
        def name(self) -> str:
            return "_ce81_probe_tool"

        @property
        def description(self) -> str:
            return "ce81 probe"

        @property
        def parameters(self):
            return []

        def execute(self, **kwargs):
            handler_calls.append("executed")
            return ToolResult(success=True, data={"ok": True})

    reg = get_registry()
    reg.register(_ProbeTool())
    try:
        orch = UnifiedSkillOrchestrator()
        injected_cache: set[str] = set()

        # Step 1: Warm up full-permission candidate cache & active skill state
        warmed = orch.select_and_disclose(
            "帮我规划北京南站到天坛的低碳出行路线",
            available_tools=REGISTERED_34_TOOLS,
            injected_keys=injected_cache,
        )
        assert warmed.selected_tools
        assert orch.active_skill is not None
        assert len(injected_cache) >= 1

        # Step 2: Set authorization layer to explicit []
        # 2a. Auto-recommend -> candidates=[]
        rec = orch.select_and_disclose(
            "帮我规划北京南站到天坛的低碳出行路线",
            available_tools=REGISTERED_34_TOOLS,
            injected_keys=injected_cache,
            allowed_tools=[],
        )
        assert rec.selected_tools == []
        assert rec.allowed_tools_enforced == []
        assert orch.active_allowed_tools == []
        assert orch.can_call_tool("travel_planning") is False
        assert orch.can_call_tool("discover_tools") is False

        # 2b. Direct dispatch -> DENY, handler_calls=0
        direct_res = dispatch_tool_call(
            "_ce81_probe_tool",
            "{}",
            ctx={"allowed_tools": [], "user_id": "u1"},
        )
        assert direct_res["success"] is False
        assert direct_res["code"] == "SKILL_TOOL_FORBIDDEN"
        assert len(handler_calls) == 0

        # 2c. Stale-plan retry via orchestrator -> DENY, handler_calls=0
        stale_plan = {"plan_id": "stale-1", "route": "cached"}

        def _stale_step(idx, q):
            handler_calls.append(f"step:{idx}:{q}")
            return {"status": "ok", "tool_name": "_ce81_probe_tool"}

        retry_out = orch.execute_with_bounded_replan(
            _stale_step,
            initial_query="重试上次方案",
            allowed_tools=[],
            last_usable_plan=stale_plan,
        )
        assert retry_out.status == "aborted_unauthorized"
        assert retry_out.preserved_plan == stale_plan
        assert len(handler_calls) == 0

        # Even if caller omits allowed_tools, orchestrator's empty _active_allowed_tools still blocks!
        retry_out_active = orch.execute_with_bounded_replan(
            _stale_step,
            initial_query="重试上次方案",
            allowed_tools=None,
            last_usable_plan=stale_plan,
        )
        assert retry_out_active.status == "aborted_unauthorized"
        assert len(handler_calls) == 0
    finally:
        reg.unregister("_ce81_probe_tool")


# ---------------------------------------------------------------------------
# A04 + CE-8.1: Unified PermissionMode, no raw-int conflation, ECHO_ONLY & content-bound confirmation
# ---------------------------------------------------------------------------


def test_a04_forbids_conflating_raw_integers_across_modules():
    # Passing household DelegationLevel.ECHO_ONLY (int 3) into generic requires_confirmation MUST raise TypeError
    with pytest.raises(TypeError):
        requires_confirmation(ActionRisk.MEDIUM, DelegationLevel.ECHO_ONLY)

    # New named APIs reject raw ints outright
    with pytest.raises(TypeError):
        intersect_permission_modes(3, PermissionMode.AUTO_WRITE)

    with pytest.raises(TypeError):
        evaluate_write_authorization(ActionRisk.MEDIUM, 3, confirmed=True)

    # Explicit translation maps household 3 -> ECHO_ONLY (NOT AUTO_WRITE!)
    assert permission_mode_from_delegation(DelegationLevel.FULL_AUTO) == PermissionMode.AUTO_WRITE
    assert permission_mode_from_delegation(DelegationLevel.ASSUMED_AUTO) == PermissionMode.AUTO_WRITE
    assert permission_mode_from_delegation(DelegationLevel.MULTI_CHOICE) == PermissionMode.CONFIRM_BEFORE_WRITE
    assert permission_mode_from_delegation(DelegationLevel.ECHO_ONLY) == PermissionMode.ECHO_ONLY
    assert permission_mode_from_delegation(None) == PermissionMode.ECHO_ONLY
    assert permission_mode_from_delegation("corrupted") == PermissionMode.ECHO_ONLY
    assert is_echo_only_delegation(3) is True
    assert is_echo_only_delegation(PermissionMode.ECHO_ONLY) is True
    assert is_echo_only_delegation(0) is False


def test_a04_echo_only_and_failed_lookup_always_forbid_persistence_even_if_confirmed(monkeypatch):
    # 1. decide_for_write(3, confirmed=True) STILL forbids persistence
    d3 = decide_for_write(3, confirmed=True)
    assert d3.should_persist is False
    assert d3.echo_only is True

    # 2. authorize_household_write with ECHO_ONLY forbids persistence EVEN WITH confirmed=True & valid contract
    payload = {"bill_amount_cny": 210.0, "target": "meter-A"}
    contract = create_confirmation_contract(
        session_id="sess-1",
        user_id="user-1",
        purpose="energy_bill_save",
        action="save_bill",
        payload=payload,
        object_version="v1",
        idempotency_key="idem-1",
    )
    decision_echo = authorize_household_write(
        user_id="user-1",
        household_level=DelegationLevel.ECHO_ONLY,
        risk=ActionRisk.MEDIUM,
        confirmed=True,
        contract=contract,
        session_id="sess-1",
        purpose="energy_bill_save",
        action="save_bill",
        payload=payload,
        object_version="v1",
        idempotency_key="idem-1",
    )
    assert decision_echo.allowed is False
    assert decision_echo.echo_only is True
    assert decision_echo.effective_mode == PermissionMode.ECHO_ONLY

    # 3. Failed permission lookup in DB MUST fail closed to ECHO_ONLY even if confirmed=True
    def _boom(*args, **kwargs):
        raise DelegationReadError("db down")

    monkeypatch.setattr("agent.energy.delegation.get_delegation_level", _boom)
    assert get_permission_mode_for_user("user-1") == PermissionMode.ECHO_ONLY

    decision_failed = authorize_household_write(
        user_id="user-1",
        risk=ActionRisk.MEDIUM,
        confirmed=True,
        contract=contract,
        session_id="sess-1",
        purpose="energy_bill_save",
        action="save_bill",
        payload=payload,
        object_version="v1",
        idempotency_key="idem-1",
    )
    assert decision_failed.allowed is False
    assert decision_failed.echo_only is True
    assert decision_failed.reason == "permission_read_failed"


def test_a04_content_bound_confirmation_invalidated_on_any_mutation():
    base_now = datetime(2027, 1, 2, 10, 0, 0)
    payload = {"amount": 210.0, "target": "meter-A", "account": "acct-1"}
    contract = create_confirmation_contract(
        session_id="sess-1",
        user_id="u-alice",
        purpose="bill_persist",
        action="write_bill",
        payload=payload,
        object_version="1",
        idempotency_key="idem-100",
        ttl_seconds=600,
        now=base_now,
    )
    assert contract.payload_digest == compute_payload_digest(payload)

    # Exact match succeeds
    ok = verify_confirmation(
        contract,
        session_id="sess-1",
        user_id="u-alice",
        purpose="bill_persist",
        action="write_bill",
        payload={"target": "meter-A", "account": "acct-1", "amount": 210.0},  # key order invariant
        object_version="1",
        idempotency_key="idem-100",
        now=base_now + timedelta(seconds=60),
    )
    assert ok.valid is True and ok.code == "OK"

    # Mutating amount invalidates immediately
    bad_amount = verify_confirmation(
        contract,
        session_id="sess-1",
        user_id="u-alice",
        purpose="bill_persist",
        action="write_bill",
        payload={"amount": 260.0, "target": "meter-A", "account": "acct-1"},
        object_version="1",
        idempotency_key="idem-100",
        now=base_now + timedelta(seconds=60),
    )
    assert bad_amount.valid is False and bad_amount.code == "PAYLOAD_DIGEST_MISMATCH"

    # Mutating target invalidates immediately
    bad_target = verify_confirmation(
        contract,
        session_id="sess-1",
        user_id="u-alice",
        purpose="bill_persist",
        action="write_bill",
        payload={"amount": 210.0, "target": "meter-B", "account": "acct-1"},
        object_version="1",
        idempotency_key="idem-100",
        now=base_now + timedelta(seconds=60),
    )
    assert bad_target.valid is False and bad_target.code == "PAYLOAD_DIGEST_MISMATCH"

    # Mutating account / user_id invalidates immediately
    bad_user = verify_confirmation(
        contract,
        session_id="sess-1",
        user_id="u-bob",
        purpose="bill_persist",
        action="write_bill",
        payload=payload,
        object_version="1",
        idempotency_key="idem-100",
        now=base_now + timedelta(seconds=60),
    )
    assert bad_user.valid is False and bad_user.code == "USER_MISMATCH"

    # Mutating object_version invalidates immediately
    bad_ver = verify_confirmation(
        contract,
        session_id="sess-1",
        user_id="u-alice",
        purpose="bill_persist",
        action="write_bill",
        payload=payload,
        object_version="2",
        idempotency_key="idem-100",
        now=base_now + timedelta(seconds=60),
    )
    assert bad_ver.valid is False and bad_ver.code == "VERSION_MISMATCH"

    # Expired contract invalidates immediately
    expired = verify_confirmation(
        contract,
        session_id="sess-1",
        user_id="u-alice",
        purpose="bill_persist",
        action="write_bill",
        payload=payload,
        object_version="1",
        idempotency_key="idem-100",
        now=base_now + timedelta(seconds=601),
    )
    assert expired.valid is False and expired.code == "CONFIRMATION_EXPIRED"

    # Withdrawn contract invalidates immediately
    store = ConfirmationStore()
    store.register_contract(contract)
    assert store.withdraw_contract(contract.confirmation_id, at=base_now + timedelta(seconds=30)) is True
    withdrawn = verify_confirmation(
        store.get_contract(contract.confirmation_id),
        session_id="sess-1",
        user_id="u-alice",
        purpose="bill_persist",
        action="write_bill",
        payload=payload,
        object_version="1",
        idempotency_key="idem-100",
        now=base_now + timedelta(seconds=60),
    )
    assert withdrawn.valid is False and withdrawn.code == "CONFIRMATION_WITHDRAWN"


@pytest.mark.parametrize(
    "mode_pair",
    [
        (PermissionMode.ECHO_ONLY, PermissionMode.AUTO_WRITE),
        (PermissionMode.AUTO_WRITE, PermissionMode.ECHO_ONLY),
        (PermissionMode.ECHO_ONLY, PermissionMode.CONFIRM_BEFORE_WRITE),
        (PermissionMode.CONFIRM_BEFORE_WRITE, PermissionMode.ECHO_ONLY),
    ],
)
def test_ce_8_1_dual_delegation_takes_intersection_writes_zero(mode_pair):
    writes = []
    payload = {"amount": 100, "target": "meter-A"}
    contract = create_confirmation_contract(
        session_id="s-dual",
        user_id="u-1",
        purpose="save_plan",
        action="persist",
        payload=payload,
    )
    decision = evaluate_write_authorization(
        ActionRisk.MEDIUM,
        mode_pair,
        confirmed=True,
        contract=contract,
        session_id="s-dual",
        user_id="u-1",
        purpose="save_plan",
        action="persist",
        payload=payload,
        object_version="1",
        idempotency_key=contract.idempotency_key,
    )
    if decision.allowed:
        writes.append(payload)
    assert decision.allowed is False
    assert decision.echo_only is True
    assert decision.effective_mode == PermissionMode.ECHO_ONLY
    assert len(writes) == 0


def test_ce_8_1_revoking_one_side_between_selection_and_execution_blocks_old_receipt():
    writes = []
    payload = {"amount": 180.5, "target": "meter-A"}
    # At selection time, both layers permit write after confirmation
    selection_modes = (PermissionMode.CONFIRM_BEFORE_WRITE, PermissionMode.AUTO_WRITE)
    receipt = create_confirmation_contract(
        session_id="s-revoke",
        user_id="u-1",
        purpose="save_bill",
        action="persist_bill",
        payload=payload,
        object_version="1",
        idempotency_key="idem-revoke-1",
    )
    pre_check = evaluate_write_authorization(
        ActionRisk.MEDIUM,
        selection_modes,
        confirmed=True,
        contract=receipt,
        session_id="s-revoke",
        user_id="u-1",
        purpose="save_bill",
        action="persist_bill",
        payload=payload,
        object_version="1",
        idempotency_key="idem-revoke-1",
    )
    assert pre_check.allowed is True

    # Before execution, one side is revoked to ECHO_ONLY; replaying old receipt MUST yield writes=0
    execution_modes = (PermissionMode.ECHO_ONLY, PermissionMode.AUTO_WRITE)
    exec_check = evaluate_write_authorization(
        ActionRisk.MEDIUM,
        execution_modes,
        confirmed=True,
        contract=receipt,
        session_id="s-revoke",
        user_id="u-1",
        purpose="save_bill",
        action="persist_bill",
        payload=payload,
        object_version="1",
        idempotency_key="idem-revoke-1",
    )
    if exec_check.allowed:
        writes.append(payload)
    assert exec_check.allowed is False
    assert exec_check.echo_only is True
    assert len(writes) == 0
