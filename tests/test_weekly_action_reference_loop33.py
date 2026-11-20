"""Frozen weekly actions and correctable self-reports; never measured outcomes."""
from contextlib import closing
from copy import deepcopy
from datetime import date, timedelta
import json
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
from types import SimpleNamespace

import pytest

from agent.energy.models import EnergyAction, EnergyPlan, HouseholdProfile
from agent.energy.weekly import WeeklyEnergy

ROOT = Path(__file__).resolve().parents[1]
DAY = date(2026, 11, 2)


def plan(identity='plan-a', user='alice'):
    actions = [EnergyAction(id=key, category='electricity', title='合成行动'+key,
        description='按说明书检查', estimated_saving_kwh=0, estimated_saving_cny=0,
        estimated_saving_co2_kg=0, difficulty=1, when_to_do='随时', source_ref='appliance:synthetic')
        for key in ('a', 'b', 'c')]
    return EnergyPlan(identity, user, HouseholdProfile(user), actions, 0, 0, '2026-11-02', 'draft')


@pytest.fixture
def storage(tmp_path, monkeypatch):
    import agent.energy.weekly as weekly
    import agent.energy.household_store as hs
    db = tmp_path / 'households.db'
    original = sqlite3.connect
    def connect(database, *args, **kwargs):
        assert Path(database).resolve().is_relative_to(tmp_path.resolve()), 'database left synthetic directory'
        return original(database, *args, **kwargs)
    monkeypatch.setattr(sqlite3, 'connect', connect)
    def denied(*a, **k):
        pytest.fail('uncontrolled network')
    monkeypatch.setattr(socket, 'create_connection', denied)
    monkeypatch.setattr(socket.socket, 'connect', denied)
    monkeypatch.setattr(weekly, 'HOUSEHOLDS_DB', db)
    connections = []
    def connection():
        conn = sqlite3.connect(db); conn.row_factory = sqlite3.Row; connections.append(conn)
        return conn
    monkeypatch.setattr(hs, '_get_conn', connection)
    with closing(connection()) as conn:
        conn.execute('CREATE TABLE household_plans (plan_id TEXT PRIMARY KEY, user_id TEXT, variant_id TEXT, plan_json TEXT, status TEXT, created_at TEXT)')
        conn.commit()
    try:
        yield SimpleNamespace(db=db, service=WeeklyEnergy(db), hs=hs, connection=connection)
    finally:
        for conn in connections:
            conn.close()


def routes():
    from server.routers.energy import register_energy_routes
    registry = {}
    register_energy_routes(SimpleNamespace(add_route=lambda method, path, fn, **kw: registry.update({(method, path): (fn, kw)})))
    def call(method, path, data=None, user='alice'):
        handler = SimpleNamespace(command=method, path=path, current_user={'user_id':user})
        handler.send_json = lambda value: setattr(handler, 'result', value)
        fn, options = registry[method, path]
        assert options['auth_required'] is True
        fn(handler, data or {})
        return handler.result
    return call


def row(storage):
    with closing(storage.service._conn()) as conn:
        return dict(conn.execute('SELECT * FROM energy_weeks WHERE user_id=?', ('alice',)).fetchone())


def test_new_week_has_persisted_frozen_action_instances(storage):
    p = plan(); original = deepcopy(p.to_dict())
    week = storage.service.start('alice', p, ['c', 'a'], DAY)['week']
    selection = week['weekly_selection']
    assert week['selection_status'] == 'linked'
    assert [x['source_position'] for x in selection['action_refs']] == [3, 1]
    assert [x['selected_position'] for x in selection['action_refs']] == [1, 2]
    assert week['actions'] == [original['actions'][2], original['actions'][0]]
    stored = json.loads(row(storage)['plan_json'])
    assert stored['weekly_selection'] == selection
    assert WeeklyEnergy(storage.db).get('alice', DAY)['week'] == week
    assert p.to_dict() == original and week['verified_savings'] is None


def test_http_week_rejects_canonical_row_owner_mismatched_with_json(storage):
    from server.errors import APIError
    p = plan()
    assert storage.hs.save_plan_variant('bob', p)
    call = routes()
    with pytest.raises(APIError):
        call('POST', '/api/energy/week', {'plan_id':p.id, 'action_ids':['a'], 'user_id':'bob'})
    assert storage.service.get('alice')['week'] is None


