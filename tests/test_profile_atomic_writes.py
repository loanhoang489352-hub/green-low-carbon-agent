"""Deterministic multi-manager races between chat mutations and Wiki confirmation."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import sqlite3
import threading
from types import SimpleNamespace

import pytest

from agent.energy.models import HouseholdProfile
from agent.energy.personalization import remember_confirmed, remember_intake_status, resolve_profile
from db.connection import close_all
from user_profile.conversation_facts import apply_explicit_profile_updates
from user_profile.inferred_updates import apply_inferred_learning
from user_profile.onboarding import submit_progressive_onboarding
from user_profile.user_profile import UserProfileManager
from user_profile.wiki_edits import WikiEditService
from user_profile.wiki_store import WikiStore, profile_revision


@pytest.fixture
def accounts(tmp_path):
    db = tmp_path / 'user_profiles.db'
    chat = UserProfileManager(db)
    chat.create_profile('alice')
    chat.create_profile('bob')
    wiki = UserProfileManager(db)
    store = WikiStore(tmp_path / 'profile-wiki', db)
    yield chat, wiki, store
    close_all()


def stored(manager, uid='alice'):
    with sqlite3.connect(manager.db_path) as conn:
        return json.loads(conn.execute('SELECT profile_data FROM user_profiles WHERE user_id=?', (uid,)).fetchone()[0])


@pytest.mark.parametrize('operation', ['interaction', 'stat', 'conversation_count', 'learning', 'explicit', 'onboarding', 'energy', 'intake'])
def test_chat_started_before_wiki_confirmation_cannot_restore_old_family(accounts, operation):
    chat, wiki, store = accounts
    apply_explicit_profile_updates(wiki, 'alice', '我家有3口人，我家有空调和冰箱')
    before_bob = stored(chat, 'bob')
    edits = WikiEditService(store)
    proposal, _ = edits.create('alice', profile_revision(stored(wiki)), {'home_energy.family_size': 4})
    read_old, resume = threading.Event(), threading.Event()
    def chat_turn():
        old = chat.get_profile('alice')  # Separate manager holds the old snapshot.
        assert old['behavior_profile']['home_energy_usage']['family_size'] == 3
        household, _ = resolve_profile('alice', old)
        read_old.set()
        assert resume.wait(5)
        if operation == 'interaction':
            chat.record_interaction('alice', 'question')
        elif operation == 'stat':
            chat.increment_stat('alice', 'questions_asked')
        elif operation == 'conversation_count':
            chat.update_conversation_count('alice')
        elif operation == 'learning':
            apply_inferred_learning(chat, 'alice', {'detected_interests': [('diet_eco', .7)]})
        elif operation == 'explicit':
            apply_explicit_profile_updates(chat, 'alice', '我希望回答简短')
        elif operation == 'onboarding':
            submit_progressive_onboarding(chat, 'alice', {'commute_mode': 'bike'})
        elif operation == 'energy':
            household.shower_flow_lpm = 8
            remember_confirmed(chat, 'alice', household, {'shower_flow_lpm': 8})
        else:
            remember_intake_status(chat, 'alice', household, ['shower_flow_lpm'], 'unknown')
    with ThreadPoolExecutor(max_workers=1) as pool:
        job = pool.submit(chat_turn)
        assert read_old.wait(5)
        edits.apply('alice', proposal['id'], profile_manager=wiki)
        resume.set()
        job.result(timeout=10)
    current = stored(chat)
    assert current['behavior_profile']['home_energy_usage']['family_size'] == 4
    assert current['basic_info']['family_type'] == '4'
    assert stored(chat, 'bob') == before_bob
    with sqlite3.connect(chat.db_path) as conn:
        graph = json.loads(conn.execute("SELECT payload FROM profile_graph_nodes WHERE user_id='alice' AND node_id='energy_family_size'").fetchone()[0])
    assert graph['properties']['value'] == 4


def test_parallel_managers_increment_actual_transaction_values(accounts):
    first, second, _ = accounts
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda index: (first if index % 2 else second).increment_stat('alice', 'questions_asked'), range(80)))
    profile = stored(first)
    assert profile['statistics']['questions_asked'] == 80
    assert profile['questions_asked'] == 80
    assert stored(first, 'bob')['statistics']['questions_asked'] == 0


def test_profile_reads_return_owned_current_values_and_create_never_replaces(accounts):
    first, second, _ = accounts
    detached = first.get_profile('alice')
    detached['basic_info']['region'] = '未提交修改'
    assert first.get_profile('alice')['basic_info']['region'] is None
    second.update_basic_info('alice', {'region': '上海'})
    assert first.get_profile('alice')['basic_info']['region'] == '上海'
    first.create_profile('alice')
    assert first.get_profile('alice')['basic_info']['region'] == '上海'


def test_legacy_sql_counters_and_timestamps_do_not_reset_on_fact_update(accounts):
    manager, _, _ = accounts
    with sqlite3.connect(manager.db_path) as conn:
        conn.execute("UPDATE user_profiles SET conversation_count=7,last_interaction='historical-marker' WHERE user_id='alice'")
    manager.update_basic_info('alice', {'region': '北京'})
    with sqlite3.connect(manager.db_path) as conn:
        assert conn.execute("SELECT conversation_count,last_interaction FROM user_profiles WHERE user_id='alice'").fetchone() == (7, 'historical-marker')
    manager.update_conversation_count('alice')
    assert stored(manager)['statistics']['total_conversations'] == 8
    with sqlite3.connect(manager.db_path) as conn:
        assert conn.execute("SELECT conversation_count FROM user_profiles WHERE user_id='alice'").fetchone()[0] == 8


def test_recursive_patch_keeps_confirmed_siblings_and_explicit_clear(accounts):
    manager, _, _ = accounts
    apply_explicit_profile_updates(manager, 'alice', '我家有4口人，我家有空调和冰箱')
    manager.update_profile('alice', {'behavior_profile': {'home_energy_usage': {'monthly_electricity_bill': 300}}})
    manager.update_profile('alice', {'behavior_profile': {'home_energy_usage': {'shower_flow_lpm': None}}})
    usage = stored(manager)['behavior_profile']['home_energy_usage']
    assert usage['family_size'] == 4 and usage['monthly_electricity_bill'] == 300
    assert 'shower_flow_lpm' in usage and usage['shower_flow_lpm'] is None


def test_mutation_graph_error_rolls_back_json_statistics_and_graph(accounts, monkeypatch):
    manager, _, _ = accounts
    before = stored(manager)
    from user_profile.graph_store import SQLiteGraphStore
    monkeypatch.setattr(SQLiteGraphStore, 'sync', lambda *_: (_ for _ in ()).throw(RuntimeError('synthetic-graph-error')))
    with pytest.raises(RuntimeError):
        manager.increment_stat('alice', 'questions_asked')
    assert stored(manager) == before


def test_canonical_clear_beats_old_snapshot_even_when_refresh_failed(accounts):
    main = {'behavior_profile': {'home_energy_usage': {'shower_flow_lpm': None, 'appliances': None,
        'excluded_actions': None, '_intake': {}}}}
    previous = HouseholdProfile.from_dict({'user_id': 'alice', 'shower_flow_lpm': 12, 'appliances': ['空调'],
        'excluded_actions': ['water_bathing_shorter'], 'declined_intake_fields': ['shower_flow_lpm'],
        'confirmed_fields': ['shower_flow_lpm'], 'intake_answers': {'shower_flow_lpm': {'status': 'skipped'}}})
    refreshed, _ = resolve_profile('alice', main, previous)
    assert refreshed.shower_flow_lpm is None and refreshed.appliances == [] and refreshed.excluded_actions == []
    assert 'shower_flow_lpm' not in refreshed.intake_answers
    assert 'shower_flow_lpm' not in refreshed.confirmed_fields
    assert 'shower_flow_lpm' not in refreshed.declined_intake_fields


def test_reading_profile_never_reprojects_or_takes_a_writer_transaction(accounts, monkeypatch):
    manager, _, _ = accounts
    from user_profile.graph_store import SQLiteGraphStore
    monkeypatch.setattr(SQLiteGraphStore, 'sync', lambda *_: (_ for _ in ()).throw(AssertionError('read rewrote graph')))
    assert manager.get_profile('alice')['user_id'] == 'alice'
    assert manager.get_profile('alice', refresh=True)['graph']['user_id'] == 'alice'


def test_legacy_full_profile_update_requires_revision_and_never_overwrites_later_facts(accounts):
    manager, _, _ = accounts
    from server.errors import APIError
    from server.router import RouterRegistry
    from server.routers.onboarding import register_onboarding_routes
    registry = RouterRegistry()
    register_onboarding_routes(registry)
    route = registry.find('POST', '/api/user/update')
    outputs = []
    handler = SimpleNamespace(current_user={'user_id': 'alice'}, agent=SimpleNamespace(profile_manager=manager), send_json=outputs.append)
    snapshot = manager.get_profile('alice')
    old_revision = profile_revision(snapshot)
    with pytest.raises(APIError) as caught:
        route.handler(handler, {'user_id': 'alice', 'profile': snapshot})
    assert caught.value.status == 409
    manager.update_basic_info('alice', {'region': '上海'})
    with pytest.raises(APIError) as caught:
        route.handler(handler, {'user_id': 'alice', 'profile': snapshot, 'base_revision': old_revision})
    assert caught.value.status == 409
    route.handler(handler, {'user_id': 'alice', 'profile': {'preferences': {'response_length': 'short'}}})
    assert outputs[-1]['status'] == 'updated'
    assert stored(manager)['basic_info']['region'] == '上海'
    latest = manager.get_profile('alice')
    latest['preferences']['response_length'] = 'long'
    route.handler(handler, {'user_id': 'alice', 'profile': latest, 'base_revision': profile_revision(stored(manager))})
    assert stored(manager)['preferences']['response_length'] == 'long'
    assert stored(manager)['basic_info']['region'] == '上海'


def test_legacy_mining_candidates_do_not_restore_old_snapshot_or_become_calculation_facts(accounts, monkeypatch):
    manager, wiki, store = accounts
    apply_explicit_profile_updates(manager, 'alice', '我家有3口人')
    from agent.skills.profile_mining_skill import ProfileMiningSkill, ExtractedFact
    import user_profile.user_profile as profile_module
    from agent.energy import household_store
    monkeypatch.setattr(profile_module, 'UserProfileManager', lambda: manager)
    captured = []
    monkeypatch.setattr(household_store, 'load_profile', lambda *_: None)
    monkeypatch.setattr(household_store, 'save_profile', lambda uid, hp: captured.append(hp) or True)
    ready, resume = threading.Event(), threading.Event()
    actual_mutation = manager.mutate_profile
    def delayed(uid, callback):
        ready.set()
        assert resume.wait(5)
        return actual_mutation(uid, callback)
    monkeypatch.setattr(manager, 'mutate_profile', delayed)
    edits = WikiEditService(store)
    proposal, _ = edits.create('alice', profile_revision(stored(manager)), {'home_energy.family_size': 4})
    with ThreadPoolExecutor(max_workers=1) as pool:
        task = pool.submit(ProfileMiningSkill()._write_to_graph, 'alice', [ExtractedFact('shower_minutes', 15, 'Habit', source='llm')])
        assert ready.wait(5)
        edits.apply('alice', proposal['id'], profile_manager=wiki)
        resume.set()
        assert task.result(timeout=10) == 1
    assert stored(manager)['behavior_profile']['home_energy_usage']['family_size'] == 4
    assert captured and captured[0].family_size == 4
    assert captured[0].shower_minutes is None
