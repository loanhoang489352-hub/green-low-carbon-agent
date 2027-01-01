"""Synthetic source withdrawal, delayed consolidation and polarity regressions."""
from contextlib import closing
import sqlite3
from types import SimpleNamespace

import pytest

from memory import codex_memory, cognitive_memory
from memory.consolidation import MemoryConsolidator
from memory.short_term import ShortTermMemory
from memory.structured import StructuredMemory
from user_profile.conversation_facts import apply_explicit_profile_updates
from user_profile.user_profile import UserProfileManager


@pytest.fixture
def system(tmp_path, monkeypatch):
    import paths
    for attr, name in [('DATA_DIR', ''), ('USER_PROFILES_DB', 'user_profiles.db'),
                       ('LONG_TERM_MEMORY_DB', 'long_term_memory.db'), ('SHORT_TERM_DB', 'short_term.db')]:
        monkeypatch.setattr(paths, attr, tmp_path / name)
    monkeypatch.setattr(cognitive_memory, '_DEFAULT_HUB', None)
    monkeypatch.setattr(codex_memory, '_DEFAULT_CODEX_MEMORY', None)
    monkeypatch.setattr('agent.energy.delegation.get_delegation_level', lambda uid, strict=False: 1)
    monkeypatch.setattr(codex_memory.CodexMemoryService, '_sync_wiki_memory_pages', lambda *_: None)
    svc = codex_memory.get_codex_memory_service()
    short = ShortTermMemory(db_path=paths.SHORT_TERM_DB)
    cons = MemoryConsolidator(short_term=short, long_term=object())
    monkeypatch.setattr(cons, '_promote_to_working', lambda *_: 0)
    profile = UserProfileManager(paths.USER_PROFILES_DB)
    return SimpleNamespace(svc=svc, short=short, cons=cons, manager=profile)


def behavior(system, uid='alice'):
    return system.manager.get_profile(uid, refresh=True)['behavior_profile']


def test_negation_never_affirms_an_unrelated_mode_and_retracts_exact_match(system):
    write = lambda text: apply_explicit_profile_updates(system.manager, 'alice', text)
    write('我现在每天开车上班')
    write('我现在不坐地铁上班了')
    assert behavior(system)['travel_habits']['commute_mode'] == 'drive'
    write('我现在每天坐地铁上班')
    write('我今天不坐地铁上班了')
    assert behavior(system)['travel_habits']['commute_mode'] == 'subway'
    write('我现在不坐地铁上班了')
    assert not behavior(system)['travel_habits'].get('commute_mode')
    write('我现在不坐地铁了，改为每天坐公交上班')
    assert behavior(system)['travel_habits']['commute_mode'] == 'bus'


@pytest.mark.parametrize('text', ['我家有冰箱但没空调', '我家没有空调，但有冰箱', '我家有冰箱，没空调'])
def test_household_negation_is_scoped_to_its_object(system, text):
    write = lambda phrase: apply_explicit_profile_updates(system.manager, 'alice', phrase)
    write('我家有空调和洗衣机')
    write(text)
    usage = behavior(system)['home_energy_usage']
    assert set(usage['appliances']) == {'fridge', 'washer'}
    assert usage['_evidence']['appliances']['value'] == usage['appliances']
    write('我家暂时不用冰箱')
    assert 'fridge' in behavior(system)['home_energy_usage']['appliances']


def test_real_clause_survives_a_later_conditional_but_not_an_example(system):
    write = lambda text: apply_explicit_profile_updates(system.manager, 'alice', text)
    write('我家有四口人，如果有空调会怎样？')
    assert behavior(system)['home_energy_usage']['family_size'] == 4
    assert not write('示例：我家有三口人，我每天坐地铁上班')['saved']
    assert not write('如果我家有三口人，我每天坐地铁上班')['saved']
    assert not system.svc.capture_turn_memory(user_id='alice', conversation_id='x',
        user_message='请记住示例：我家有三口人', allow_async_llm=False)


def submit(system, uid, cid, text):
    apply_explicit_profile_updates(system.manager, uid, text)
    for i in range(10):
        assert system.short.add_messages(cid, [
            dict(role='user', content=text if i == 0 else '好' + str(i)),
            dict(role='assistant', content='收到')], user_id=uid)
    system.cons.set_message_count(cid, 20)
    return system.svc.capture_turn_memory(user_id=uid, conversation_id=cid,
        user_message=text, allow_async_llm=False)[0]['memory_id']