def selection(week):
    return week['weekly_selection']['action_refs'][0]


def mutate_row(storage, column, transform):
    old = row(storage)
    value = json.loads(old[column]); transform(value)
    with closing(storage.service._conn()) as conn:
        conn.execute(f'UPDATE energy_weeks SET {column}=? WHERE user_id=?', (json.dumps(value, ensure_ascii=False), 'alice'))
        conn.commit()


def test_active_week_reuses_original_selection_even_if_new_source_changes(storage):
    week = storage.service.start('alice', plan(), ['c', 'a'], DAY)['week']
    stored = row(storage)
    replacement = plan('plan-b'); replacement.actions[2].description = '另一版本'
    assert storage.service.start('alice', replacement, ['c', 'a'], DAY)['week'] == week
    assert row(storage) == stored
    for ids in (['a', 'c'], ['b'], ['a', 'a']):
        with pytest.raises(ValueError):
            storage.service.start('alice', replacement, ids, DAY)
    assert row(storage) == stored


def test_new_week_new_instance_and_exact_history_preserved(storage):
    p = plan()
    first = storage.service.start('alice', p, ['a'], DAY)['week']
    storage.service.feedback('alice', first['week_id'], 'a', 'partial', 'comfort', today=DAY)
    original = row(storage)
    second = storage.service.start('alice', p, ['a'], DAY + timedelta(days=7))['week']
    assert selection(first)['instance_id'] != selection(second)['instance_id']
    assert selection(first)['action_sha256'] == selection(second)['action_sha256']
    with closing(storage.service._conn()) as conn:
        history = conn.execute('SELECT snapshot_json FROM energy_week_history').fetchone()[0]
    assert json.loads(history) == original
    with pytest.raises(ValueError):
        storage.service.feedback('alice', first['week_id'], 'a', 'full', today=DAY)
    assert second['entries'] == []


def test_feedback_is_linked_correctable_and_not_measurement(storage):
    week = storage.service.start('alice', plan(), ['a'], DAY)['week']
    first = storage.service.feedback('alice', week['week_id'], 'a', 'full', 'unsupported', today=DAY)['week']
    entry = first['entries'][0]
    assert entry['action_ref'] == selection(week) and entry['reference_origin'] == 'server_resolved'
    assert storage.service.exclusions('alice') == ['a']
    corrected = storage.service.feedback('alice', week['week_id'], 'a', 'none', 'forgot', today=DAY,
                                         action_ref=selection(week))['week']
    assert corrected['record_count'] == 1 and corrected['active_days'] == 0
    assert corrected['entries'][0]['reference_origin'] == 'client_reference'
    assert corrected['entries'][0]['action_ref'] == entry['action_ref']
    assert storage.service.exclusions('alice') == []
    assert corrected['measurement_status'] == 'self_reported' and corrected['verified_savings'] is None
    assert '不能确认实际节能量' in corrected['summary']


@pytest.mark.parametrize('case', ['null', 'extra', 'schema_bool', 'schema_float', 'selected_bool', 'source_float',
    'week', 'plan', 'instance', 'action', 'action_hash', 'actions_hash', 'position', 'other_member', 'other_week'])
def test_wrong_explicit_reference_is_rejected_before_write(storage, case):
    week = storage.service.start('alice', plan(), ['a', 'b'], DAY)['week']
    ref = deepcopy(selection(week))
    if case == 'null': ref = None
    elif case == 'extra': ref['private'] = 'synthetic-never-echo'
    elif case == 'schema_bool': ref['schema_version'] = True
    elif case == 'schema_float': ref['schema_version'] = 1.0
    elif case == 'selected_bool': ref['selected_position'] = True
    elif case == 'source_float': ref['source_position'] = 1.0
    elif case == 'week': ref['week_id'] = 'week-' + 'a'*32
    elif case == 'plan': ref['plan_id'] = 'plan-other'
    elif case == 'instance': ref['instance_id'] = 'action-' + 'a'*32
    elif case == 'action': ref['action_id'] = 'b'
    elif case == 'action_hash': ref['action_sha256'] = 'A'*64
    elif case == 'actions_hash': ref['actions_sha256'] = '0'*64
    elif case == 'position': ref['source_position'] = 3
    elif case == 'other_member': ref = deepcopy(week['weekly_selection']['action_refs'][1])
    elif case == 'other_week':
        other = storage.service.start('bob', plan(user='bob'), ['a'], DAY)['week']
        ref = deepcopy(selection(other))
    before = row(storage)
    with pytest.raises(ValueError):
        storage.service.feedback('alice', week['week_id'], 'a', 'full', today=DAY, action_ref=ref)
    assert row(storage) == before


