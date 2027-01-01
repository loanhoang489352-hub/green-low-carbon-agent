"""Isolated timing, Jev participation and legacy-account household recovery."""
from copy import deepcopy
import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace

import pytest

from agent.trace import Trace
from agent.routing import Router
from agent.intent import IntentRecognizer
from agent.energy.models import HouseholdProfile
from agent.energy.personalization import profile_read_summary, resolve_profile
from user_profile.recovery import recover_household


def test_trace_measures_real_spans_and_request_total(monkeypatch):
    import agent.trace as module
    clock = [100.0]
    monkeypatch.setattr(module, 'perf_counter', lambda: clock[0])
    events = []
    trace = Trace(on_step=lambda e: events.append(deepcopy(e)))
    index = trace.start('profile', '读取画像')
    assert events[-1]['duration_ms'] is None
    clock[0] += 0.123
    trace.finish(index)
    assert trace.steps[0]['duration_ms'] == pytest.approx(123)
    assert events[0]['id'] == events[1]['id']
    trace.add('done', '回答完成')
    assert trace.steps[-1]['elapsed_ms'] == pytest.approx(123)
    assert trace.steps[-1]['timing_kind'] == 'event'
    trace.finish(index)  # Already-finished spans must retain the measured duration.
    assert trace.steps[0]['duration_ms'] == pytest.approx(123)


@pytest.fixture
def jev(monkeypatch):
    import httpx
    import agent.routing.jev as module
    import agent.routing.router as routing
    monkeypatch.setenv('UNDERSTANDING_MODE', 'hybrid')
    monkeypatch.setenv('LLM_MOCK', 'false')
    monkeypatch.setenv('JEV_ROUTING_MODE', 'active')
    monkeypatch.setenv('JEV_PROVIDER', 'openrouter')
    monkeypatch.setenv('JEV_MODEL', 'typesafe/jev-1.13')
    monkeypatch.setenv('JEV_MIN_CONFIDENCE', '0.8')
    monkeypatch.setenv('OPENROUTER_API_KEY', 'test-key-not-real')
    monkeypatch.setattr(routing, '_fast_classifier', lambda: None)
    control = {'choice': 'energy_plan', 'confidence': .96, 'status': 200}
    calls = []
    client = httpx.Client
    def request(req):
        calls.append(req)
        if control.get('malformed'):
            return httpx.Response(200, text='not json')
        choice = control['choice']
        return httpx.Response(control['status'], json={'answers': {'route': {
            'type': 'choice', 'choice': choice, 'confidence': control['confidence'],
            'probabilities': {key: float(key == choice) for key in module.CRITERIA}}}})
    monkeypatch.setattr(module.httpx, 'Client', lambda **kwargs: client(
        transport=httpx.MockTransport(request), **kwargs))
    return calls, control


@pytest.mark.parametrize('text,choice,domain,state', [
    ('给我个性化定制家庭节能计划', 'energy_plan', 'energy', {}),
    ('根据当前的画像给出个性化家庭节能策略', 'energy_plan', 'energy', {}),
    ('帮我降低电费', 'energy_plan', 'energy', {'active_domain': 'energy'}),
    ('从北京站到故宫怎么走', 'travel_plan', 'travel', {}),
    ('帮我规划低碳出行', 'travel_plan', 'travel', {}),
    ('明天换地铁，沿用刚才目的地', 'travel_plan', 'travel',
        {'active_domain': 'travel', 'recent': [{'role': 'user', 'content': '从车站到博物馆'}]}),
])
def test_jev_enhances_both_main_tasks_and_is_visible(jev, text, choice, domain, state):
    calls, control = jev
    control['choice'] = choice
    trace = Trace()
    demand = Router(IntentRecognizer(), trace=trace).understand(text, state)
    assert (demand.source, demand.domain, demand.act) == ('jev', domain, 'plan')
    assert len(calls) == 1 and demand.routing['applied'] is True
    assert any(e['status'] == 'done' and '采用 Jev' in e.get('detail', {}).get('summary', '') for e in trace.steps)
    assert any(e.get('detail', {}).get('executed') is True for e in trace.steps)
    assert all(e['duration_ms'] is not None for e in trace.steps)


