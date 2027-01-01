"""Check evidence and prompt minimization independently of the planner."""
from copy import deepcopy
import json

from agent.context_builder import _clip_section, _serialize_profile_facts
from agent.llm_reasoner import LLMReasoner, MockLLMClient


def test_compact_facts_do_not_merge_uncertainty_or_revisions():
    def node(field, value, **extra):
        return {"node_type": "household_fact", "properties": {
            "field": field, "value": value, "source": "user_form", "status": "confirmed",
            "revision": "rev-A", "confirmed_at": "2026-12-01", **extra}}

    facts = [{"node_type": "user", "properties": {"user_id": "hidden-id"}},
             node("family_size", 2), node("uses_gas", False),
             node("shower_minutes", 8, status="estimated"), node("city", "beijing", revision="rev-B"),
             node("monthly_water_bill", 42, status="skipped"), node("phone", "secret"),
             node("home_size_sqm", 70, source="chat_explicit")]
    default = _serialize_profile_facts(facts)
    text = _serialize_profile_facts(facts, compact_household=True)
    assert "User: hidden-id" in default and "hidden-id" not in text
    assert "secret" not in text and "42" not in text and "phone = [REDACTED]" in text
    assert "uses_gas = False [E1]" in text and "E2 evidence: user_form, status=estimated" in text
    assert "E3 evidence:" in text and "revision=rev-B" in text
    assert "E4 evidence: user_form, status=skipped" in text
    assert "E5 evidence: chat_explicit" in text
    for limit in range(20, len(text), 5):
        clipped = _clip_section(text, limit, "profile", whole_lines=True)
        assert "[E1]" not in clipped or "[E1 evidence: user_form" in clipped


def test_prompt_preserves_known_zero_and_drops_private_or_unquantified_fields():
    action = dict(id="action-a", title="合成行动", source_ref="synthetic:annual", difficulty=2,
                  description="按条件选择", fit_reason="符合设备条件", missing_information=["用量"],
                  estimate_kind="calculated", estimate_period="year", estimated_saving_cny=0,
                  estimated_saving_co2_kg=0, quantified_fields=["estimated_saving_cny"],
                  estimate_details={"raw": "private-example"})
    plan = dict(id="private-example", user_id="private-example", total_estimated_saving_cny=200,
                profile_snapshot=dict(priority="comfort", excluded_actions=["b"], already_doing=["c"],
                                      intake_answers={"unrelated": "private-example"}),
                constraint_application={"provenance": {"priority_status": "provided",
                                        "priority_source": "temporary_overlay"}}, actions=[action])
    before = deepcopy(plan)
    llm = MockLLMClient('{"explanation":"这项行动适合已有设备。","selected_action_ids":["action-a"]}')
    result = LLMReasoner(llm).explain("confirmed", "kg", "", plan, "请给我节能建议")
    prompt = llm.calls[0]["user"]
    assert result.selected_action_ids == ["action-a"] and plan == before
    assert "private-example" not in prompt and "total_estimated_saving_cny" not in prompt
    sent = json.loads(prompt.split("[模板生成的方案]\n")[1].split("\n\n[用户最近消息]")[0])
    assert sent["constraints"] == {"priority": "comfort", "already_doing": ["c"], "excluded_actions": ["b"],
                                   "priority_status": "provided", "priority_source": "temporary_overlay"}
    assert sent["actions"][0]["estimated_saving_cny"] == 0
    assert "estimated_saving_co2_kg" not in sent["actions"][0]
    for key in ("id", "difficulty", "fit_reason", "source_ref", "missing_information", "description"):
        assert action[key] == sent["actions"][0][key]
