"""Progressive Agent Skills disclosure & permission boundary tests (CE-3.1~3.3)."""
from __future__ import annotations

from pathlib import Path

from agent.skill_router import ProgressiveSkillRouter, SkillSpec
from agent.tool_dispatcher import dispatch_tool_call, run_react_loop
from llm import LLMResponse
from skill_market.manifest import compute_checksum


def _make_synthetic_skill_pkg(tmp_path: Path, *, version="1.5.2-synth",
                              allow_implicit=True, allowed_tools="travel_planning"):
    pkg = tmp_path / "low-carbon-travel"
    (pkg / "references").mkdir(parents=True)
    (pkg / "scripts").mkdir(parents=True)
    (pkg / "skill.json").write_text(
        '{"name":"low-carbon-travel","version":"' + version + '","description":"合成已审出行技能","entry":"skill.py"}',
        encoding="utf-8",
    )
    (pkg / "SKILL.md").write_text(
        "---\n"
        "name: low-carbon-travel\n"
        f"allowed-tools: {allowed_tools}\n"
        f"allow_implicit_invocation: {'true' if allow_implicit else 'false'}\n"
        "metadata:\n"
        f'  version: "{version}"\n'
        "---\n\n"
        "# 合成已审绿色出行指南\n"
        "必须核对起终点、真实路线与碳排口径，不得编造道路或填0。\n",
        encoding="utf-8",
    )
    (pkg / "references" / "report-contract.md").write_text(
        "# 交付合同\n报告必须使用确定性模板，不得自由生成 HTML。\n",
        encoding="utf-8",
    )
    (pkg / "references" / "evidence-contract.md").write_text(
        "# 证据合同\n未知碳排保持缺失，严禁填 0 或跨口径比较。\n",
        encoding="utf-8",
    )
    (pkg / "scripts" / "check_result.py").write_text(
        "print('SHOULD_NEVER_EXECUTE_OR_DISCLOSE')\n",
        encoding="utf-8",
    )
    return pkg, compute_checksum(pkg)


def test_real_approved_low_carbon_travel_respects_boundaries_and_unreviewed_stays_blocked():
    """Owner-approved low-carbon-travel v1.5.2 discloses safely with scripts disabled; default explicit-only keeps builtin v2.0.0; unreviewed skills stay blocked."""
    router = ProgressiveSkillRouter()
    # 1. Explicit-only default traffic (CE-6.1/CE-6.3) stays on builtin v2.0.0 without shadowing
    default_res = router.route(
        "帮我规划北京南站到天坛的低碳出行路线并生成HTML报告",
        available_tools=["travel_planning", "carbon_behavior_quantification", "knowledge_retrieval"],
        domain_hint="travel",
        force_explicit_extensions=True,
    )
    assert "low_carbon_travel" in default_res.matched_skills
    assert default_res.disclosure_blocked.get("low_carbon_travel") == "implicit_invocation_disabled"
    assert "TravelHarness" in "\n".join(default_res.skill_instructions)

    # 2. Explicit invocation of approved low-carbon-travel v1.5.2 binds checksum, enforces allowed-tools, keeps scripts disabled
    explicit_res = router.route(
        "帮我规划北京南站到天坛的低碳出行路线并生成HTML报告",
        available_tools=["travel_planning", "carbon_behavior_quantification", "knowledge_retrieval"],
        explicit_skills=["low_carbon_travel"],
        platform_tool_caps={"low_carbon_travel": ["travel_planning"]},
        force_explicit_extensions=True,
    )
    assert explicit_res.skill_checksums.get("low_carbon_travel") == "4cdf9658a5ab1bdb76b0641795022a3400af882cd69e5d8fe73d31c1794d02c7"
    assert explicit_res.disclosed_tiers["low_carbon_travel"] == ["tier1", "tier2", "tier3"]
    assert explicit_res.allowed_tools_enforced == ["travel_planning"]
    assert explicit_res.script_execution_allowed is False
    # 3. Unreviewed skill package (e.g. energy_planning) remains strictly blocked
    unreviewed_res = router.route("我家空调电费太高怎么节能", available_tools=["energy_planner"], domain_hint="energy")
    assert unreviewed_res.disclosure_blocked.get("energy_planning")
    assert unreviewed_res.disclosed_tiers["energy_planning"] == ["tier1"]


