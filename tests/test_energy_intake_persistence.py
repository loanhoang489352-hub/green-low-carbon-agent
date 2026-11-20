"""Real SQLite regression for shower answers and cross-session question state."""
import json
import sqlite3
from copy import deepcopy

import pytest

from agent.core import GreenAgent
from agent.energy import household_store
from agent.energy.intake import compute_intake_queue
from agent.energy.personalization import resolve_profile, remember_confirmed
from agent.trace import Trace
from user_profile.user_profile import UserProfileManager


@pytest.fixture
def agent(tmp_path, monkeypatch):
    from agent.energy import delegation
    monkeypatch.setattr(household_store, 'HOUSEHOLDS_DB', tmp_path / 'households.db')
    monkeypatch.setattr(delegation, 'get_delegation_level', lambda uid, **kw: 1)
    with sqlite3.connect(tmp_path / 'households.db') as db:
        db.execute('CREATE TABLE household_profiles (user_id TEXT PRIMARY KEY, profile_json TEXT, delegation_level INTEGER, updated_at TEXT)')
    agent = GreenAgent.__new__(GreenAgent)
    agent.profile_manager = UserProfileManager(tmp_path / 'profiles.db')
    agent.profile_manager.create_profile('alice')
    agent.profile_manager.create_profile('bob')
    # Stop at plan generation: assertions inspect real persisted facts/state.
    agent._handle_energy_planning = lambda *args, **kwargs: {'generated': True}
    yield agent
    from db.connection import close_all
    close_all()


def answer(agent, text, fields=('shower_flow_lpm',), uid='alice'):
    state = {'energy_intake': {'queue': list(fields), 'index': 0, 'collected': {}}}
    agent._handle_energy_intake_answer(uid, text, 'test-session', state, None, Trace())
    return state


def reloaded(agent, uid='alice', stored=True):
    manager = UserProfileManager(agent.profile_manager.db_path)
    current = manager.get_profile(uid, refresh=True)
    return resolve_profile(uid, current, household_store.load_profile(uid) if stored else None)[0]


def test_numeric_shower_answer_survives_reload_and_new_session(agent):
    answer(agent, '8升/分钟')
    fresh = reloaded(agent)
    assert fresh.shower_flow_lpm == 8
    assert household_store.load_profile('alice').shower_flow_lpm == 8
    assert 'shower_flow_lpm' not in compute_intake_queue(fresh)
    assert fresh.intake_answers['shower_flow_lpm']['status'] == 'answered'
    assert reloaded(agent, 'bob').shower_flow_lpm is None
    with sqlite3.connect(agent.profile_manager.db_path) as db:
        evidence = db.execute('SELECT value_json,status FROM profile_fact_evidence WHERE user_id=? AND field=? ORDER BY version DESC LIMIT 1', ('alice','shower_flow_lpm')).fetchone()
    assert json.loads(evidence[0]) == 8 and evidence[1] == 'confirmed'


@pytest.mark.parametrize('text,status', [('不知道','unknown'), ('跳过','skipped'), ('够了','skipped')])
def test_declined_question_survives_without_household_snapshot(agent, text, status):
    answer(agent, text)
    fresh = reloaded(agent, stored=False)
    assert fresh.shower_flow_lpm is None
    assert fresh.intake_answers['shower_flow_lpm']['status'] == status
    assert 'shower_flow_lpm' not in compute_intake_queue(fresh)
    assert 'shower_flow_lpm' in compute_intake_queue(reloaded(agent, 'bob'))


def test_skip_remaining_questions_keeps_values_missing_and_allows_later_answer(agent):
    answer(agent, '直接给方案', fields=('shower_flow_lpm','water_price_per_m3'))
    fresh = reloaded(agent)
    assert fresh.shower_flow_lpm is None and fresh.water_price_per_m3 is None
    assert not {'shower_flow_lpm','water_price_per_m3'} & set(compute_intake_queue(fresh))
    answer(agent, '9升/分钟')
    fresh = reloaded(agent)
    assert fresh.shower_flow_lpm == 9
    assert fresh.intake_answers['shower_flow_lpm']['status'] == 'answered'
    assert 'shower_flow_lpm' not in fresh.declined_intake_fields


def test_freeform_flow_correction_parses_but_question_does_not(agent):
    assert agent._parse_household_hints('我家花洒流量是8升/分钟')['shower_flow_lpm'] == 8
    assert 'shower_flow_lpm' not in agent._parse_household_hints('花洒流量应该是8升吗？')
    assert 'shower_flow_lpm' not in agent._parse_household_hints('假如我家花洒8升/分钟')


def test_preview_intake_does_not_persist(agent, monkeypatch):
    from agent.energy import delegation
    def raw():
        with sqlite3.connect(agent.profile_manager.db_path) as db:
            return db.execute('SELECT profile_data FROM user_profiles WHERE user_id=?', ('alice',)).fetchone()[0]
    before = raw()
    monkeypatch.setattr(delegation, 'get_delegation_level', lambda uid, **kw: 3)
    answer(agent, '8升/分钟')
    answer(agent, '跳过')
    assert raw() == before
    assert household_store.load_profile('alice') is None


def test_confirmed_recovery_can_keep_original_observation_time(agent):
    current = agent.profile_manager.get_profile('alice', refresh=True)
    profile, _ = resolve_profile('alice', current)
    profile.shower_flow_lpm = 8
    observed = '2026-10-13T08:00:00+08:00'
    assert remember_confirmed(agent.profile_manager, 'alice', profile, {'shower_flow_lpm': 8},
                              source='chat_explicit', observed_at=observed)
    usage = agent.profile_manager.get_profile('alice', refresh=True)['behavior_profile']['home_energy_usage']
    evidence, intake = usage['_evidence']['shower_flow_lpm'], usage['_intake']['shower_flow_lpm']
    assert evidence['observed_at'] == observed and evidence['source'] == 'chat_explicit'
    assert intake['status'] == 'answered' and intake['updated_at'] != observed
    assert reloaded(agent).shower_flow_lpm == 8
