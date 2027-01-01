"""Household priority edits through the real chat router, stores and planner."""
from contextlib import closing
import socket
import sqlite3
from types import SimpleNamespace

import pytest

from agent.energy.delegation import set_delegation_level
from agent.energy.household_store import load_profile
from agent.energy.models import HouseholdProfile
from agent.energy.personalization import remember_confirmed
from agent.energy.task_state import priority_overlay
from tests.test_experience_chat_entry_20261028 import chat
from user_profile.domain_mining import extract_household_patch


UID = 'synthetic-a'
ASK = '请根据已有资料给出家庭节能建议'
# Same development expressions as thesis-dynamic-20261213/energy/extra-protocol.md.
CHOICES = {
    'money': ('节能建议省钱优先', '我更在意省钱', '咱就想月底少交点电费'),
    'comfort': ('节能建议保持舒适优先', '我更在意舒适', '家里人怕热，舒服点最要紧'),
    'easy': ('节能建议少折腾优先', '我更在意方便', '越不费事越好，太麻烦我坚持不了'),
}


@pytest.fixture
def agent(chat, monkeypatch):
    import paths
    from agent.energy import weekly
    monkeypatch.setattr(weekly, 'HOUSEHOLDS_DB', paths.HOUSEHOLDS_DB)
    # The shared route fixture creates a reduced table without draft metadata.
    with closing(sqlite3.connect(paths.HOUSEHOLDS_DB)) as db:
        columns = {row[1] for row in db.execute('PRAGMA table_info(household_plans)')}
        for column in ('variant_id', 'created_at'):
            if column not in columns:
                db.execute(f'ALTER TABLE household_plans ADD COLUMN {column} TEXT')
        db.commit()
    def offline(*args, **kwargs):
        pytest.fail('External connection attempted')
    monkeypatch.setattr(socket.socket, 'connect', offline)
    monkeypatch.setattr(socket.socket, 'connect_ex', offline)
    monkeypatch.setenv('ENERGY_LLM_EXPLANATION', 'false')
    monkeypatch.setenv('JEV_ENERGY_RANKING_MODE', 'off')
    monkeypatch.setenv('LIVE_SEARCH_ENABLED', 'false')
    # These controls can leave the planning domain. Only the generic prose
    # and external knowledge sources are stubbed, not intent, state or writes.
    chat[0].rag_enabled = False
    chat[0].recommendation_engine = SimpleNamespace(generate_recommendations=lambda *a, **kw: [])
    chat[0]._generate_personalized_response = lambda *a, **kw: {
        'message': '这是一个合成回答。', 'suggestions': [], 'cacheable': False}
    return chat[0]


def seed(agent, old, uid=UID):
    fields = dict(city='beijing', family_size=3, appliances=['洗衣机', '空调', '电热水器', '冰箱'],
                  monthly_electricity_bill=80, shower_minutes=8, shower_flow_lpm=9,
                  showers_per_person_week=5, water_price_per_m3=4, uses_gas=False, priority=old)
    profile = HouseholdProfile.from_dict(dict(user_id=uid, **fields))
    assert remember_confirmed(agent.profile_manager, uid, profile, fields)
    return agent.chat_enhanced(uid, ASK, start_new=True)


def current(agent, uid=UID):
    return agent.profile_manager.get_profile(uid, refresh=True)['behavior_profile']['home_energy_usage']['priority']


def actions(reply, goal, saved=True):
    info = reply.personalization_info
    plan = info['energy_plan']
    assert plan['profile_snapshot']['priority'] == goal
    assert info['plan_commit']['status'] == ('saved' if saved else 'not_requested')
    assert not info['llm_reasoner'].get('llm_used')
    ordered = [row['id'] for row in plan['actions']]
    assert all(row['source_ref'] for row in plan['actions'])
    assert [row['action_id'] for row in reply.recommendations] == ordered[:3]
    if goal == 'comfort':
        # Approved D2 (utility_v2): soft comfort preference keeps thermal-loss actions out of top-3
        # while keeping the full feasible pool visible (hard-exclusion preserved in rule_v1 arm).
        assert 'ac_temp_up_1c' not in ordered[:3]
    return ordered


