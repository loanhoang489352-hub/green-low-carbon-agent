"""Synthetic entry-point regressions for the two supported user journeys."""
from types import SimpleNamespace

import pytest

from agent.core import GreenAgent, EnhancedAgentResponse
from agent.tools.base import ToolResult


@pytest.mark.parametrize('message,expected_city', [
    ('在长沙，从长沙南站到橘子洲坐公交', '长沙'),
    ('在长沙市内，从长沙南站到橘子洲怎么走', '长沙'),
    ('从西单到国贸坐公交', '北京'),
])
def test_navigation_handler_keeps_this_turn_city_over_current_gps(monkeypatch, message, expected_city):
    import agent.core as core
    captured = {}
    location = {'city': '北京', 'source': 'browser', 'lat': 39.9, 'lng': 116.4}

    class Tool:
        def execute(self, **kwargs):
            captured.update(kwargs)
            return ToolResult(False, data={'code': 'MODE_ROUTE_UNAVAILABLE'}, error='合成：暂无路线')

    monkeypatch.setattr(core, '_get_module', lambda name: Tool if name == 'tools' else None)
    agent = GreenAgent.__new__(GreenAgent)
    result = agent._handle_travel_planning('synthetic', message, 'synthetic-chat', None,
                                         user_city='北京', user_location=location)
    assert captured['city'] == expected_city
    assert captured['user_id'] == 'synthetic'
    assert captured['location'] == location
    assert result.tool_result['routes'] == []
    assert result.tool_result['provider_code'] == 'MODE_ROUTE_UNAVAILABLE'
    assert result.tool_result['error_category'] == 'mode_unavailable'
    assert result.personalization_info['domain_execution']['validation']['status'] == 'partial'
    assert '没有取得可核验的路线' in result.message
    assert '合成：暂无路线' not in result.message


def test_unexpected_route_error_is_actionable_without_provider_exception(monkeypatch):
    import agent.core as core

    class Tool:
        def execute(self, **kwargs):
            raise RuntimeError('https://provider.invalid?key=synthetic-private-value')

    monkeypatch.setattr(core, '_get_module', lambda name: Tool)
    agent = GreenAgent.__new__(GreenAgent)
    result = agent._handle_travel_planning('synthetic', '从西单到国贸怎么走', 'synthetic-chat', None)
    assert 'synthetic-private-value' not in result.message
    assert 'RuntimeError' not in result.message
    assert '稍后重试' in result.message
    assert result.tool_result['routes'] == []
    assert result.tool_result['error_category'] == 'unavailable'


@pytest.mark.parametrize('message', [
    '长沙2日游路线推荐',
    '从北京南出发，坐高铁到长沙南站，到达长沙后，推荐2日游路线。',
])
def test_destination_itinerary_does_not_require_gps_at_handler(monkeypatch, message):
    import agent.core as core
    monkeypatch.setattr(core, '_get_module', lambda name: pytest.fail('itinerary invoked navigation'))
    agent = GreenAgent.__new__(GreenAgent)
    result = agent._handle_travel_planning('synthetic', message, 'synthetic-chat', None, user_city='北京')
    assert '长沙' in result.message and '2天' in result.message
    assert result.tool_result['request_kind'] == 'itinerary'
    assert '当前位置' not in result.message
    assert '尚未核验' in result.message


