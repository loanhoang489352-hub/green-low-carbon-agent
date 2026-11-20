"""Synthetic, isolated regressions for synchronous facts and estimate provenance."""
from copy import deepcopy
import json
import sqlite3

import pytest

from agent.energy.personalization import profile_read_summary, remember_confirmed, resolve_profile
from db.connection import close_all
from user_profile.conversation_facts import apply_explicit_profile_updates
from user_profile.domain_mining import extract_domain_facts, extract_household_patch
from user_profile.domains import build_domain_summary, profile_memory_context
from user_profile.user_profile import UserProfileManager
from user_profile.wiki_store import WikiStore, _domain_facts, profile_revision
from user_profile.wiki_synthesis import validate_summary


@pytest.fixture
def manager(tmp_path):
    instance = UserProfileManager(tmp_path / 'profiles.db')
    instance.create_profile('synthetic')
    yield instance
    close_all()


def usage(manager):
    return manager.get_profile('synthetic', refresh=True)['behavior_profile']['home_energy_usage']


def test_multifield_approximate_self_report_commits_once_with_periods(manager):
    receipt = apply_explicit_profile_updates(manager, 'synthetic',
        '我家在北京，3口人，月电费大概218元，月水费37元左右，房子92平米，有空调和冰箱，我家不用燃气，花洒每分钟9升，每次淋浴10分钟')
    saved = usage(manager)
    assert receipt['status'] == 'saved' and receipt['saved'] and receipt['revision']
    assert saved['family_size'] == 3 and saved['monthly_electricity_bill'] == 218
    assert saved['monthly_water_bill'] == 37 and saved['home_size_sqm'] == 92
    assert saved['uses_gas'] is False and saved['shower_flow_lpm'] == 9
    assert saved['shower_minutes'] == 10
    evidence = saved['_evidence']['monthly_electricity_bill']
    assert (evidence['status'], evidence['estimated'], evidence['source'], evidence['period']) == ('estimated', True, 'chat_explicit', 'month')
    assert saved['_evidence']['home_size_sqm']['status'] == 'confirmed'
    assert receipt['revision'] == manager.get_profile('synthetic')['updated_at']


@pytest.mark.parametrize('message', [
    '如果我家每月电费218元', '我朋友每月电费218元', '朋友说我家每月电费218元',
    '我家每月电费218元正常吗？', '我家以前每月电费218元', '我家可能每月电费218元',
    '我家每月电费200到300元', '我家每年电费218元', '我家电费218元',
    '我家不是每月电费218元', '我家应该每月电费218元', '我家没有空调',
    '他家每月电费218元，月水费37元', '我说的是“我家每月电费218元”这句话',
    '我家大概有空调', '我家未使用电热水器', '我家即将有冰箱',
    '我看你每月电费218元', '我家不知道每月电费218元是不是对的',
])
def test_no_assumed_third_party_question_or_wrong_period_facts(manager, message):
    before = manager.get_profile('synthetic')
    result = apply_explicit_profile_updates(manager, 'synthetic', message)
    assert result['status'] == 'unchanged' and not result['saved']
    assert manager.get_profile('synthetic') == before


def test_approximation_is_separate_from_confirmed_prompt_and_graph(manager):
    apply_explicit_profile_updates(manager, 'synthetic', '我家每月电费218元左右')
    p = manager.get_profile('synthetic')
    view = build_domain_summary(p)
    item = next(x for x in view['domains']['home_energy']['fields'] if x['field'] == 'monthly_electricity_bill')
    assert item['status'] == 'estimated' and item['estimated'] and item['period'] == 'month'
    context = profile_memory_context(p)
    assert 'monthly_electricity_bill' not in context['confirmed']['home_energy']
    assert context['estimates']['home_energy']['monthly_electricity_bill']['value'] == 218
    nodes = {n['node_id']: n for n in p['graph']['nodes']}
    assert nodes['energy_monthly_electricity_bill']['properties']['status'] == 'estimated'
    assert nodes['profile_home_energy_monthly_electricity_bill']['properties']['status'] == 'estimated'
    with sqlite3.connect(manager.db_path) as db:
        statuses = db.execute('SELECT status FROM profile_fact_evidence WHERE user_id=? AND field IN (?,?)',
            ('synthetic', 'monthly_electricity_bill', 'home_energy.monthly_electricity_bill')).fetchall()
        assert statuses and all(row[0] == 'estimated' for row in statuses)


def test_repeated_estimate_is_unchanged_and_explicit_exact_correction_changes_revision(manager):
    first = apply_explicit_profile_updates(manager, 'synthetic', '我家每月电费大约218元')
    repeat = apply_explicit_profile_updates(manager, 'synthetic', '我家每月电费大约218元')
    assert repeat['status'] == 'unchanged' and repeat['revision'] == first['revision']
    exact = apply_explicit_profile_updates(manager, 'synthetic', '我家每月电费218元')
    assert exact['status'] == 'saved' and usage(manager)['_evidence']['monthly_electricity_bill']['status'] == 'confirmed'