def test_legacy_week_is_read_without_rewrite_or_invented_reference(storage):
    week = storage.service.start('alice', plan(), ['a'], DAY)['week']
    mutate_row(storage, 'plan_json', lambda value: value.pop('weekly_selection'))
    stored = row(storage)
    old = storage.service.get('alice', DAY)['week']
    assert old['selection_status'] == 'legacy' and 'weekly_selection' not in old
    assert row(storage) == stored
    with pytest.raises(ValueError):
        storage.service.feedback('alice', week['week_id'], 'a', 'full', today=DAY, action_ref=None)
    response = storage.service.feedback('alice', week['week_id'], 'a', 'partial', 'already', today=DAY)['week']
    assert response['entries'][0]['reference_status'] == 'unlinked_legacy'
    assert 'action_ref' not in response['entries'][0]
    assert 'weekly_selection' not in json.loads(row(storage)['plan_json'])
    assert storage.service.exclusions('alice') == ['a']


@pytest.mark.parametrize('case', ['schema_bool', 'actions_hash', 'source_count_float', 'action_changed', 'null', 'extra'])
def test_corrupt_optional_selection_keeps_reports_but_refuses_new_feedback(storage, case):
    week = storage.service.start('alice', plan(), ['a'], DAY)['week']
    storage.service.feedback('alice', week['week_id'], 'a', 'full', 'unsupported', today=DAY)
    def corrupt(value):
        if case == 'schema_bool': value['weekly_selection']['schema_version'] = True
        elif case == 'actions_hash': value['weekly_selection']['actions_sha256'] = '0'*64
        elif case == 'source_count_float': value['weekly_selection']['source_action_count'] = 3.0
        elif case == 'action_changed': value['actions'][0]['description'] = 'changed after freeze'
        elif case == 'null': value['weekly_selection'] = None
        elif case == 'extra': value['weekly_selection']['private'] = 'synthetic-never-echo'
    mutate_row(storage, 'plan_json', corrupt)
    before = row(storage)
    response = storage.service.get('alice', DAY)['week']
    assert response['selection_status'] == 'invalid' and 'weekly_selection' not in response
    assert response['actions'] and response['entries'][0]['level'] == 'full'
    assert response['entries'][0]['reference_status'] == 'invalid_selection'
    assert 'action_ref' not in response['entries'][0]
    assert storage.service.exclusions('alice') == []
    with pytest.raises(ValueError):
        storage.service.feedback('alice', week['week_id'], 'a', 'none', today=DAY)
    assert row(storage) == before


def test_bad_entry_reference_is_not_echoed_or_used_as_exclusion(storage):
    week = storage.service.start('alice', plan(), ['a'], DAY)['week']
    storage.service.feedback('alice', week['week_id'], 'a', 'full', 'unsupported', today=DAY)
    def corrupt(value):
        entry = next(iter(value.values()))
        entry['action_ref']['schema_version'] = 1.0
        entry['action_ref']['private'] = 'synthetic-never-echo'
        entry['private'] = 'synthetic-never-echo'
    mutate_row(storage, 'feedback_json', corrupt)
    result = storage.service.get('alice', DAY)['week']
    assert result['entries'][0]['reference_status'] == 'invalid_reference'
    assert result['record_count'] == 1 and result['active_days'] == 1
    assert 'synthetic-never-echo' not in json.dumps(result)
    assert storage.service.exclusions('alice') == []


