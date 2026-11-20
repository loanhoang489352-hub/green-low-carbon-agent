"""Synthetic regressions derived from redacted 2026-10-15 observations."""
import json
import sqlite3
from types import SimpleNamespace

import pytest

from agent.core import GreenAgent
from agent.intent import IntentRecognizer
from agent.routing import DemandInterpreter, advance_state
from agent.energy.report_reply import resolve_report_reply


@pytest.fixture
def router(monkeypatch):
    monkeypatch.setenv('UNDERSTANDING_MODE', 'rules')
    monkeypatch.setenv('JEV_ROUTING_MODE', 'off')
    return DemandInterpreter(IntentRecognizer())


@pytest.mark.parametrize('text', ['定制家庭节能', '个性化定制家庭节能计划', '给我定制节电方案'])
def test_explicit_customization_never_asks_the_same_intent(router, text):
    demand = router.understand(text)
    assert (demand.domain, demand.act) == ('energy', 'plan')


def test_short_answer_selects_the_clarification_without_asking_again(router):
    state = {'last_decision': {'domain': 'energy', 'act': 'clarify', 'message': '家庭能耗'}}
    assert router.understand('方案', state).act == 'plan'


def intake_state():
    return {'active_domain': 'energy', 'expected_slot': None,
            'energy_intake': {'queue': ['shower_flow_lpm'], 'index': 0, 'collected': {}},
            'last_requests': {'energy': '定制家庭节能'}}


def test_cancel_clears_all_temporary_intake_and_resume_state(router):
    state = intake_state()
    state['intake_paused'] = True
    cancelled = advance_state(state, router.understand('取消', state), '取消')
    assert not cancelled.get('energy_intake') and not cancelled.get('intake_paused')
    assert not cancelled['active_domain'] and not cancelled['last_requests']
    assert router.understand('8升', cancelled).act != 'update'


def test_interrupt_does_not_consume_questionnaire_answer(router):
    state = intake_state()
    interrupted = router.understand('节水为什么能减碳', state)
    state = advance_state(state, interrupted, '节水为什么能减碳')
    assert state['intake_paused']
    assert router.understand('8升', state).act != 'update'
    resumed = router.understand('继续家庭节能', state)
    state = advance_state(state, resumed, '继续家庭节能')
    assert not state.get('intake_paused')
    assert router.understand('8升', state).act == 'update'


def test_questionnaire_does_not_swallow_unrelated_chat(router):
    assert router.understand('聊点别的，我今天好累', intake_state()).act != 'update'
    assert router.understand('不知道', intake_state()).act == 'update'


def test_explicit_new_plan_recomputes_questions_instead_of_consuming_old_slot(router):
    state = intake_state()
    demand = router.understand('重新定制家庭节能', state)
    state = advance_state(state, demand, demand.message)
    assert demand.act == 'plan' and 'energy_intake' not in state


def test_travel_switch_preserves_paused_energy_questionnaire(router):
    state = intake_state()
    travel = router.understand('从车站到公园怎么走', state)
    state = advance_state(state, travel, travel.message)
    assert state['energy_intake']['queue'] == ['shower_flow_lpm'] and state['intake_paused']
    resumed = router.understand('继续家庭节能', state)
    state = advance_state(state, resumed, resumed.message)
    assert state['energy_intake']['index'] == 0 and not state.get('intake_paused')


def test_classifier_resolves_current_account_each_time(monkeypatch):
    import llm
    from agent.routing.router import _fast_classifier
    clients = iter([object(), object()])
    monkeypatch.setattr(llm, 'get_llm_client', lambda: next(clients))
    assert _fast_classifier() is not _fast_classifier()


@pytest.fixture
def owned_plan(tmp_path, monkeypatch):
    from agent.energy import household_store as storage
    monkeypatch.setattr(storage, 'HOUSEHOLDS_DB', tmp_path / 'households.db')
    plan = {'id': 'plan-owned', 'user_id': 'alice', 'profile_snapshot': {'user_id': 'alice'},
            'actions': [], 'created_at': '2026-10-15', 'status': 'draft'}
    with sqlite3.connect(storage.HOUSEHOLDS_DB) as db:
        db.execute('CREATE TABLE household_plans (plan_id TEXT PRIMARY KEY,user_id TEXT,plan_json TEXT,status TEXT)')
        db.execute('CREATE TABLE household_profiles (user_id TEXT PRIMARY KEY,profile_json TEXT,delegation_level INTEGER,updated_at TEXT)')
        db.execute('INSERT INTO household_plans VALUES(?,?,?,?)',
                   ('plan-owned', 'alice', json.dumps(plan), 'draft'))
    yield storage
    from db.connection import close_all
    close_all()


def test_report_handoff_checks_canonical_owner_before_using_client_text(owned_plan):
    msg = '关于家庭节能方案 plan-owned\n问题：对本方案的反馈\n我的回答：省钱优先'
    own = resolve_report_reply('alice', msg)
    assert own['valid'] and own['answer'] == '省钱优先'
    assert GreenAgent.__new__(GreenAgent)._parse_household_hints(own['answer'])['priority'] == 'money'
    assert resolve_report_reply('bob', msg)['valid'] is False
    assert not owned_plan.load_owned_plan('bob', 'plan-owned')