@pytest.fixture
def chat_agent(tmp_path, monkeypatch):
    import sqlite3
    from agent.energy import household_store as hs, delegation
    from agent.intent import IntentRecognizer
    from agent.routing import DialogueStateStore
    from agent.routing.demand import Demand
    from agent.routing.router import Router
    from agent.routing.task_context import bind_task_owners
    from agent.skills.profile_mining_skill import ProfileMiningSkill
    from memory.short_term import ShortTermMemory
    from user_profile.user_profile import UserProfileManager
    from user_profile import memory_bridge
    monkeypatch.setenv('UNDERSTANDING_MODE', 'rules')
    monkeypatch.setenv('JEV_ROUTING_MODE', 'off')
    monkeypatch.setattr(hs, 'HOUSEHOLDS_DB', tmp_path / 'households.db')
    monkeypatch.setattr(delegation, 'get_delegation_level', lambda *a, **kw: 1)
    with sqlite3.connect(hs.HOUSEHOLDS_DB) as db:
        db.execute('CREATE TABLE household_profiles(user_id TEXT PRIMARY KEY,profile_json TEXT,delegation_level INTEGER,updated_at TEXT)')
        db.execute('CREATE TABLE household_plans(plan_id TEXT PRIMARY KEY,user_id TEXT,plan_json TEXT,status TEXT)')
    monkeypatch.setattr(ProfileMiningSkill, 'execute', lambda *a: SimpleNamespace(success=False))
    monkeypatch.setattr(memory_bridge, 'sync_profile_memory', lambda *a, **kw: None)
    # The correction must be deterministic even if a classifier would ask
    # an irrelevant question. SQLite, ownership, receipts and chat are real.
    monkeypatch.setattr(Router, 'understand', lambda *a, **kw: Demand(
        domain='general', act='clarify', question='合成分类器未承接此信息', message='每吨二元八'))
    result = GreenAgent.__new__(GreenAgent)
    result.profile_manager = UserProfileManager(tmp_path / 'profiles.db')
    result.profile_manager.create_profile('synthetic')
    result.profile_manager.update_profile('synthetic', {'behavior_profile': {'home_energy_usage': {
        'family_size': 3, 'appliances': ['冰箱'], 'water_price_per_m3': 3.6}}})
    result.short_term_memory = ShortTermMemory(tmp_path / 'short.db')
    result.long_term_memory = SimpleNamespace()
    result.active_conversations = {cid: SimpleNamespace(user_id='synthetic', last_domain='', last_updated='')
                                   for cid in ('chat-a', 'chat-b')}
    result._manage_conversation = lambda uid, cid, **kw: cid or 'chat-a'
    result._dialogue_store = DialogueStateStore(tmp_path / 'state.db')
    result._dialogue_store.save('synthetic', 'chat-a', bind_task_owners({
        'active_domain': 'energy', 'task_envelopes': {'energy': {'task_id': 'synthetic-task',
        'domain': 'energy', 'goal': '只要家庭节电建议，保持舒适，不买新设备', 'status': 'active',
        'version': 1, 'updates': []}}}, 'synthetic', 'chat-a'))
    result.intent_recognizer = IntentRecognizer()
    result.dynamic_updater = SimpleNamespace(analyze_message=lambda *a: {})
    result._apply_dynamic_updates = lambda *a: {}
    result.use_llm = False
    result.use_langgraph = False
    result.plan_calls = []

    def plan(uid, message, cid, intent, **kwargs):
        fresh = result.profile_manager.get_profile(uid, refresh=True)
        result.plan_calls.append((message, fresh, kwargs))
        return EnhancedAgentResponse('合成更新方案', cid, 'energy_planning')

    result._handle_energy_planning = plan
    yield result
    from db.connection import close_all
    close_all()


@pytest.mark.parametrize('preview', [False, True])
def test_chat_after_intake_accepts_explicit_unit_correction_without_remine(chat_agent, monkeypatch, preview):
    from agent.energy import delegation
    monkeypatch.setattr(delegation, 'get_delegation_level', lambda *a, **kw: 3 if preview else 1)
    result = chat_agent.chat_enhanced('synthetic', '每吨二元八', 'chat-a')
    profile = chat_agent.profile_manager.get_profile('synthetic', refresh=True)
    usage = profile['behavior_profile']['home_energy_usage']
    assert usage['water_price_per_m3'] == (3.6 if preview else 2.8)
    receipt = result.personalization_info['profile_commit']
    assert receipt['mode'] == ('preview' if preview else 'persistent')
    assert receipt['status'] == ('unchanged' if preview else 'saved')
    assert chat_agent.plan_calls
    text, fresh, kwargs = chat_agent.plan_calls[0]
    assert '不买新设备' in text and kwargs['apply_message_hints'] is False
    if preview:
        assert kwargs['profile_overlay']['water_price_per_m3'] == 2.8
    else:
        assert fresh['behavior_profile']['home_energy_usage']['water_price_per_m3'] == 2.8
        assert usage['_evidence']['water_price_per_m3']['period'] == 'per_m3'
    assert chat_agent.short_term_memory.get_conversation_history('chat-a')[0]['content'] == '每吨二元八'