@pytest.mark.parametrize('kind', ['selection', 'entry'])
def test_unlinked_invalid_reports_do_not_claim_they_will_exclude_next_plan(storage, kind):
    week = storage.service.start('alice', plan(), ['a'], DAY)['week']
    storage.service.feedback('alice', week['week_id'], 'a', 'full', 'unsupported', today=DAY)
    if kind == 'selection':
        mutate_row(storage, 'plan_json', lambda value: value.update(weekly_selection=None))
    else:
        def corrupt(value): next(iter(value.values()))['action_ref'] = None
        mutate_row(storage, 'feedback_json', corrupt)
    result = storage.service.get('alice', DAY)['week']
    assert storage.service.exclusions('alice') == []
    assert not any('会从下一次建议中暂时排除' in text for text in result['next_week_suggestions'])
    assert any('暂不用于自动排除' in text for text in result['next_week_suggestions'])


def test_earlier_barrier_does_not_override_later_corrected_action(storage):
    week = storage.service.start('alice', plan(), ['a'], DAY)['week']
    storage.service.feedback('alice', week['week_id'], 'a', 'full', 'unsupported', today=DAY)
    result = storage.service.feedback('alice', week['week_id'], 'a', 'full', 'forgot', today=DAY+timedelta(days=1))['week']
    assert result['record_count'] == 2 and result['barriers']['unsupported'] == 1
    assert storage.service.exclusions('alice') == []
    assert not any('会从下一次建议中暂时排除' in text for text in result['next_week_suggestions'])


def test_old_binary_unlinked_feedback_remains_legacy_without_backfill(storage):
    week = storage.service.start('alice', plan(), ['a'], DAY)['week']
    storage.service.feedback('alice', week['week_id'], 'a', 'full', 'already', today=DAY)
    def remove(value):
        entry = next(iter(value.values())); entry.pop('action_ref'); entry.pop('reference_origin')
    mutate_row(storage, 'feedback_json', remove)
    stored = row(storage)
    result = storage.service.get('alice', DAY)['week']
    assert result['selection_status'] == 'linked' and result['entries'][0]['reference_status'] == 'unlinked_legacy'
    assert storage.service.exclusions('alice') == ['a'] and row(storage) == stored


@pytest.mark.parametrize('failure', ['ambiguous_id', 'nonfinite', 'oversized', 'insert_abort', 'commit_error'])
def test_new_week_failure_rolls_back_old_week_and_archive(storage, monkeypatch, failure):
    p = plan(); storage.service.start('alice', p, ['a'], DAY)
    stored = row(storage)
    if failure == 'ambiguous_id': p.actions.append(deepcopy(p.actions[0]))
    elif failure == 'nonfinite': p.actions[0].estimated_saving_cny = float('nan')
    elif failure == 'oversized': p.actions[0].description = 'x' * (129*1024)
    elif failure == 'insert_abort':
        with closing(storage.service._conn()) as conn:
            conn.execute("CREATE TRIGGER reject_week BEFORE INSERT ON energy_weeks BEGIN SELECT RAISE(ABORT, 'controlled abort'); END")
            conn.commit()
    elif failure == 'commit_error':
        original = storage.service._conn
        class RejectCommit:
            def __init__(self): self.conn = original()
            def execute(self, *a): return self.conn.execute(*a)
            def commit(self): raise sqlite3.OperationalError('controlled commit failure')
            def close(self): self.conn.close()
        monkeypatch.setattr(storage.service, '_conn', RejectCommit)
    with pytest.raises((ValueError, sqlite3.DatabaseError)):
        storage.service.start('alice', p, ['a'], DAY + timedelta(days=7))
    assert row(storage) == stored
    with closing(storage.service._conn()) as conn:
        assert conn.execute('SELECT COUNT(*) FROM energy_week_history').fetchone()[0] == 0