@pytest.mark.parametrize('correct', [False, True])
@pytest.mark.parametrize('already_saved', [False, True])
def test_retraction_survives_both_consolidators_old_batch_and_restart(system, correct, already_saved):
    text = '请记住我家有三口人'
    mid = submit(system, 'alice', 'ca', text)
    submit(system, 'bob', 'cb', text)
    history = system.short.get_archived_history('ca', user_id='alice')
    delayed = system.cons._extract_important_memories(history, 'ca')
    assert delayed
    if already_saved:
        assert system.cons.force_consolidate('alice', 'ca') > 0
        assert StructuredMemory().search('alice', '我家几口人')
    assert not system.svc.forget_item('bob', mid)
    if correct:
        assert system.svc.correct_item('alice', mid, '我家有四口人')
    else:
        assert system.svc.forget_item('alice', mid)
    assert len(system.svc.filter_history('alice', history)) == 18
    assert system.cons.consolidate('alice', 'ca') == 0
    assert system.cons.force_consolidate('alice', 'ca') == 0
    # Replay a previously extracted batch at the last storage boundary.
    for fact in delayed:
        try:
            StructuredMemory().upsert(user_id='alice', kind='semantic', confidence=1.0, **fact)
        except ValueError as exc:
            assert 'withdrawn' in str(exc)
    assert not StructuredMemory().search('alice', '我家几口人')
    assert system.cons.force_consolidate('bob', 'cb') > 0
    assert StructuredMemory().search('bob', '我家几口人')[0]['value']['value'] == 3
    restarted = codex_memory.CodexMemoryService(hub=cognitive_memory.CognitiveMemoryHub())
    result = restarted.recall_for_turn('alice', '我家几口人', domain='energy')
    assert not any('family_size' in it['memory_id'] for it in result['items'])
    assert ('四口人' in result['tier0_summary']) == correct
    assert behavior(system)['home_energy_usage'].get('family_size') != 3
    assert behavior(system, 'bob')['home_energy_usage']['family_size'] == 3


def test_withdrawal_keeps_new_independent_form_and_structured_fact(system):
    mid = submit(system, 'alice', 'ca', '请记住我家有三口人')
    system.manager.update_basic_info('alice', {'family_type': '4'})
    db = StructuredMemory()
    db.upsert(user_id='alice', kind='semantic', key='home_energy_usage.family_size',
              value={'field': 'family_size', 'value': 4}, source_ref='user_form:fixture',
              source_updated_at='2027-01-01T00:00:00Z', confidence=1.0)
    assert system.svc.forget_item('alice', mid)
    assert behavior(system)['home_energy_usage']['family_size'] == 4
    assert db.search('alice', '我家几口人')[0]['value']['value'] == 4


def test_stale_async_rollup_is_rejected(system):
    mid = submit(system, 'alice', 'ca', '请记住我家有三口人')
    with closing(sqlite3.connect(system.svc.db_path)) as db, db:
        db.execute("UPDATE memory_turns SET batch=1 WHERE user_id='alice' AND conversation_id='ca'")
    assert system.svc.forget_item('alice', mid)
    system.svc._run_rollout_extraction('alice', 'ca', 1, ['过时的合成标签'], [mid], False)
    assert '过时的合成标签' not in str(system.svc.get_overview('alice'))


def test_ce_2_3_trial_fixture_zero_persistence_and_cross_user_recall_isolation(system):
    """CE-2.3: Trial/skill/fixture examples never persist; cross-user recall/profile strictly isolated."""
    for sample in ['试用示例：我家有5口人，我每天开车上班', 'fixture: 我家有6口人，住在上海', '演示：我每天坐公交上班']:
        res = apply_explicit_profile_updates(system.manager, 'alice', sample)
        assert not res['saved']
    assert not behavior(system, 'alice')['home_energy_usage'].get('family_size')
    assert not behavior(system, 'alice')['travel_habits'].get('commute_mode')
    # Write real fact for alice only; bob must never see it in profile or memory recall
    submit(system, 'alice', 'ca-iso', '请记住我家有四口人')
    bob_recall = system.svc.recall_for_turn('bob', '我家几口人', domain='energy')
    assert '四口人' not in bob_recall.get('tier0_summary', '')
    assert not any('四口人' in str(it) for it in bob_recall.get('items', []))
    assert not behavior(system, 'bob')['home_energy_usage'].get('family_size')
