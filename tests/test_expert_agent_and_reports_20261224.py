"""Regression tests for 2026-12-24 Expert Mode Agent & Dual HTML Report redesign."""
from __future__ import annotations

import json


def test_energy_html_report_drops_tailwind_bloat_and_passes_sandbox_audit():
    """B1: Energy HTML report drops 407 KiB tailwind.js, stays < 80 KiB, has SVG charts & 24h TOU strip."""
    from agent.html_reporter import HTMLReporter
    from agent.sandbox_runtime import audit_html_artifact

    reporter = HTMLReporter()
    html = reporter.render_energy_plan(
        user_id="user_expert_24",
        profile={
            "city": "北京",
            "family_size": 3,
            "appliances": ["空调", "冰箱", "洗衣机", "电热水器"],
            "monthly_electricity_bill": 260,
            "priority": "money",
        },
        profile_sources={"city": "user_form", "family_size": "user_form", "monthly_electricity_bill": "chat_explicit"},
        plan={
            "id": "plan_exp24",
            "created_at": "2026-12-24 22:00",
            "actions": [
                {
                    "id": "ac_temp_up_1c",
                    "title": "空调夏季上调 1°C",
                    "category": "electricity",
                    "description": "室温稳定后从 25°C 调至 26°C 并配合微风模式。",
                    "difficulty": 1,
                    "annual_saving_cny": 120,
                    "annual_saving_co2_kg": 85.0,
                    "source_ref": "https://example.org/ac-saving",
                    "fit_reason": "家里有空调且偏好省钱",
                },
                {
                    "id": "washer_full_load",
                    "title": "洗衣机满桶洗涤",
                    "category": "water",
                    "description": "凑足七八成桶量再启动标准洗。",
                    "difficulty": 1,
                    "source_ref": "https://example.org/washer",
                    "fit_reason": "低摩擦易坚持",
                },
            ],
        },
        today_card={"actions": [{"id": "ac_temp_up_1c", "title": "空调夏季上调 1°C", "description": "调至26°C", "difficulty": 1}]},
        llm_explanation="结合你家 3 口人与省钱偏好，建议先从空调上调 1°C 和满桶洗衣两个低摩擦动作切入。",
        llm_meta={"llm_used": True, "llm_real": True, "confidence": 0.91, "context_chars": 1200},
        anti_hallu_passed=True,
        profile_field_count=3,
        behavior_scaffold={
            "stage": "准备",
            "if_then_plan": {"cue": "睡前调空调定时时", "action": "把空调调至26°C", "fallback": "若怕热则先清洁滤网"},
        },
    )

    audit = audit_html_artifact(html)
    assert audit.passed is True, audit.violations
    assert len(html.encode("utf-8")) < 80 * 1024  # Down from ~450 KiB!
    assert "tailwindcss" not in html.lower()
    assert "@media print" in html
    assert "progress-ring-arc" in html
    assert "tou-strip" in html
    assert "效用条颜色图例" in html
    assert "结合你家 3 口人与省钱偏好" in html


def test_travel_html_report_single_script_svg_day_diagram_and_6_gate_seal():
    """B2: Travel HTML report preserves single <script>, adds SVG day stop diagram & 6-gate visual seal."""
    from agent.travel_reporter import TravelHTMLReporter

    reporter = TravelHTMLReporter()
    html, audit = reporter.render_travel_plan(
        tool_result={
            "request_kind": "itinerary",
            "origin": "北京南站",
            "destination": "南京",
            "weather": {"condition": "晴", "temp_c": 16},
            "itinerary": {
                "base_city": "南京",
                "days": [
                    {
                        "day": 1,
                        "city": "南京",
                        "places": [
                            {"name": "中山陵", "status": "verified"},
                            {"name": "明孝陵", "status": "verified"},
                            {"name": "夫子庙", "status": "verified"},
                        ],
                    }
                ],
                "strategies": [{"title": "低碳高效城市游", "line": "地铁+步行串联"}],
            },
        },
        harness_report={
            "gates_passed": True,
            "gates": {
                "G1_evidence_integrity": True,
                "G2_weather_and_scope_safety": True,
                "G3_carbon_boundary_honesty": True,
                "G4_privacy_and_ownership": True,
                "G5_ranking_consistency": True,
                "G6_delivery_completeness": True,
            },
        },
        behavior_scaffold={"stage": "准备"},
    )

    assert audit["passed"] is True
    assert html.count("<script>") == 1
    assert "seal-strip" in html
    assert "6/6 门禁全过" in html
    assert "day-svg" in html
    assert "已核验地点顺序示意，非道路地图" in html
    assert "btn-travel-print" in html