@pytest.mark.parametrize('operation', ['start', 'feedback'])
def test_response_matches_own_commit_even_if_next_week_commits_immediately(storage, monkeypatch, operation):
    p = plan(); service = storage.service; original = service._conn
    if operation == 'feedback': first = service.start('alice', p, ['a'], DAY)['week']
    class AdvanceOnCommit:
        def __init__(self): self.conn = original()
        def execute(self, *a): return self.conn.execute(*a)
        def commit(self):
            self.conn.commit()
            WeeklyEnergy(storage.db).start('alice', plan('next-plan'), ['a'], DAY + timedelta(days=7))
        def close(self): self.conn.close()
    monkeypatch.setattr(service, '_conn', AdvanceOnCommit)
    if operation == 'start': result = service.start('alice', p, ['a'], DAY)['week']
    else: result = service.feedback('alice', first['week_id'], 'a', 'full', today=DAY)['week']
    latest = WeeklyEnergy(storage.db).get('alice', DAY + timedelta(days=7))['week']
    assert result['plan_id'] == 'plan-a' and latest['plan_id'] == 'next-plan'
    assert result['week_id'] != latest['week_id']
    assert selection(result)['week_id'] == result['week_id']
    if operation == 'feedback': assert result['entries'][0]['action_ref'] == selection(result)


def test_cold_process_reads_same_instances(storage):
    first = storage.service.start('alice', plan(), ['b', 'a'], DAY)['week']
    code = "import sys,json;sys.path.insert(0,sys.argv[2]);from agent.energy.weekly import WeeklyEnergy;from datetime import date;print(json.dumps(WeeklyEnergy(sys.argv[1]).get('alice',date(2026,11,2))))"
    result = subprocess.run([sys.executable, '-c', code, str(storage.db), str(ROOT/'src')], capture_output=True, text=True, encoding='utf-8', timeout=20)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['week'] == first


def test_http_reference_presence_identity_and_json_plan_id(storage):
    from server.errors import APIError
    p = plan(); assert storage.hs.save_plan_variant('alice', p)
    call = routes()
    week = call('POST', '/api/energy/week', {'plan_id':p.id, 'action_ids':['b', 'a'], 'user_id':'bob'})['week']
    data = dict(week_id=week['week_id'], action_id='b', level='partial', user_id='bob', action_ref=selection(week))
    result = call('POST', '/api/energy/week/feedback', data)['week']
    assert result['entries'][0]['reference_origin'] == 'client_reference'
    stored = row(storage)
    for user, ref in [('alice', None), ('bob', selection(week))]:
        with pytest.raises(APIError):
            call('POST', '/api/energy/week/feedback', {**data, 'action_ref':ref}, user=user)
    assert row(storage) == stored
    assert call('GET', '/api/energy/week', user='bob')['week'] is None
    other = plan('stored-id'); assert storage.hs.save_plan_variant('alice', other)
    with closing(storage.connection()) as conn:
        payload = other.to_dict(); payload['id'] = 'different-json-id'
        conn.execute('UPDATE household_plans SET plan_json=? WHERE plan_id=?', (json.dumps(payload), other.id)); conn.commit()
    with pytest.raises(APIError):
        call('POST', '/api/energy/week', {'plan_id':other.id, 'action_ids':['a']})


def test_activation_failure_does_not_erase_committed_week(storage, monkeypatch):
    from server.errors import APIError
    p = plan(); assert storage.hs.save_plan_variant('alice', p)
    monkeypatch.setattr(storage.hs, 'save_plan_variant', lambda *a, **k: False)
    with pytest.raises(APIError):
        routes()('POST', '/api/energy/week', {'plan_id':p.id, 'action_ids':['a']})
    week = storage.service.get('alice')['week']
    assert week['selection_status'] == 'linked' and week['plan_id'] == p.id


def node(code, value):
    result = subprocess.run(['node', '-e', code, json.dumps(value, ensure_ascii=False)],
                            capture_output=True, text=True, encoding='utf-8', timeout=15)
    assert result.returncode == 0, result.stderr