@pytest.mark.parametrize('failure', ['low_confidence', 'http_402', 'conflict'])
def test_jev_fallback_keeps_explicit_request_and_reports_why(jev, failure):
    _, control = jev
    if failure == 'low_confidence': control['confidence'] = .56
    if failure == 'http_402': control['status'] = 402
    if failure == 'conflict': control['choice'] = 'travel_plan'
    trace = Trace()
    demand = Router(IntentRecognizer(), trace=trace).understand('给我个性化定制家庭节能计划')
    assert (demand.source, demand.domain, demand.act) == ('rules', 'energy', 'plan')
    assert demand.routing['outcome'] == ('rule_conflict' if failure == 'conflict' else failure)
    assert demand.routing['applied'] is False and trace.steps[-1]['status'] != 'running'
    assert trace.steps[-1]['detail']['executed'] is True
def test_jev_malformed_response_emits_attempted_failure(jev):
    calls, control = jev
    control['malformed'] = True
    events = []
    trace = Trace(on_step=lambda e: events.append(deepcopy(e)))
    demand = Router(IntentRecognizer(), trace=trace).understand('给我个性化定制家庭节能计划')
    assert len(calls) == 1
    assert demand.source == 'rules'
    assert demand.routing['outcome'] == 'invalid_response_or_config'
    assert demand.routing['applied'] is False
    step = trace.steps[-1]
    assert step['status'] == 'skipped'
    assert step['detail']['executed'] is True
    assert step['detail']['outcome'] == 'invalid_response_or_config'
    assert step['detail']['applied'] is False
    assert events[-1] == step
    assert any(e['id'] == step['id'] and e['status'] == 'running' for e in events)

def test_rules_mode_records_no_jev_invocation(jev, monkeypatch):
    calls, _ = jev
    monkeypatch.setenv('UNDERSTANDING_MODE', 'rules')
    trace = Trace()
    assert Router(IntentRecognizer(), trace=trace)._jev('test', {}) is None
    assert not calls
    assert trace.steps[-1]['detail']['executed'] is False

def test_global_shadow_does_not_apply_jev_to_explicit_plan(jev, monkeypatch):
    monkeypatch.setenv('UNDERSTANDING_MODE', 'shadow')
    trace = Trace()
    demand = Router(IntentRecognizer(), trace=trace).understand('给我个性化定制家庭节能计划')
    assert (demand.source, demand.domain, demand.act) == ('rules', 'energy', 'plan')
    assert demand.routing['outcome'] == 'shadow'
    assert demand.routing['applied'] is False and trace.steps[-1]['status'] == 'skipped'


def test_personalization_context_refreshes_household_and_retains_provenance(tmp_path):
    from db.connection import close_all
    from user_profile.user_profile import UserProfileManager
    manager = UserProfileManager(tmp_path / 'profiles.db')
    try:
        manager.create_profile('synthetic')
        assert manager.get_personalization_context('synthetic')['household_summary']['missing_fields']
        with sqlite3.connect(manager.db_path) as db:
            main = json.loads(db.execute('SELECT profile_data FROM user_profiles').fetchone()[0])
            main['behavior_profile']['home_energy_usage'] = {'family_size': 5, 'city': 'chongqing',
                'appliances': ['fridge'], 'monthly_electricity_bill': 300, '_evidence': {
                    'family_size': {'source': 'legacy_account_recovery', 'value': 5}}}
            db.execute('UPDATE user_profiles SET profile_data=?', (json.dumps(main),))
        context = manager.get_personalization_context('synthetic')
        summary = context['household_summary']
        assert summary['missing_fields'] == []
        assert all(value in summary['summary'] for value in ['5人家庭', '重庆', '冰箱', '300', '历史'])
        assert context['primary_interests'] == []
        assert manager.get_profile('synthetic')['basic_info']['family_type'] is None
    finally:
        close_all()


