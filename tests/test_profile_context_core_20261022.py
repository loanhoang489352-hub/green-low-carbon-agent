"""Incident regressions using synthetic profiles, real SQLite and controlled models."""
import json
import sqlite3
from types import SimpleNamespace

import pytest

from agent.core import GreenAgent, EnhancedAgentResponse
from agent.trace import Trace
from agent.profile_commit import commit_receipt
from agent.energy import household_store as hs
from agent.energy.personalization import resolve_profile
from agent.energy.intake import parse_intake_patch
from agent.routing.task_context import bind_task_owners
from user_profile.user_profile import UserProfileManager


@pytest.fixture
def agent(tmp_path, monkeypatch):
    from agent.energy import delegation
    from agent.energy.weekly import WeeklyEnergy
    monkeypatch.setattr(WeeklyEnergy, 'exclusions', lambda self, uid: [])
    monkeypatch.setattr(hs, 'HOUSEHOLDS_DB', tmp_path / 'households.db')
    monkeypatch.setattr(delegation, 'get_delegation_level', lambda uid, **kw: 1)
    with sqlite3.connect(hs.HOUSEHOLDS_DB) as db:
        db.execute('CREATE TABLE household_profiles(user_id TEXT PRIMARY KEY,profile_json TEXT,delegation_level INTEGER,updated_at TEXT)')
        db.execute('CREATE TABLE household_plans(plan_id TEXT PRIMARY KEY,user_id TEXT,plan_json TEXT,status TEXT)')
    result = GreenAgent.__new__(GreenAgent)
    result.profile_manager = UserProfileManager(tmp_path / 'profiles.db')
    result.profile_manager.create_profile('synthetic')
    result.use_llm = False
    result._recent_conversation_history = lambda cid: []
    yield result
    from db.connection import close_all
    close_all()


def state(queue):
    result = {'energy_intake': {'queue': list(queue), 'index': 0, 'collected': {}},
              'task_envelopes': {'energy': {'goal': '只要节电建议，保持舒适，不买新设备，最多三条',
                  'status': 'active', 'version': 1, 'task_id': 'synthetic-task', 'updates': []}}}
    return bind_task_owners(result, 'synthetic', 'chat-a')


def usage(agent):
    return agent.profile_manager.get_profile('synthetic', refresh=True)['behavior_profile']['home_energy_usage']


def test_one_reply_saves_multiple_fields_and_only_asks_missing(agent):
    data = state(['monthly_electricity_bill', 'home_size_sqm', 'shower_flow_lpm'])
    trace = Trace()
    reply = agent._handle_energy_intake_answer('synthetic', '我家面积92平，花洒每分钟8升',
        'chat-a', data, None, trace)
    assert usage(agent)['home_size_sqm'] == 92
    assert usage(agent)['shower_flow_lpm'] == 8
    assert data['energy_intake']['queue'] == ['monthly_electricity_bill']
    assert '电费' in reply.message and '没听清' not in reply.message
    assert set(commit_receipt(trace)['updated_fields']) >= {'home_size_sqm', 'shower_flow_lpm'}


def test_full_reply_restores_original_goal_and_never_remines_it(agent):
    data = state(['monthly_electricity_bill', 'home_size_sqm'])
    calls = []
    agent._handle_energy_planning = lambda *a, **kw: calls.append((a, kw)) or EnhancedAgentResponse('done', 'chat-a', 'energy_planning')
    agent._handle_energy_intake_answer('synthetic', '我家每月电费大概218元，面积92平',
        'chat-a', data, None, Trace())
    assert 'energy_intake' not in data
    assert '保持舒适' in calls[0][0][1] and '最多三条' in calls[0][0][1]
    assert calls[0][1]['apply_message_hints'] is False
    assert usage(agent)['_evidence']['monthly_electricity_bill']['status'] == 'estimated'


def test_commit_failure_does_not_advance_question_or_claim_saved(agent, monkeypatch):
    from agent.energy import personalization
    monkeypatch.setattr(personalization, 'remember_confirmed', lambda *a, **kw: False)
    data = state(['monthly_electricity_bill', 'home_size_sqm'])
    trace = Trace()
    reply = agent._handle_energy_intake_answer('synthetic', '218元', 'chat-a', data, None, trace)
    assert data['energy_intake']['index'] == 0
    assert not data['energy_intake']['collected']
    assert '未能保存' in reply.message
    assert commit_receipt(trace)['status'] == 'failed'
    assert hs.load_profile('synthetic') is None


