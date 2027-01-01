"""Energy chat keeps calculations/report while avoiding serial narrative calls."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

from agent.core import GreenAgent
from agent.energy.models import HouseholdProfile
from agent.energy.planner import EnergyPlanner
from agent.energy.response import action_estimate, chat_summary


class Manager:
    def __init__(self, data):
        self.data = deepcopy(data)
        self.reads = []

    def get_profile(self, uid, refresh=False):
        self.reads.append(refresh)
        return deepcopy(self.data)

    def update_profile(self, uid, updates):
        self.data.update(deepcopy(updates))
        return True


@pytest.fixture
def energy_agent(monkeypatch, tmp_path):
    from agent.energy import household_store, delegation, weekly
    import paths
    monkeypatch.setenv("ENERGY_LLM_EXPLANATION", "false")
    monkeypatch.setenv("JEV_ENERGY_RANKING_MODE", "off")
    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    monkeypatch.setattr(paths, "REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setattr(household_store, "load_profile", lambda uid: None)
    monkeypatch.setattr(household_store, "save_profile", lambda *a: True)
    monkeypatch.setattr(household_store, "save_plan_variant", lambda *a, **kw: True)
    monkeypatch.setattr(delegation, "get_delegation_level", lambda uid, **kw: 1)
    monkeypatch.setattr(weekly.WeeklyEnergy, "exclusions", lambda *a: [])
    agent = GreenAgent.__new__(GreenAgent)
    agent.profile_manager = Manager({"basic_info": {"family_type": "3", "region": "北京"},
        "behavior_profile": {"home_energy_usage": {"appliances": ["空调", "电热水器", "冰箱", "洗衣机"],
        "monthly_electricity_bill": 250, "monthly_water_bill": 50, "uses_gas": False}}})
    agent._recent_conversation_history = lambda *a: []
    return agent


def test_complete_profile_only_generates_once_after_mining(energy_agent, monkeypatch):
    calls = []
    original = EnergyPlanner.generate_plan
    def generate(planner, profile):
        calls.append(profile.to_dict())
        return original(planner, profile)
    monkeypatch.setattr(EnergyPlanner, "generate_plan", generate)
    import llm
    monkeypatch.setattr(llm, "get_llm_client", lambda *a, **kw: pytest.fail("unnecessary explanatory LLM"))
    result = energy_agent._handle_energy_planning("fixture-user", "制定家庭节能方案", "fixture-session", None,
        profile_mining_meta={"written_to_graph": 3, "skipped": False}, llm_truly_available=True,
        final_report=True)
    assert len(calls) == 1
    assert energy_agent.profile_manager.reads == [True]
    assert result.personalization_info["llm_reasoner"] == {
        "llm_used": False, "llm_real": False, "mode": "evidence_summary", "reason": "optional_explanation_disabled"}
    assert len(result.personalization_info["energy_plan"]["actions"]) > 3
    assert len(result.recommendations) == 3
    assert len(result.message) < 1000
    assert "画像字段来源" not in result.message and "方案 ID" not in result.message
    assert "年度" in result.message and "尚未实测" in result.message
    report = Path(result.personalization_info["html_report_path"])
    assert report.is_file()
    contents = report.read_text(encoding="utf-8")
    for action in result.personalization_info["energy_plan"]["actions"]:
        assert action["id"] in contents
        assert action["source_ref"]
    assert result.personalization_info["html_report_url"] in result.message
    assert result.personalization_info["energy_performance"]["optional_explanation_enabled"] is False


def test_next_turn_reads_changed_preferences_without_stale_plan(energy_agent):
    first = energy_agent._handle_energy_planning("fixture-user", "帮我节能", "fixture-session", None)
    assert "ac_temp_up_1c" in {a["id"] for a in first.personalization_info["energy_plan"]["actions"]}
    usage = energy_agent.profile_manager.data["behavior_profile"]["home_energy_usage"]
    usage["priority"] = "comfort"
    usage["already_doing"] = ["washer_full_load"]
    second = energy_agent._handle_energy_planning("fixture-user", "更新节能方案", "fixture-session", None)
    second_ids = [a["id"] for a in second.personalization_info["energy_plan"]["actions"]]
    # D2: already_doing is hard-excluded from full plan; soft comfort keeps thermal-loss actions out of top-3
    assert "washer_full_load" not in second_ids
    assert not ({"ac_temp_up_1c", "water_bathing_shorter"} & set(second_ids[:3]))
    assert "保持舒适" in second.message
    assert first.personalization_info["energy_plan"]["id"] != second.personalization_info["energy_plan"]["id"]


def test_missing_profile_does_not_emit_fake_plan(energy_agent):
    energy_agent.profile_manager.data = {}
    result = energy_agent._handle_energy_planning("fixture-user", "帮我节能", "fixture-session", None)
    assert "家里几个人" in result.message and "主要设备" in result.message
    assert "energy_plan" not in result.personalization_info


def test_preview_still_does_not_write_profile(energy_agent, monkeypatch):
    from agent.energy import delegation, household_store
    monkeypatch.setattr(delegation, "get_delegation_level", lambda uid, **kw: 3)
    monkeypatch.setattr(household_store, "save_profile", lambda *a: pytest.fail("preview must not persist"))
    monkeypatch.setattr(household_store, "save_plan_variant", lambda *a, **kw: pytest.fail("preview must not persist"))
    before = deepcopy(energy_agent.profile_manager.data)
    result = energy_agent._handle_energy_planning("fixture-user", "保持舒适优先", "fixture-session", None)
    assert energy_agent.profile_manager.data == before
    assert "仅供预览" in result.message


def test_default_explanation_remains_guarded_and_bounded_output(energy_agent, monkeypatch):
    from agent.context_builder import ContextBuilder
    import llm
    monkeypatch.delenv("ENERGY_LLM_EXPLANATION", raising=False)
    monkeypatch.setattr(ContextBuilder, "build", lambda *a, **kw: SimpleNamespace(
        profile_section="家庭设备：冰箱", knowledge_section="已校验措施", schema_section="规则",
        render=lambda: "已校验规则", char_count=lambda: 80, meta={}))
    calls = []
    def chat(messages, **kwargs):
        calls.append(kwargs)
        return SimpleNamespace(content='{"explanation":"优先检查已有设备的设置，在保持舒适的同时减少不必要的运行。", "confidence":0.9, "follow_up_questions":[]}', error=None)
    users = []
    def get_client(user_id):
        users.append(user_id)
        return SimpleNamespace(chat=chat)
    monkeypatch.setattr(llm, "get_llm_client", get_client)
    result = energy_agent._handle_energy_planning("fixture-user", "帮我节能", "fixture-session", None,
                                                   llm_truly_available=True)
    assert users == ["fixture-user"]
    assert calls == [{"max_tokens": 500, "temperature": 0.2, "timeout": 18.0, "max_retries": 0}]
    assert result.personalization_info["llm_reasoner"]["llm_used"] is True
    assert "选择依据" in result.message


def test_qualitative_amount_is_not_displayed_as_zero():
    profile = HouseholdProfile.from_dict({"user_id": "fixture-user", "family_size": 2,
        "city": "beijing", "appliances": ["冰箱"], "monthly_electricity_bill": 100})
    plan = EnergyPlanner().generate_plan(profile)
    qualitative = next(a for a in plan.actions if a.estimate_kind == "qualitative")
    assert action_estimate(qualitative) == "收益待估算"
    message = "\n".join(chat_summary(profile, plan))
    assert "¥0" not in message
    assert "保证收益" in message


def test_quantified_carbon_displays_even_when_money_cannot_be_estimated():
    from agent.energy.models import EnergyAction
    action = EnergyAction('synthetic-kwh', 'electricity', '调整已有设备', '合成计算例',
        20, 0, 11.36, 1, '本周', 'physics:已知节电量 × 地区电力因子',
        estimate_period='year', estimate_kind='calculated',
        quantified_fields=['estimated_saving_kwh', 'estimated_saving_co2_kg'])
    text = action_estimate(action)
    assert '11.36 kgCO₂' in text and '年度估算' in text and '¥0' not in text


def test_reasoning_only_response_is_a_safe_visible_fallback(energy_agent, monkeypatch):
    from agent.context_builder import ContextBuilder
    import llm
    monkeypatch.delenv('ENERGY_LLM_EXPLANATION', raising=False)
    monkeypatch.setattr(ContextBuilder, 'build', lambda *a, **kw: SimpleNamespace(
        profile_section='合成家庭', knowledge_section='依据', schema_section='规则',
        render=lambda: '规则', char_count=lambda: 20, meta={}))
    client = SimpleNamespace(model='synthetic-reasoner', chat=lambda *a, **kw: SimpleNamespace(
        content=None, reasoning='PRIVATE REASONING MUST NOT DISPLAY', error=None,
        model='synthetic-reasoner', finish_reason='length'))
    monkeypatch.setattr(llm, 'get_llm_client', lambda **kw: client)
    result = energy_agent._handle_energy_planning('fixture-user', '帮我节能', 'fixture-session', None,
                                                  llm_truly_available=True)
    meta = result.personalization_info['llm_reasoner']
    assert not meta['llm_used'] and meta['error_code'] == 'MODEL_EMPTY_OUTPUT'
    assert '补充分析暂不可用' in result.message and 'PRIVATE REASONING' not in result.message


def test_real_model_content_is_not_classified_by_generic_greeting(energy_agent, monkeypatch):
    from agent.context_builder import ContextBuilder
    import llm
    monkeypatch.delenv('ENERGY_LLM_EXPLANATION', raising=False)
    monkeypatch.setattr(ContextBuilder, 'build', lambda *a, **kw: SimpleNamespace(
        profile_section='家庭设备', knowledge_section='依据', schema_section='规则',
        render=lambda: '规则', char_count=lambda: 20, meta={}))
    client = SimpleNamespace(model='synthetic-real', chat=lambda *a, **kw: SimpleNamespace(
        content='{"explanation":"作为绿色低碳助手，我会根据已有设备优先安排便于开始的检查。"}',
        error=None, model='synthetic-real'))
    monkeypatch.setattr(llm, 'get_llm_client', lambda **kw: client)
    result = energy_agent._handle_energy_planning('fixture-user', '帮我节能', 'fixture-session', None,
                                                  llm_truly_available=True)
    assert result.personalization_info['llm_reasoner']['llm_real']


def test_api_variants_reuse_guarded_base_plan(energy_agent, monkeypatch):
    from agent.energy import delegation
    from server.routers import energy
    monkeypatch.setattr(delegation, "get_delegation_level", lambda uid, **kw: 2)
    monkeypatch.setattr(energy, "_audit", lambda *a, **kw: None)
    calls = []
    original = EnergyPlanner.generate_plan
    def generate(planner, profile):
        calls.append(profile)
        return original(planner, profile)
    monkeypatch.setattr(EnergyPlanner, "generate_plan", generate)
    result = energy._generate_plan_impl(None, {"profile": {
        "family_size": 3, "city": "beijing", "appliances": ["空调", "冰箱"],
        "monthly_electricity_bill": 200}}, "fixture-user")
    assert len(calls) == 1
    assert result["ok"] and len(result["variants"]) == 3
    assert result["persisted"] is False