@pytest.mark.parametrize('old,goal,phrase', [
    (old, goal, phrase) for goal, phrases in CHOICES.items()
    for old in CHOICES if old != goal for phrase in phrases
])
def test_priority_changes_plan_and_survives_new_chat(agent, old, goal, phrase):
    first = seed(agent, old)
    original = actions(first, old)
    cid = first.conversation_id
    edited = agent.chat_enhanced(UID, phrase, cid)
    revised = actions(edited, goal)
    assert revised[:3] != original[:3]
    assert current(agent) == load_profile(UID).priority == goal
    state = agent._dialogue_store.load(UID, cid)
    assert priority_overlay(state, user_id=UID, conversation_id=cid) == {'priority': goal}
    assert priority_overlay(state, user_id='synthetic-b', conversation_id=cid) == {}
    assert priority_overlay(state, user_id=UID, conversation_id='other') == {}
    later = agent.chat_enhanced(UID, ASK, start_new=True)
    assert later.conversation_id != cid
    assert actions(later, goal) == revised
    # A separate household with the same starting point chooses the UI shortcut.
    other = seed(agent, old, 'synthetic-b')
    control = agent.chat_enhanced('synthetic-b', CHOICES[goal][0], other.conversation_id)
    assert actions(control, goal) == revised


@pytest.mark.parametrize('text', [
    '如果我想省钱呢？', '朋友说他希望舒适优先', '请解释一下省钱优先是什么意思？',
])
def test_control_preserves_household(agent, text):
    first = seed(agent, 'easy')
    before = actions(first, 'easy')
    agent.chat_enhanced(UID, text, first.conversation_id)
    assert current(agent) == 'easy'
    assert actions(agent.chat_enhanced(UID, ASK, start_new=True), 'easy') == before


@pytest.mark.parametrize('text,goal', [
    ('我们家最在乎的是省电费', 'money'), ('我希望每月少付一点水电费。', 'money'),
    ('家里老人怕冷，舒适最重要！', 'comfort'), ('我更注重舒服', 'comfort'),
    ('咱们更看中省事', 'easy'), ('越省心越好', 'easy'),
])
def test_other_phrasings_need_household_context(text, goal):
    assert 'priority' not in extract_household_patch(text)
    assert extract_household_patch(text, energy_context=True).get('priority') == goal


@pytest.mark.parametrize('text', [
    '朋友说，越省心越好', '如果我更在意省钱呢？', '我更在意舒适吗？', '“我更在意方便”',
    '我不在意省钱', '我可能更在意舒适', '我更在意省钱，也更在意舒适', '我更在意舒适，出行选哪条路线',
    '以前我更在意省钱', '我更在意舒适，但只是这周', '临时，保持舒适优先', '省钱优先，就这次',
    '我更在意方便，先别记住', '我更在意方便，还是我更在意省钱？', '我更在意省钱和方便',
])
def test_no_confident_household_choice(text):
    assert 'priority' not in extract_household_patch(text)
    assert 'priority' not in extract_household_patch(text, energy_context=True)


def test_preview_keeps_priority_local(agent):
    first = seed(agent, 'money')
    assert set_delegation_level(UID, 3)
    edited = agent.chat_enhanced(UID, '家里老人怕冷，舒适最重要！', first.conversation_id)
    actions(edited, 'comfort', saved=False)
    assert current(agent) == 'money'
    assert actions(agent.chat_enhanced(UID, ASK, start_new=True), 'money', saved=False) == actions(first, 'money')


@pytest.mark.parametrize('old,goal,phrase', [
    ('money', 'comfort', '就这次，保持舒适优先'),
    ('comfort', 'money', '省钱优先，仅限本轮'),
])
def test_explicit_one_turn_scope_expires_without_overwriting_task(agent, old, goal, phrase):
    first = seed(agent, old)
    cid = first.conversation_id
    intended = agent.chat_enhanced(UID, CHOICES[old][0], cid)
    before = actions(intended, old)
    edited = agent.chat_enhanced(UID, phrase, cid)
    assert actions(edited, goal)[:3] != before[:3]
    assert '只在这份方案' in edited.message
    app = edited.personalization_info['energy_plan']['constraint_application']
    assert app['provenance']['priority_source'] == 'temporary_overlay'
    state = agent._dialogue_store.load(UID, cid)
    assert priority_overlay(state, user_id=UID, conversation_id=cid) == {'priority': old}
    assert current(agent) == load_profile(UID).priority == old
    assert actions(agent.chat_enhanced(UID, ASK, cid), old) == before
    assert actions(agent.chat_enhanced(UID, ASK, start_new=True), old) == before


@pytest.mark.parametrize('text', [
    '如果这次省钱优先呢？', '朋友说这次舒适优先', '这次省钱优先和少折腾优先',
    '今天先别做决定', '“就这次，舒适优先”', '这周舒适优先', '这次出行省钱优先',
])
def test_no_one_turn_guess(text):
    from user_profile.conversation_facts import one_turn_priority
    assert one_turn_priority(text) is None