@pytest.mark.parametrize('text', ['朋友家面积92平', '假如我家面积92平', '我家去年电费218元', '电费每年218元',
    '假如我家三口人，面积92平', '朋友家三口人，面积92平', '电费不是218元', '电费至少218元'])
def test_intake_never_invents_household_measurement(text):
    assert not parse_intake_patch(text, 'monthly_electricity_bill')


def test_unknown_skips_persistently_and_other_fields_still_save(agent):
    data = state(['monthly_electricity_bill', 'home_size_sqm'])
    reply = agent._handle_energy_intake_answer('synthetic', '电费不知道，面积92平', 'chat-a', data, None, Trace())
    assert usage(agent)['home_size_sqm'] == 92
    assert usage(agent)['_intake']['monthly_electricity_bill']['status'] == 'unknown'
    assert 'energy_intake' not in data


def test_stale_queue_filters_facts_saved_at_chat_entry(agent):
    from user_profile.conversation_facts import apply_explicit_profile_updates
    apply_explicit_profile_updates(agent.profile_manager, 'synthetic', '我家面积92平')
    data = state(['home_size_sqm', 'shower_flow_lpm'])
    reply = agent._next_intake_response('synthetic', 'chat-a', data, data['energy_intake']['queue'], 0, {}, None, Trace(), False)
    assert data['energy_intake']['queue'] == ['shower_flow_lpm']
    assert '花洒' in reply.message


def test_plan_precedes_optional_precision_questions(agent, monkeypatch, tmp_path):
    from user_profile.conversation_facts import apply_explicit_profile_updates
    from agent.energy import planner
    monkeypatch.setenv('ENERGY_LLM_EXPLANATION', 'false')
    monkeypatch.setattr(planner.EnergyPlanner, '__init__', lambda self: setattr(self, 'ranking_transport', None))
    apply_explicit_profile_updates(agent.profile_manager, 'synthetic', '我家3人，有冰箱和洗衣机，每月电费218元')
    reply = agent._handle_energy_planning('synthetic', '请给节能建议', 'chat-a', None, auto_intake=True)
    assert reply.message and reply.personalization_info.get('energy_plan')
    assert not reply.personalization_info.get('should_intake')
    assert '补充精算信息' in reply.message
    assert '1/8' not in reply.message


def test_missing_bill_allows_advice_without_made_up_saving(agent, monkeypatch):
    from agent.energy import planner
    monkeypatch.setattr(planner.EnergyPlanner, '__init__', lambda self: None)
    reply = agent._handle_energy_planning('synthetic', '我家3人，有冰箱和洗衣机', 'chat-a', None, auto_intake=True)
    assert '先按已知设备' in reply.message and '冰箱' in reply.message
    assert '个人节省数字' in reply.message
    assert not reply.personalization_info.get('should_intake')


def test_multiday_itinerary_never_invokes_location_route_tool(agent, monkeypatch):
    import agent.core as core
    monkeypatch.setattr(core, '_get_module', lambda _: pytest.fail('itinerary called navigation tool'))
    reply = agent._handle_travel_planning('synthetic', '从武汉，坐高铁到长沙南站，到达长沙后，推荐三日游路线。', 'chat-a', None)
    assert reply.tool_result['request_kind'] == 'itinerary'
    assert '长沙' in reply.message and '3天' in reply.message
    assert '当前位置' not in reply.message


def test_home_is_not_current_location_even_with_browser_coordinates(agent, monkeypatch):
    import agent.core as core
    monkeypatch.setattr(core, '_get_module', lambda _: pytest.fail('home should need address first'))
    reply = agent._handle_travel_planning('synthetic', '从家到公司怎么走', 'chat-a', None,
        user_location={'lat': 1, 'lng': 2})
    assert reply.tool_result['missing_fields'] == ['origin']
    assert '出发地点' in reply.message


def test_typed_appliance_aliases_respect_negative_gas_ownership():
    profile, _ = resolve_profile('synthetic', {'behavior_profile': {'home_energy_usage': {
        'appliances': ['gas_water_heater', 'dishwasher', 'fridge'], 'uses_gas': False}}})
    assert profile.appliances == ['洗碗机', '冰箱']


def test_profile_summary_exposes_unknown_and_skipped_separately(agent):
    from agent.energy.personalization import profile_read_summary
    data = state(['shower_flow_lpm', 'water_price_per_m3'])
    agent._handle_energy_planning = lambda *a, **kw: EnhancedAgentResponse('done', 'chat-a', 'energy_planning')
    agent._handle_energy_intake_answer('synthetic', '不知道', 'chat-a', data, None, Trace())
    agent._handle_energy_intake_answer('synthetic', '够了', 'chat-a', data, None, Trace())
    fields = profile_read_summary('synthetic', agent.profile_manager.get_profile('synthetic', refresh=True))['fields']
    actual = {item['name']: item for item in fields}
    assert actual['shower_flow_lpm']['status'] == 'unknown'
    assert actual['water_price_per_m3']['status'] == 'skipped'
    assert actual['shower_flow_lpm']['value'] is None