def setup_environment(directory, uid, account='stable-account', main=None, household=None):
    directory.mkdir()
    with sqlite3.connect(directory / 'accounts.db') as db:
        db.executescript('CREATE TABLE accounts(account_id TEXT,username TEXT,is_active INTEGER);'
            'CREATE TABLE account_profiles(account_id TEXT,user_id TEXT);')
        db.execute('INSERT INTO accounts VALUES(?,?,1)', (account, 'synthetic'))
        db.execute('INSERT INTO account_profiles VALUES(?,?)', (account, uid))
    with sqlite3.connect(directory / 'user_profiles.db') as db:
        db.execute('CREATE TABLE user_profiles(user_id TEXT PRIMARY KEY,profile_data TEXT,updated_at TEXT)')
        profile = main or {'user_id': uid, 'basic_info': {}, 'behavior_profile': {},
                          'eco_profile': {'primary_interests': ['low_carbon_travel']}}
        db.execute('INSERT INTO user_profiles VALUES(?,?,?)', (uid, json.dumps(profile), 'old'))
    with sqlite3.connect(directory / 'households.db') as db:
        db.execute('CREATE TABLE household_profiles(user_id TEXT PRIMARY KEY,profile_json TEXT,delegation_level INTEGER,updated_at TEXT)')
        if household:
            db.execute('INSERT INTO household_profiles VALUES(?,?,2,?)', (uid, json.dumps(household), 'old'))


@pytest.fixture
def environments(tmp_path):
    source, target = tmp_path / 'legacy', tmp_path / 'development'
    setup_environment(source, 'old-id', household={'user_id': 'old-id', 'family_size': 5,
        'city': 'chongqing', 'appliances': ['ac', 'fridge', 'led_lights'],
        'monthly_electricity_bill': 300, 'uses_gas': False})
    setup_environment(target, 'new-id')
    return source, target


def read_profile(directory, uid='new-id'):
    with sqlite3.connect(directory / 'user_profiles.db') as db:
        return json.loads(db.execute('SELECT profile_data FROM user_profiles WHERE user_id=?', (uid,)).fetchone()[0])


def test_account_recovery_preview_backup_identity_and_idempotency(environments, tmp_path):
    source, target = environments
    before = read_profile(target)
    preview = recover_household(source, target, 'synthetic')
    assert preview['changed_fields'] and preview['applied'] is False
    assert read_profile(target) == before
    result = recover_household(source, target, 'synthetic', apply=True, backup_root=tmp_path / 'backups')
    assert result['applied'] is True and result['target_user_id'] == 'new-id'
    backup = Path(result['backup_directory'])
    assert read_profile(backup) == before
    restored = read_profile(target)
    assert restored['eco_profile'] == before['eco_profile']
    profile, sources = resolve_profile('new-id', restored)
    assert profile.family_size == 5 and profile.city == 'chongqing'
    assert profile.appliances == ['空调', '冰箱', 'LED灯'] and profile.uses_gas is False
    assert '历史' in sources['family_size']
    summary = profile_read_summary('new-id', restored)
    assert '5人家庭' in summary['summary'] and '重庆' in summary['summary']
    assert summary['missing_fields'] == []
    with sqlite3.connect(target / 'user_profiles.db') as db:
        assert db.execute('SELECT source,status FROM profile_fact_evidence WHERE field=?', ('family_size',)).fetchone() == ('legacy_account_recovery', 'unconfirmed')
    assert recover_household(source, target, 'synthetic', apply=True)['changed_fields'] == []
    assert read_profile(source, 'old-id')['user_id'] == 'old-id'


def test_recovery_preserves_current_values_and_explicit_clears(environments):
    source, target = environments
    main = read_profile(target)
    main['behavior_profile']['home_energy_usage'] = {'family_size': 2, 'appliances': [],
        'monthly_electricity_bill': 0, 'city': None}
    with sqlite3.connect(target / 'user_profiles.db') as db:
        db.execute('UPDATE user_profiles SET profile_data=?', (json.dumps(main),))
    result = recover_household(source, target, 'synthetic', apply=True)
    usage = read_profile(target)['behavior_profile']['home_energy_usage']
    assert usage['family_size'] == 2 and usage['appliances'] == [] and usage['city'] is None
    assert usage['monthly_electricity_bill'] == 0 and 'family_size' not in result['changed_fields']


def test_recovery_refuses_other_account(environments):
    source, target = environments
    with sqlite3.connect(target / 'accounts.db') as db:
        db.execute("UPDATE accounts SET account_id='different'")
        db.execute("UPDATE account_profiles SET account_id='different'")
    with pytest.raises(ValueError, match='identity_mismatch'):
        recover_household(source, target, 'synthetic', apply=True)