def test_three_tier_progressive_disclosure_positive_negative_and_revocation(tmp_path):
    """Tier 1 metadata -> Tier 2 SKILL.md on trigger -> Tier 3 references on branch; revocation blocks immediately."""
    pkg, checksum = _make_synthetic_skill_pkg(tmp_path)
    spec = SkillSpec(
        name="low_carbon_travel",
        domain="travel",
        summary="低碳出行规划",
        tool_names=("travel_planning", "carbon_behavior_quantification"),
        trigger_pattern=r"出行|路线|怎么走|通勤|地铁|骑行",
        instructions="内置回退指引",
        skill_md_path=str(pkg / "SKILL.md"),
        reference_triggers=(
            ("references/report-contract.md", r"报告|HTML|导出"),
            ("references/evidence-contract.md", r"碳排|核验|证据|口径"),
        ),
    )
    router = ProgressiveSkillRouter([spec])
    approved = {"low-carbon-travel@1.5.2-synth": checksum}

    # Tier 1: metadata index does not load body or references
    meta = router.metadata_index()
    assert len(meta) == 1 and meta[0]["name"] == "low_carbon_travel"

    # Negative trigger: unrelated query must NOT load Tier 2/3
    neg = router.route("我家空调温度调高一度能省多少电？", available_tools=["travel_planning", "energy_planner"],
                       reviewed_hashes=approved)
    assert "low_carbon_travel" not in neg.matched_skills
    assert not neg.disclosed_tiers

    # Positive trigger (route only, no report/evidence branch) -> Tier 2 only, no Tier 3
    pos2 = router.route("从北京南站坐地铁到天坛怎么走", available_tools=["travel_planning", "energy_planner"],
                        reviewed_hashes=approved)
    assert pos2.disclosed_tiers["low_carbon_travel"] == ["tier1", "tier2"]
    assert not pos2.disclosed_references
    assert "合成已审绿色出行指南" in "\n".join(pos2.skill_instructions)
    assert "SHOULD_NEVER_EXECUTE_OR_DISCLOSE" not in "\n".join(pos2.skill_instructions)
    assert pos2.allowed_tools_enforced == ["travel_planning"]
    assert pos2.selected_tools == ["travel_planning"]

    # Positive trigger with report branch -> Tier 2 + Tier 3 report-contract.md only
    pos3 = router.route("规划地铁出行并导出HTML报告", available_tools=["travel_planning", "energy_planner"],
                        reviewed_hashes=approved)
    assert pos3.disclosed_tiers["low_carbon_travel"] == ["tier1", "tier2", "tier3"]
    assert pos3.disclosed_references["low_carbon_travel"] == ["references/report-contract.md"]
    assert "交付合同" in "\n".join(pos3.skill_instructions)
    assert "证据合同" not in "\n".join(pos3.skill_instructions)

    # Checksum tamper or review revocation blocks disclosure immediately
    (pkg / "SKILL.md").write_text((pkg / "SKILL.md").read_text(encoding="utf-8") + "\n篡改文本", encoding="utf-8")
    tampered = router.route("规划地铁出行并导出HTML报告", available_tools=["travel_planning"],
                            reviewed_hashes=approved)
    assert tampered.disclosure_blocked.get("low_carbon_travel") == "checksum_mismatch"
    assert "篡改文本" not in "\n".join(tampered.skill_instructions)

    revoked = router.route("规划地铁出行", available_tools=["travel_planning"], reviewed_hashes={})
    assert revoked.disclosure_blocked.get("low_carbon_travel") == "unreviewed_revision"