def prepare_chat(agent, monkeypatch, tmp_path):
    from agent.intent import IntentRecognizer
    from agent.routing import DialogueStateStore
    from memory.short_term import ShortTermMemory
    from agent.skills.profile_mining_skill import ProfileMiningSkill
    from user_profile import memory_bridge
    monkeypatch.setenv('UNDERSTANDING_MODE', 'rules')
    monkeypatch.setenv('JEV_ROUTING_MODE', 'off')
    monkeypatch.setenv('ENERGY_EXPLANATION', 'false')
    monkeypatch.setattr(ProfileMiningSkill, 'execute', lambda *a: SimpleNamespace(success=False))
    monkeypatch.setattr(memory_bridge, 'sync_profile_memory', lambda *a, **kw: None)
    agent.short_term_memory = ShortTermMemory(tmp_path / 'short.db')
    agent.long_term_memory = SimpleNamespace()
    agent.active_conversations = {'chat-a': SimpleNamespace(user_id='synthetic', last_domain='', last_updated='')}
    agent._manage_conversation = lambda *a, **kw: 'chat-a'
    agent._dialogue_store = DialogueStateStore(tmp_path / 'state.db')
    agent.intent_recognizer = IntentRecognizer()
    agent.dynamic_updater = SimpleNamespace(analyze_message=lambda *a: {})
    agent._apply_dynamic_updates = lambda *a: {}
    agent.use_langgraph = False
    # Restore the real history reader for the public chat entry point.
    del agent._recent_conversation_history


def test_real_chat_sequence_commits_and_restores_task(agent, monkeypatch, tmp_path):
    prepare_chat(agent, monkeypatch, tmp_path)
    goal = '我家3人，有冰箱和洗衣机，定制家庭节能，最多三条，不买新设备'
    first = agent.chat_enhanced('synthetic', goal, 'chat-a')
    assert '先按已知设备' in first.message
    assert first.personalization_info['profile_commit']['status'] == 'saved'
    second = agent.chat_enhanced('synthetic', '补充精算信息', 'chat-a')
    assert second.personalization_info['energy_intake_active']
    assert second.personalization_info['profile_commit']['status'] == 'unchanged'
    third = agent.chat_enhanced('synthetic', '每月电费大概218元，面积92平', 'chat-a')
    assert third.personalization_info['profile_commit']['status'] == 'saved'
    pending = agent._dialogue_store.load('synthetic', 'chat-a')['energy_intake']['queue']
    assert 'monthly_electricity_bill' not in pending and 'home_size_sqm' not in pending
    final = agent.chat_enhanced('synthetic', '够了', 'chat-a')
    restored = agent._dialogue_store.load('synthetic', 'chat-a')
    assert 'energy_intake' not in restored
    assert restored['task_envelopes']['energy']['goal'] == goal
    assert len(agent.short_term_memory.get_conversation_history('chat-a')) == 8
    assert final.personalization_info['profile_commit']['status'] == 'saved'


def test_preview_entry_and_intake_never_persist_personal_facts(agent, monkeypatch, tmp_path):
    from agent.energy import delegation
    prepare_chat(agent, monkeypatch, tmp_path)
    monkeypatch.setattr(delegation, 'get_delegation_level', lambda uid, **kw: 3)
    before = agent.profile_manager.get_profile('synthetic', refresh=True)
    first = agent.chat_enhanced('synthetic', '我家3人，有冰箱和洗衣机，定制家庭节能', 'chat-a')
    assert '冰箱' in first.message and '先按已知设备' in first.message
    assert first.personalization_info['profile_commit']['mode'] == 'preview'
    agent.chat_enhanced('synthetic', '补充精算信息', 'chat-a')
    pending = agent._dialogue_store.load('synthetic', 'chat-a')['energy_intake']['queue']
    assert 'family_size' not in pending and 'appliances' not in pending
    agent.chat_enhanced('synthetic', '218元', 'chat-a')
    last = agent.chat_enhanced('synthetic', '够了', 'chat-a')
    assert last.personalization_info['energy_plan']['profile_snapshot']['monthly_electricity_bill'] == 218
    assert agent.profile_manager.get_profile('synthetic', refresh=True) == before
    assert hs.load_profile('synthetic') is None