def test_portal_shortcut_uses_same_plan_and_server_reference(storage):
    week = storage.service.start('alice', plan(), ['a'], DAY)['week']
    text = (ROOT/'web/energy.html').read_text(encoding='utf-8')
    source = text[text.index('function weeklyFeedbackPayload('):text.index('/* ========== 今日卡')]
    node('const assert=require("assert/strict"),window={},calls=[],notices=[]; let refreshed=0;'
         'function loadWeek(){refreshed++;} function showNotice(k,v){notices.push(v);}'
         'const week=JSON.parse(process.argv[1]); function req(method,path,body){calls.push({method,path,body});return Promise.resolve({json:method==="GET"?{week}:{ok:true}});}\n'+source+'''
         (async()=>{
           const event=id=>({stopPropagation(){},currentTarget:{getAttribute:k=>k==='data-act'?'a':id}});
           window.markComplete(event('another-plan'),'full'); await new Promise(setImmediate);
           assert.equal(calls.filter(x=>x.method==='POST').length,0); assert.equal(refreshed,1);
           window.markComplete(event('plan-a'),'partial'); await new Promise(setImmediate);
           const body=calls.find(x=>x.method==='POST').body;
           assert.deepEqual(body.action_ref,week.weekly_selection.action_refs[0]); assert.equal(body.level,'partial');
           const legacy=JSON.parse(JSON.stringify(week)); delete legacy.weekly_selection;legacy.selection_status='legacy';
           assert.ok(!('action_ref' in weeklyFeedbackPayload(legacy,'a','none','forgot')));
           assert.throws(()=>weeklyFeedbackPayload(week,'b','none','none'));
           week.weekly_selection.action_refs[0].schema_version=true;
           assert.throws(()=>weeklyFeedbackPayload(week,'a','none','none'));
         })().catch(e=>{console.error(e);process.exitCode=1;});
         ''', week)


def test_portal_week_controls_post_the_displayed_week_reference(storage):
    week = storage.service.start('alice', plan(), ['a'], DAY)['week']
    text = (ROOT/'web/energy.html').read_text(encoding='utf-8')
    helper = text[text.index('function weeklyFeedbackPayload('):text.index('window.markComplete')]
    load = text[text.index('function loadWeek('):text.index('$("reloadWeekBtn")')]
    node('const assert=require("assert/strict"),week=JSON.parse(process.argv[1]),posts=[];'
        'class Element{constructor(tag){this.tag=tag;this.children=[];this.value="";}appendChild(x){this.children.push(x);}append(...xs){this.children.push(...xs);}replaceChildren(){this.children=[];}add(x){this.children.push(x);if(!this.value)this.value=x.value;}setAttribute(){}}'
        'const box=new Element("div"),document={createElement:t=>new Element(t)};const $=()=>box;'
        'function Option(text,value){this.text=text;this.value=value;}function showNotice(){throw Error("unexpected notice");}'
        'function req(method,path,body){if(method==="POST")posts.push(body);return Promise.resolve({json:method==="POST"?{ok:true}:{week}});}\n'+helper+load+'''
        (async()=>{
          await loadWeek(); const action=box.children.find(x=>x.className==='action-item');
          const save=action.children.find(x=>x.tag==='button');save.onclick();await new Promise(setImmediate);
          assert.equal(posts.length,1);assert.equal(posts[0].week_id,week.week_id);
          assert.deepEqual(posts[0].action_ref,week.weekly_selection.action_refs[0]);
          week.selection_status='invalid';await loadWeek();
          assert.equal(box.children.find(x=>x.className==='action-item').children.find(x=>x.tag==='button').disabled,true);
        })().catch(e=>{console.error(e);process.exitCode=1;});
        ''', week)


def test_plan_and_today_buttons_use_actual_plan_identity():
    text = (ROOT/'web/energy.html').read_text(encoding='utf-8')
    source = text[text.index('function renderPlanHtml('):text.index('function weeklyFeedbackPayload(')]
    today = text[text.index('function renderTodayInto('):text.index('/* ========== 统计')]
    node('const assert=require("assert/strict"),safe=v=>String(v??""),planSavingLabel=()=>"暂不合计";\n'+source+today+'''
        const action={id:'a',title:'合成行动',category:'electricity'};
        const html=renderPlanHtml([action],0,0,{},'source-plan');
        assert.equal((html.match(/data-plan="source-plan"/g)||[]).length,3);
        const box={classList:{remove(){}},innerHTML:''};renderTodayInto(box,{plan_id:'today-plan',actions:[action]});
        assert.equal((box.innerHTML.match(/data-plan="today-plan"/g)||[]).length,3);
        ''', {})
