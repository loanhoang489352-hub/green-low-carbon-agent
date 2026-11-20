"""Synthetic incident atoms: spoken prices and canonical profile receipts.

No production history, accounts or external API calls are used here.
"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import sqlite3

import pytest

from agent.energy.intake import compute_intake_queue, parse_intake_patch
from agent.energy.personalization import profile_read_summary, remember_confirmed, resolve_profile
from db.connection import close_all
from user_profile.conversation_facts import apply_explicit_profile_updates
from user_profile.user_profile import UserProfileManager


@pytest.fixture
def manager(tmp_path):
    result = UserProfileManager(tmp_path / 'profiles.db')
    result.create_profile('synthetic-home')
    yield result
    close_all()


@pytest.mark.parametrize(('text', 'expected'), [
    ('每吨二元八', 2.8), ('每吨2元8角', 2.8), ('水价三块六一吨', 3.6),
    ('水价每立方米四元零五分', 4.05), ('水价大概两块八毛一吨', 2.8),
    ('水价0.28元/吨', 0.28), ('每立方米两角八分', 0.28),
    ('水价五点六元每吨', 5.6), ('水价100元/立方米', 100),
])
def test_spoken_water_price_units_are_understood(text, expected):
    assert parse_intake_patch(text, 'water_price_per_m3') == {'water_price_per_m3': expected}


@pytest.mark.parametrize(('text', 'expected'), [
    ('三元六', 3.6), ('2.8元', 2.8), ('大约三块六毛', 3.6), ('0.28', 0.28),
])
def test_only_bound_price_question_supplies_missing_unit(text, expected):
    assert parse_intake_patch(text, 'water_price_per_m3') == {'water_price_per_m3': expected}
    assert not parse_intake_patch(text, None)


@pytest.mark.parametrize('text', [
    '每吨负三元', '水价-3元/吨', '水价0元/吨', '水价101元/吨',
    '水价三四元/吨', '水价三到四元/吨', '水价三元或四元一吨',
    '水价三美元/吨', '水价三元/升', '水价三元/公斤',
    '每月水费三十元', '我家年水费三百元',
    '朋友家每吨三元六', '假如水价每吨三元六', '水价每吨三元六合理吗？',
    '水价不是每吨三元六', '以前水价每吨三元六', '水价每吨三元六百',
])
def test_price_rejects_wrong_units_ambiguous_or_nonpersonal_answers(text):
    assert 'water_price_per_m3' not in parse_intake_patch(text, 'water_price_per_m3')


def test_explicit_price_is_not_misfiled_as_current_bill_slot():
    assert parse_intake_patch('每吨二元八', 'monthly_electricity_bill') == {'water_price_per_m3': 2.8}
    assert parse_intake_patch('每月水费三十元', 'water_price_per_m3') == {'monthly_water_bill': 30.0}


@pytest.mark.parametrize(('text', 'expected'), [
    ('二百三十元', 230), ('电费二百三十元', 230), ('月电费人民币二百元', 200),
    ('0元', 0), ('五千元', 5000), ('二百零三元五角', 203.5),
])
def test_bound_bill_question_understands_cny_without_inventing_period(text, expected):
    assert parse_intake_patch(text, 'monthly_electricity_bill') == {'monthly_electricity_bill': expected}


@pytest.mark.parametrize('text', ['-200元', '电费负二百元', '电费二百三',
    '电费三四百元', '每年电费二百元', '每两个月电费二百元', '电费二百美元', '五千零一元'])
def test_bound_bill_question_rejects_wrong_period_currency_and_ambiguity(text):
    assert 'monthly_electricity_bill' not in parse_intake_patch(text, 'monthly_electricity_bill')


@pytest.mark.parametrize('text', [
    '水价每吨2元，水价每吨3元',
    '我家水价2元/吨，水价3元/吨',
    '每月电费200元，每月电费300元',
])
def test_conflicting_prices_in_one_reply_require_clarification(text):
    assert not parse_intake_patch(text, 'water_price_per_m3')


def test_conflicting_price_does_not_discard_other_clear_fields():
    assert parse_intake_patch('水价每吨2元，水价每吨3元，面积88平', 'water_price_per_m3') == {'home_size_sqm': 88.0}


def test_device_aliases_are_not_mistaken_for_conflicting_answers():
    from agent.energy.personalization import normalize_appliances
    patch = parse_intake_patch('我家电器有冰箱和洗衣机', 'appliances', {'appliances': ['冰箱', '洗衣机']})
    assert normalize_appliances(patch['appliances']) == ['冰箱', '洗衣机']


def test_own_spoken_prices_commit_synchronously_with_estimate_and_graph(manager):
    receipt = apply_explicit_profile_updates(manager, 'synthetic-home',
        '我家有冰箱和洗衣机，水价大概每吨二元八，月电费二百三十元')
    assert receipt['status'] == 'saved' and receipt['revision']
    fresh = UserProfileManager(manager.db_path).get_profile('synthetic-home', refresh=True)
    usage = fresh['behavior_profile']['home_energy_usage']
    assert usage['water_price_per_m3'] == 2.8 and usage['monthly_electricity_bill'] == 230
    assert usage['_evidence']['water_price_per_m3']['status'] == 'estimated'
    assert usage['_evidence']['water_price_per_m3']['period'] == 'per_m3'
    assert usage['_evidence']['monthly_electricity_bill']['period'] == 'month'
    fields = {item['name']: item for item in profile_read_summary('synthetic-home', fresh)['fields']}
    assert fields['water_price_per_m3']['estimated'] and fields['water_price_per_m3']['value'] == 2.8
    nodes = {node['node_id']: node for node in fresh['graph']['nodes']}
    assert nodes['energy_water_price_per_m3']['properties']['value'] == 2.8
    assert nodes['energy_water_price_per_m3']['properties']['status'] == 'estimated'


def test_spoken_slot_answer_overrides_unknown_and_is_read_by_new_session(manager):
    manager.update_profile('synthetic-home', {'behavior_profile': {'home_energy_usage': {
        '_intake': {'water_price_per_m3': {'status': 'unknown', 'updated_at': '2026-01-01T01:00:00'}},
    }}})
    profile, _ = resolve_profile('synthetic-home', manager.get_profile('synthetic-home'))
    assert 'water_price_per_m3' not in compute_intake_queue(profile)
    patch = parse_intake_patch('每吨二元八', 'water_price_per_m3')
    assert patch == {'water_price_per_m3': 2.8}
    profile.water_price_per_m3 = patch['water_price_per_m3']
    assert remember_confirmed(manager, 'synthetic-home', profile, patch, source_text='每吨二元八')
    fresh = UserProfileManager(manager.db_path).get_profile('synthetic-home')
    usage = fresh['behavior_profile']['home_energy_usage']
    assert usage['water_price_per_m3'] == 2.8 and usage['_intake']['water_price_per_m3']['status'] == 'answered'
    assert resolve_profile('synthetic-home', fresh)[0].water_price_per_m3 == 2.8


def test_first_person_monthly_bill_keeps_existing_supported_prefix(manager):
    receipt = apply_explicit_profile_updates(manager, 'synthetic-home', '我每月电费二百三十元')
    assert receipt['status'] == 'saved'
    assert manager.get_profile('synthetic-home')['behavior_profile']['home_energy_usage']['monthly_electricity_bill'] == 230


def _active_energy_state():
    return {'active_domain': 'energy', 'task_envelopes': {'energy': {
        'task_id': 'synthetic-task', 'domain': 'energy', 'goal': '只要家庭节能建议，不买新设备',
        'status': 'active', 'user_id': 'synthetic-home', 'conversation_id': 'synthetic-chat',
    }}}


@pytest.mark.parametrize(('text', 'expected'), [
    ('每吨二元八', 2.8), ('水价每方三元六', 3.6), ('水价大概四元每立方米', 4),
])
def test_task_bound_price_correction_after_intake_does_not_need_fabricated_self_report(text, expected):
    from agent.energy.intake import contextual_energy_correction
    state = _active_energy_state()
    before = deepcopy(state)
    patch = contextual_energy_correction(text, state, user_id='synthetic-home', conversation_id='synthetic-chat')
    assert patch == {'water_price_per_m3': expected}
    assert state == before


@pytest.mark.parametrize('text', ['三元六', '3.6', '每月水费36元', '水价每吨二元或三元',
    '朋友家水价每吨三元六', '不是我家的水价，每吨三元六', '我家去年水价每吨三元六',
    '假如我家水价每吨三元六', '每吨三元六合理吗？', '水价每吨2元，水价每吨3元'])
def test_contextual_correction_still_rejects_ambiguous_or_unrelated_statements(text):
    from agent.energy.intake import contextual_energy_correction
    assert not contextual_energy_correction(text, _active_energy_state(),
        user_id='synthetic-home', conversation_id='synthetic-chat')


@pytest.mark.parametrize('variant', ['no-state', 'new-chat', 'other-user', 'paused',
    'cancelled', 'completed', 'unbound', 'other-domain', 'no-task'])
def test_contextual_correction_cannot_restore_unrelated_or_finished_task(variant):
    from agent.energy.intake import contextual_energy_correction
    state = _active_energy_state()
    if variant == 'no-state':
        state = {}
    elif variant == 'no-task':
        state.pop('task_envelopes')
    elif variant == 'other-domain':
        state['active_domain'] = 'travel'
    elif variant == 'new-chat':
        state['task_envelopes']['energy']['conversation_id'] = 'old-chat'
    elif variant == 'other-user':
        state['task_envelopes']['energy']['user_id'] = 'other'
    elif variant == 'unbound':
        state['task_envelopes']['energy'].pop('conversation_id')
    else:
        state['task_envelopes']['energy']['status'] = variant
    assert not contextual_energy_correction('每吨二元八', state,
        user_id='synthetic-home', conversation_id='synthetic-chat')


@pytest.mark.parametrize('text', [
    '朋友家水价每吨二元八', '我家以前水价每吨二元八', '假如我家水价每吨二元八',
    '我家水价每吨二元八吗？', '我家每年电费二百三十元', '我家水费二百三十元',
])
def test_free_statement_remains_conservative_without_slot(manager, text):
    before = manager.get_profile('synthetic-home')
    receipt = apply_explicit_profile_updates(manager, 'synthetic-home', text)
    assert receipt['status'] == 'unchanged'
    assert manager.get_profile('synthetic-home') == before


def test_concurrent_price_updates_do_not_lose_unrelated_facts_or_mix_accounts(manager):
    manager.create_profile('synthetic-other')
    requests = [
        ('synthetic-home', '我家水价每吨二元八'),
        ('synthetic-home', '我家每月电费二百三十元'),
        ('synthetic-other', '我家水价每吨四元六'),
        ('synthetic-other', '我家每月电费三百四十元'),
    ]
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda item: apply_explicit_profile_updates(manager, *item), requests))
    assert all(item['status'] == 'saved' for item in results)
    first = manager.get_profile('synthetic-home')['behavior_profile']['home_energy_usage']
    second = manager.get_profile('synthetic-other')['behavior_profile']['home_energy_usage']
    assert (first['water_price_per_m3'], first['monthly_electricity_bill']) == (2.8, 230)
    assert (second['water_price_per_m3'], second['monthly_electricity_bill']) == (4.6, 340)


def test_postcommit_profile_snapshot_failure_preserves_real_saved_fields(manager, monkeypatch):
    from user_profile import domains

    def fail_snapshot(*a, **kw):
        raise RuntimeError('synthetic derived snapshot failure')

    monkeypatch.setattr(domains, 'profile_memory_context', fail_snapshot)
    receipt = apply_explicit_profile_updates(manager, 'synthetic-home', '我家水价每吨二元八')
    assert receipt['saved'] is True and receipt['status'] == 'saved'
    assert receipt['updated_fields'] == ['behavior_profile.home_energy_usage.water_price_per_m3']
    assert receipt['revision']
    assert manager.get_profile('synthetic-home')['behavior_profile']['home_energy_usage']['water_price_per_m3'] == 2.8
    assert 'memory_snapshot' not in receipt
    assert 'memory_snapshot_unavailable' in receipt.get('projection_errors', [])


def test_postcommit_revision_read_failure_preserves_real_saved_fields(manager, monkeypatch):
    real_read = manager.get_profile

    def fail_read(*a, **kw):
        raise sqlite3.OperationalError('synthetic postcommit read failure')

    monkeypatch.setattr(manager, 'get_profile', fail_read)
    receipt = apply_explicit_profile_updates(manager, 'synthetic-home', '我家水价每吨二元八')
    assert receipt['saved'] is True and receipt['status'] == 'saved'
    assert receipt['updated_fields'] == ['behavior_profile.home_energy_usage.water_price_per_m3']
    assert receipt['revision'] == '' and 'memory_snapshot' not in receipt
    assert 'revision_read_unavailable' in receipt.get('projection_errors', [])
    assert real_read('synthetic-home')['behavior_profile']['home_energy_usage']['water_price_per_m3'] == 2.8


def test_transaction_error_still_raises_and_never_reports_saved(manager, monkeypatch):
    before = manager.get_profile('synthetic-home')

    def fail_write(*a, **kw):
        raise sqlite3.OperationalError('synthetic transaction failure')

    monkeypatch.setattr(manager, 'mutate_profile', fail_write)
    with pytest.raises(sqlite3.OperationalError, match='transaction failure'):
        apply_explicit_profile_updates(manager, 'synthetic-home', '我家水价每吨二元八')
    assert manager.get_profile('synthetic-home') == before