def test_planning_replay_preserves_estimate_and_slot_source_can_correct_it(manager):
    apply_explicit_profile_updates(manager, 'synthetic', '我家每月电费大约218元')
    profile, _ = resolve_profile('synthetic', manager.get_profile('synthetic'))
    assert remember_confirmed(manager, 'synthetic', profile, {'monthly_electricity_bill': 218})
    assert usage(manager)['_evidence']['monthly_electricity_bill']['status'] == 'estimated'
    assert remember_confirmed(manager, 'synthetic', profile, {'monthly_electricity_bill': 218}, source_text='218元')
    assert usage(manager)['_evidence']['monthly_electricity_bill']['status'] == 'confirmed'


def test_slot_approximation_and_known_zero_false_are_visible(manager):
    profile, _ = resolve_profile('synthetic', manager.get_profile('synthetic'))
    profile.monthly_electricity_bill = 0.0
    profile.uses_gas = False
    assert remember_confirmed(manager, 'synthetic', profile,
        {'monthly_electricity_bill': 0.0, 'uses_gas': False}, source_text='电费大概0元，不用燃气')
    summary = profile_read_summary('synthetic', manager.get_profile('synthetic'))
    fields = {f['name']: f for f in summary['fields']}
    assert fields['monthly_electricity_bill']['value'] == 0
    assert fields['monthly_electricity_bill']['estimated'] is True
    assert fields['uses_gas']['value'] is False and fields['uses_gas']['display'] == '否'
    assert summary['revision']


def test_failed_transaction_never_acknowledges_saved(manager, monkeypatch):
    before = deepcopy(manager.get_profile('synthetic'))
    monkeypatch.setattr(manager, 'mutate_profile', lambda *args: False)
    with pytest.raises(RuntimeError, match='未能保存'):
        apply_explicit_profile_updates(manager, 'synthetic', '我家每月电费大约218元')
    assert manager.get_profile('synthetic') == before


def test_estimated_wiki_projection_keeps_status_and_semantic_revision(manager, tmp_path):
    apply_explicit_profile_updates(manager, 'synthetic', '我家每月电费大约218元')
    p = manager.get_profile('synthetic')
    facts = _domain_facts(p, 'home_energy')
    bill = next(f for f in facts if f['field'] == 'monthly_electricity_bill')
    assert bill['status'] == 'estimated' and bill['period'] == 'month'
    changed = deepcopy(p)
    changed['behavior_profile']['home_energy_usage']['_evidence']['monthly_electricity_bill']['status'] = 'confirmed'
    assert profile_revision(p) != profile_revision(changed)
    store = WikiStore(tmp_path / 'wiki', manager.db_path, tmp_path / 'wiki-index.db')
    result = store.sync_user('synthetic', profile=p)
    assert result['ok']
    page = store.read_page('synthetic', 'domain.home_energy')
    assert '用户提供的约数' in page['content']


def test_safe_patch_uses_only_supported_self_reports():
    patch = extract_household_patch('我家月电费218元左右，面积92平米，不用燃气')
    assert patch == {'monthly_electricity_bill': 218.0, 'home_size_sqm': 92.0, 'uses_gas': False}
    assert extract_household_patch('如果我家月电费218元') == {}
    assert extract_domain_facts('218') == []
    assert extract_household_patch('我家3人，我家在北京，我希望省钱')['family_size'] == 3
    assert extract_household_patch('我家3人，我家在北京，我希望省钱')['city'] == 'beijing'
    assert extract_household_patch('我家3人，我家在北京，我希望省钱')['priority'] == 'money'
    mixed = extract_household_patch('我家有冰箱，我的朋友月电费218元，月水费37元')
    assert mixed == {'appliances': ['fridge']}
    assert extract_household_patch('我家以前住在北京，月电费218元') == {}


def test_summary_preserves_estimate_without_weakening_unconfirmed_guard():
    fact = {'id': 'fact:home_energy.monthly_electricity_bill', 'field': 'monthly_electricity_bill',
            'value': 218, 'source': 'chat_explicit', 'status': 'estimated'}
    def output(text):
        return json.dumps({'sentences': [{'text': text, 'citations': [fact['id']]}]}, ensure_ascii=False)
    assert validate_summary(output('月电费约218元。'), [fact])
    with pytest.raises(ValueError, match='uncertainty_lost'):
        validate_summary(output('月电费218元。'), [fact])
    with pytest.raises(ValueError, match='uncertainty_lost'):
        validate_summary(output('月电费约218元。'), [{**fact, 'status': 'unconfirmed'}])
    assert validate_summary(output('月电费218元，待确认。'), [{**fact, 'status': 'unconfirmed'}])