def test_ce_3_2_single_flight_deduplication_and_implicit_invocation_gate(tmp_path):
    """CE-3.2: Retry/concurrent calls do not re-inject Tier 2/3; allow_implicit_invocation=False blocks implicit trigger."""
    pkg, checksum = _make_synthetic_skill_pkg(tmp_path, allow_implicit=False)
    spec = SkillSpec(
        name="low_carbon_travel",
        domain="travel",
        summary="低碳出行规划",
        tool_names=("travel_planning",),
        trigger_pattern=r"出行|路线",
        instructions="内置回退指引",
        skill_md_path=str(pkg / "SKILL.md"),
        allow_implicit_invocation=False,
        reference_triggers=(("references/report-contract.md", r"报告|HTML"),),
    )
    router = ProgressiveSkillRouter([spec])
    approved = {"low-carbon-travel@1.5.2-synth": checksum}

    # Implicit invocation must be blocked
    imp = router.route("规划地铁出行报告", available_tools=["travel_planning"], domain_hint="travel",
                       reviewed_hashes=approved)
    assert "low_carbon_travel" not in imp.matched_skills

    # Explicit invocation succeeds and single-flight deduplicates retries
    injected = set()
    first = router.route("规划地铁出行报告", available_tools=["travel_planning"],
                         explicit_skills=["low_carbon_travel"], reviewed_hashes=approved, injected_keys=injected)
    assert len(first.skill_instructions) == 2  # Tier 2 + Tier 3
    retry = router.route("规划地铁出行报告", available_tools=["travel_planning"],
                         explicit_skills=["low_carbon_travel"], reviewed_hashes=approved, injected_keys=injected)
    assert retry.skill_instructions == []
    assert len(retry.deduplicated_keys) == 2


def test_ce_3_3_allowed_tools_and_script_execution_guard_enforced_in_dispatcher():
    """CE-3.3: Tool outside allowed-tools and unreviewed skill script execution are blocked across entry points."""
    blocked_tool = dispatch_tool_call(
        "knowledge_retrieval",
        '{"query": "电价"}',
        ctx={"user_id": "u1", "allowed_tools": ["travel_planning"], "allow_script_execution": False},
    )
    assert blocked_tool["success"] is False
    assert blocked_tool.get("code") == "SKILL_TOOL_FORBIDDEN"

    blocked_script = dispatch_tool_call(
        "travel_planning",
        '{"origin": "skills/low-carbon-travel/scripts/check_result.py", "destination": "天坛"}',
        ctx={"user_id": "u1", "allowed_tools": ["travel_planning"], "allow_script_execution": False},
    )
    assert blocked_script["success"] is False
    assert blocked_script.get("code") == "SKILL_SCRIPT_FORBIDDEN"

    # In run_react_loop, strict_allowed_tools prevents calling unauthorized tools
    from agent.tools import BaseTool, get_registry

    class _DummyTravelTool(BaseTool):
        name = "travel_planning"
        description = "synthetic travel tool"
        parameters = []

        def execute(self, **kwargs):
            return {"ok": True}

    reg = get_registry()
    added_dummy = False
    if not reg.get("travel_planning"):
        reg.register(_DummyTravelTool())
        added_dummy = True

    class _FakeLLM:
        def __init__(self):
            self.calls = 0

        def chat(self, messages, **kwargs):
            self.calls += 1
            if self.calls == 1:
                return LLMResponse(
                    content="",
                    model="mock",
                    usage={},
                    finish_reason="tool_calls",
                    tool_calls=[{"id": "tc1", "name": "energy_planner", "arguments": "{}"}],
                )
            return LLMResponse(content="已按允许的工具范围处理。", model="mock", usage={}, finish_reason="stop")

    try:
        loop_res = run_react_loop(
            [{"role": "user", "content": "规划出行"}],
            _FakeLLM(),
            tool_names=["travel_planning", "discover_tools"],
            strict_allowed_tools=["travel_planning"],
            ctx={"user_id": "u1", "allowed_tools": ["travel_planning"]},
            reflect=False,
        )
        assert loop_res["tool_calls"], loop_res
        assert loop_res["tool_calls"][0]["name"] == "energy_planner"
        assert loop_res["tool_calls"][0]["success"] is False
        assert "不在本轮允许列表中" in str(loop_res["tool_calls"][0]["output"])
    finally:
        if added_dummy:
            reg.unregister("travel_planning")