def test_report_question_example_is_never_a_user_answer():
    own = resolve_report_reply('alice', '关于家庭节能方案 plan-owned\n问题：每月电费，例如500元\n我的回答：不知道',
        load_owned=lambda uid, pid: SimpleNamespace(actions=[]))
    assert own['answer'] == '不知道' and '500' not in own['answer']
    assert resolve_report_reply('alice', '你好') is None


def test_report_bare_answer_updates_only_question_field_not_example(owned_plan, tmp_path, monkeypatch):
    from agent.energy.report_reply import apply_report_answer
    from agent.energy import delegation
    from user_profile.user_profile import UserProfileManager
    monkeypatch.setattr(delegation, 'get_delegation_level', lambda _, **kw: 1)
    manager = UserProfileManager(tmp_path / 'profiles.db')
    manager.create_profile('alice'); manager.create_profile('bob')
    question = '花洒大概每分钟出多少升水？（例如 8升/分钟）'
    reply = resolve_report_reply('alice', f'关于家庭节能方案 plan-owned\n问题：{question}\n我的回答：6升')
    assert apply_report_answer(manager, 'alice', reply) == ['shower_flow_lpm']
    actual = manager.get_profile('alice')['behavior_profile']['home_energy_usage']
    assert actual['shower_flow_lpm'] == 6
    assert 'family_size' not in actual
    assert not manager.get_profile('bob')['behavior_profile'].get('home_energy_usage')
    reply['answer'] = '不知道'
    assert apply_report_answer(manager, 'alice', reply) == ['shower_flow_lpm']
    actual = manager.get_profile('alice')['behavior_profile']['home_energy_usage']
    assert actual['_intake']['shower_flow_lpm']['status'] == 'unknown'


def test_untrusted_report_json_owner_does_not_override_row(owned_plan):
    db = sqlite3.connect(owned_plan.HOUSEHOLDS_DB)
    raw = json.loads(db.execute('SELECT plan_json FROM household_plans').fetchone()[0])
    raw['user_id'] = 'bob'
    db.execute('UPDATE household_plans SET plan_json=?', (json.dumps(raw),)); db.commit(); db.close()
    assert owned_plan.load_owned_plan('bob', 'plan-owned') is None


def test_wiki_prompt_does_not_duplicate_the_retrieved_excerpt():
    from user_profile.wiki_context import wiki_prompt_message
    excerpt = '人工补充只作背景，不能覆盖确认资料'
    result = wiki_prompt_message({'revision': 'r', 'context': json.dumps({'pages': [{'excerpt': excerpt}]}),
        'sources': [{'page_id': 'manual.notes', 'title': '我的补充', 'kind': 'user_note', 'excerpt': excerpt}]})
    assert result['content'].count(excerpt) == 1


def test_real_chat_report_feedback_reaches_energy_in_a_new_session(tmp_path, monkeypatch, owned_plan):
    from agent.core import EnhancedAgentResponse
    from agent.routing import DialogueStateStore
    from memory.short_term import ShortTermMemory
    from user_profile.user_profile import UserProfileManager
    from agent.skills.profile_mining_skill import ProfileMiningSkill
    from user_profile import memory_bridge
    monkeypatch.setenv('UNDERSTANDING_MODE', 'rules')
    monkeypatch.setenv('LLM_MOCK', 'true')
    monkeypatch.setattr(ProfileMiningSkill, 'execute', lambda *a: SimpleNamespace(success=False))
    monkeypatch.setattr(memory_bridge, 'sync_profile_memory', lambda *a, **kw: None)
    agent = GreenAgent.__new__(GreenAgent)
    agent.profile_manager = UserProfileManager(tmp_path / 'profiles.db')
    agent.profile_manager.create_profile('alice')
    agent.short_term_memory = ShortTermMemory(tmp_path / 'short.db')
    agent.long_term_memory = SimpleNamespace()
    agent.active_conversations = {'new-c': SimpleNamespace(user_id='alice', last_domain='')}
    agent._manage_conversation = lambda *a, **kw: 'new-c'
    agent._dialogue_store = DialogueStateStore(tmp_path / 'state.db')
    agent.intent_recognizer = IntentRecognizer()
    agent.dynamic_updater = SimpleNamespace(analyze_message=lambda *a: {})
    agent._apply_dynamic_updates = lambda *a: {}
    calls = []
    def plan(uid, message, cid, intent, **kwargs):
        calls.append((uid, message, cid, kwargs))
        return EnhancedAgentResponse(message='已按省钱优先更新方案。', conversation_id=cid,
                                     intent='energy_planning', timestamp='2026-10-15')
    agent._handle_energy_planning = plan
    raw = '关于家庭节能方案 plan-owned\n问题：对本方案的反馈\n我的回答：省钱优先'
    response = agent.chat_enhanced('alice', raw, 'new-c')
    assert len(calls) == 1 and calls[0][0] == 'alice' and calls[0][2] == 'new-c'
    assert calls[0][3]['auto_intake'] is False
    assert '省钱优先' in calls[0][1] and response.intent == 'energy_planning'
    saved = agent.short_term_memory.get_conversation_history('new-c')
    assert [(m['role'], m['content']) for m in saved] == [('user', raw), ('assistant', response.message)]
    assert agent._dialogue_store.load('bob', 'new-c') == {}