def test_context_pack_deduplicates_notice_header_and_redistributes_slack():
    """A2: ContextPack emits full _NOTICE once and short continuation notice on later sections, redistributing empty slack."""
    from agent.context_pack import _NOTICE, _SHORT_NOTICE, build_context_pack

    big_knowledge = {
        "sources": [
            {"title": f"政策条目{i}", "content": "低碳节能阶梯电价与峰谷电价公开说明文本" * 18, "evidence_status": "verified_current"}
            for i in range(6)
        ]
    }
    pack = build_context_pack(
        user_id="acct_ctx24",
        conversation_id="conv_ctx24",
        profile={"user_id": "acct_ctx24", "city": "北京", "family_size": 3},
        knowledge=big_knowledge,
    )
    msgs = pack.messages()
    assert len(msgs) == 2
    assert msgs[0]["content"].startswith(_NOTICE)
    assert msgs[1]["content"].startswith(_SHORT_NOTICE)
    # Verify JSON parsing contract (rsplit("\n", 1)[-1]) still works on every message
    for m in msgs:
        parsed = json.loads(m["content"].rsplit("\n", 1)[-1])
        assert parsed["context_pack_version"] == 1
    # With empty task/working_memory/memories/wiki/experience, knowledge gets slack > legacy 2200 cap
    assert len(msgs[1]["content"]) > 2200


def test_llm_reasoner_injects_behavior_context_and_expanded_if_then_library():
    """A1 & A3: LLMReasoner accepts behavior_context; behavior_closure covers expanded catalog actions."""
    from agent.behavior_closure import select_behavior_scaffold
    from agent.llm_reasoner import LLMClient, make_reasoner

    captured_prompts = []

    class _CaptureLLM(LLMClient):
        def chat(self, system: str, user: str) -> str:
            captured_prompts.append(user)
            return json.dumps({
                "explanation": "你正处于准备阶段，建议先从空调上调 1°C 开始试一次。",
                "selected_action_ids": ["ac_temp_up_1c"],
                "follow_up_questions": [],
                "confidence": 0.9,
            }, ensure_ascii=False)

    reasoner = make_reasoner(llm_client=_CaptureLLM())
    res = reasoner.explain(
        profile_section="3口人，北京",
        knowledge_section="空调上调1度",
        schema_section="",
        plan_dict={"actions": [{"id": "ac_temp_up_1c", "title": "空调上调1°C", "description": "制冷26度", "source_ref": "ref1"}]},
        user_message="帮我制定节能方案",
        behavior_context="当前行为阶段：准备（提供低摩擦微步）",
    )
    assert any("当前行为阶段：准备" in p for p in captured_prompts)
    assert "空调上调" in res.explanation

    for aid in ("ac_temp_26", "led_bulb_replace", "standby_power_strip", "walk_short_trip", "hsr_over_flight"):
        sc = select_behavior_scaffold(stage="准备", primary_action_id=aid, primary_action_title="测试行动")
        then_text = (sc.get("implementation_intention") or {}).get("then_action", "")
        assert then_text and "最小、最顺手的一步" not in then_text, aid


def test_energy_chat_summary_preserves_richer_explanation_and_stage_cue():
    """A1: chat_summary keeps up to 280/360 chars of explanation and renders stage-adaptive draft cue."""
    from types import SimpleNamespace
    from agent.energy.response import chat_summary

    profile = SimpleNamespace(priority="money", appliances=["空调", "冰箱"], family_size=3)
    action = SimpleNamespace(
        id="ac_temp_up_1c", title="空调上调 1°C", when_to_do="睡前", description="调至26°C",
        fit_reason="适合夏季制冷", annual_saving_cny=120, annual_saving_co2_kg=80,
        estimate_details=None, to_dict=lambda: {"id": "ac_temp_up_1c", "annual_saving_cny": 120},
    )
    plan = SimpleNamespace(actions=[action])
    long_exp = "这是一段经过防幻觉校验的个性化节能分析说明，详细解释为什么结合你家三口人和省钱优先偏好先从空调微调和待机断电开始。" * 2
    lines = chat_summary(profile, plan, explanation=long_exp, draft=True, stage="准备")
    joined = "\n".join(lines)
    assert "顺手试 1 次的微步" in joined
    assert len(long_exp) > 100
    assert long_exp[:120] in joined