def test_recovery_rolls_back_on_failure(environments, monkeypatch, tmp_path):
    source, target = environments
    from user_profile.graph_store import SQLiteGraphStore
    before = read_profile(target)
    monkeypatch.setattr(SQLiteGraphStore, 'sync', lambda *args: (_ for _ in ()).throw(RuntimeError('synthetic failure')))
    with pytest.raises(RuntimeError):
        recover_household(source, target, 'synthetic', apply=True, backup_root=tmp_path / 'backups')
    assert read_profile(target) == before

def test_jev_missing_key_is_not_executed(jev, monkeypatch):
    calls, _ = jev
    monkeypatch.delenv('OPENROUTER_API_KEY', raising=False)
    trace = Trace()
    assert Router(IntentRecognizer(), trace=trace)._jev('test', {}) is None
    assert not calls
    detail = trace.steps[-1]['detail']
    assert detail['outcome'] == 'missing_key'
    assert detail['executed'] is False
    assert detail['applied'] is False

@pytest.mark.parametrize('case', ['low_confidence', 'malformed'])
def test_jev_details_survive_durable_stream(jev, tmp_path, case, monkeypatch):
    import threading
    from types import SimpleNamespace
    from server.stream_runs import StreamRunStore, execute_run
    calls, control = jev
    if case == 'low_confidence':
        control['confidence'] = .56
    else:
        control['malformed'] = True
    class Agent:
        def chat_enhanced(self, user_id, message, conversation_id=None, trace=None, **kwargs):
            Router(IntentRecognizer(), trace=trace).understand(message)
            return SimpleNamespace(message='ok', conversation_id='test', intent='react', suggestions=[], knowledge_refs=[], timestamp=None, recommendations=[], tool_result=None, personalization_info={}, profile_updates={}, trace=[])
    store = StreamRunStore(db_path=tmp_path / 'stream.db')
    request = {'message': '给我个性化定制家庭节能方案'}
    stream_id, _ = store.start_run('u_test', 'run_test', request)
    execute_run(stream_id, 'u_test', request, Agent(), threading.Event(), store=store)
    assert store.get_run(stream_id)['status'] == 'done'
    events = [e['data'] for e in store.events_since(stream_id, 0) if e['type'] == 'status']
    expected = 'low_confidence' if case == 'low_confidence' else 'invalid_response_or_config'
    terminal = next(e for e in events if (e.get('detail') or {}).get('outcome') == expected)
    assert terminal['status'] == 'skipped'
    assert terminal['detail']['executed'] is True
    assert terminal['detail']['applied'] is False
    assert any(e.get('id') == terminal['id'] and e['status'] == 'running' for e in events)
    assert len(calls) == 1
    from io import BytesIO
    import json
    import server.stream_runs as stream_module
    from server.router import get_registry, reset_registry
    from server.routers import register_all_routes
    monkeypatch.setattr(stream_module, '_store', store)
    reset_registry()
    register_all_routes(get_registry())
    route = get_registry().find('GET', f'/api/runs/{stream_id}/events')
    assert route is not None
    output = BytesIO()
    handler = SimpleNamespace(path=f'/api/runs/{stream_id}/events?after=0', headers={'Accept': 'text/event-stream'}, current_user={'user_id': 'u_test'}, wfile=output, send_response=lambda status: None, send_header=lambda key, value: None, end_headers=lambda: None)
    route.handler(handler)
    frames = output.getvalue().decode('utf-8').split('\n\n')
    data = [json.loads(line[6:]) for frame in frames if '\nevent: status\n' in frame for line in frame.splitlines() if line.startswith('data: ')]
    assert terminal in data
    assert any(item.get('id') == terminal['id'] and item.get('status') == 'running' for item in data)
    assert frames[-2].startswith('event: end\n')
    seqs = [int(frame.splitlines()[0][4:]) for frame in frames if frame.startswith('id: ')]
    assert seqs == [event['seq'] for event in store.events_since(stream_id, 0)]
    assert len(seqs) > 1
    handler.wfile = BytesIO()
    handler.headers['Last-Event-ID'] = str(seqs[-2])
    route.handler(handler)
    replay = handler.wfile.getvalue().decode('utf-8').split('\n\n')
    assert [int(frame.splitlines()[0][4:]) for frame in replay if frame.startswith('id: ')] == seqs[-1:]
    assert len(calls) == 1