def test_chat_unit_correction_commit_failure_preserves_old_value(chat_agent, monkeypatch):
    from agent.energy import personalization
    monkeypatch.setattr(personalization, 'remember_confirmed', lambda *a, **kw: False)
    result = chat_agent.chat_enhanced('synthetic', '每吨二元八', 'chat-a')
    assert result.personalization_info['profile_commit']['status'] == 'failed'
    assert '未能保存' in result.message or '未保存成功' in result.message
    profile = chat_agent.profile_manager.get_profile('synthetic', refresh=True)
    assert profile['behavior_profile']['home_energy_usage']['water_price_per_m3'] == 3.6
    assert not chat_agent.plan_calls


@pytest.mark.parametrize('scope', ['new-chat', 'cancelled', 'travel'])
def test_bare_unit_correction_does_not_write_outside_current_energy(chat_agent, scope):
    cid = 'chat-b' if scope == 'new-chat' else 'chat-a'
    if scope != 'new-chat':
        state = chat_agent._dialogue_store.load('synthetic', cid)
        if scope == 'cancelled':
            state['task_envelopes']['energy']['status'] = 'cancelled'
        else:
            state['active_domain'] = 'travel'
        chat_agent._dialogue_store.save('synthetic', cid, state)
    result = chat_agent.chat_enhanced('synthetic', '每吨二元八', cid)
    profile = chat_agent.profile_manager.get_profile('synthetic', refresh=True)
    assert profile['behavior_profile']['home_energy_usage']['water_price_per_m3'] == 3.6
    assert result.personalization_info['profile_commit']['status'] == 'unchanged'
    assert not chat_agent.plan_calls


def test_derived_memory_failure_cannot_undo_confirmed_profile_receipt(chat_agent, monkeypatch):
    from user_profile import memory_bridge

    def fail_projection(*a, **kw):
        raise RuntimeError('synthetic derived memory failure')

    monkeypatch.setattr(memory_bridge, 'sync_profile_memory', fail_projection)
    result = chat_agent.chat_enhanced('synthetic', '我家每月电费二百三十元', 'chat-a')
    profile = chat_agent.profile_manager.get_profile('synthetic', refresh=True)
    assert profile['behavior_profile']['home_energy_usage']['monthly_electricity_bill'] == 230
    assert result.personalization_info['profile_commit']['status'] == 'saved'
    assert '未保存成功' not in result.message


def test_same_turn_explicit_price_is_not_committed_twice(chat_agent, monkeypatch):
    from agent.energy import personalization
    monkeypatch.setattr(personalization, 'remember_confirmed', lambda *a, **kw: pytest.fail('duplicate price commit'))
    result = chat_agent.chat_enhanced('synthetic', '我家水价每吨二元八', 'chat-a')
    assert result.personalization_info['profile_commit']['status'] == 'saved'
    assert chat_agent.profile_manager.get_profile('synthetic', refresh=True)[
        'behavior_profile']['home_energy_usage']['water_price_per_m3'] == 2.8


def test_partial_profile_commit_retains_successful_fields_in_receipt(chat_agent, monkeypatch):
    from agent.energy import personalization
    monkeypatch.setattr(personalization, 'remember_confirmed', lambda *a, **kw: False)
    result = chat_agent.chat_enhanced('synthetic', '我今年28岁，水价每吨二元八', 'chat-a')
    receipt = result.personalization_info['profile_commit']
    assert receipt['status'] == 'failed' and receipt['partial'] is True
    assert 'age_group' in receipt['updated_fields']
    profile = chat_agent.profile_manager.get_profile('synthetic', refresh=True)
    assert profile['basic_info']['age_group'] == '26-35'
    assert profile['behavior_profile']['home_energy_usage']['water_price_per_m3'] == 3.6


def test_postcommit_context_metadata_failure_keeps_actual_saved_status(chat_agent, monkeypatch):
    from user_profile import domains
    monkeypatch.setattr(domains, 'profile_memory_context', lambda *a, **kw: (_ for _ in ()).throw(RuntimeError('synthetic projection')))
    result = chat_agent.chat_enhanced('synthetic', '每吨二元八', 'chat-a')
    assert result.personalization_info['profile_commit']['status'] == 'saved'
    assert chat_agent.profile_manager.get_profile('synthetic', refresh=True)[
        'behavior_profile']['home_energy_usage']['water_price_per_m3'] == 2.8
