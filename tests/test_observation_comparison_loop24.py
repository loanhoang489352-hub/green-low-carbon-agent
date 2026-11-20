"""Compare acquired public evidence without inferring complete plan changes."""
from copy import deepcopy
import json
import sqlite3
from pathlib import Path
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from tests.test_public_observations_loop23 import journal_case
from tests.test_itinerary_revision_loop20 import observed_work
from tests.test_agent_stage_tasks_loop11 import runtime


def test_two_owned_runs_have_explicit_binding_and_input_comparison(journal_case):
    case=journal_case;case.append()
    case.journal.finish('synthetic-run','synthetic-a','synthetic-chat',status='done',budget={})
    task=deepcopy(case.task);task['version']+=1
    case.store.save('synthetic-a','synthetic-chat',{'active_domain':'travel','task_envelopes':{'travel':task}})
    case.journal.start('right-run','synthetic-a','synthetic-chat')
    case.append(run_id='right-run',task_version=4)
    case.journal.finish('right-run','synthetic-a','synthetic-chat',status='done',budget={})
    result=case.journal.compare_observations('synthetic-a','synthetic-chat','synthetic-run','right-run')
    assert result['comparison_status']=='same_task'
    assert result['left']['task_version']==3 and result['right']['task_version']==4
    assert result['entries'][0]['input_signature_equal'] is True
    assert result['entries'][0]['payload_equal'] is True


def test_real_saved_day_navigation_does_not_imply_deleted_plan_evidence(runtime):
    first=runtime.agent.chat_enhanced('synthetic-a','杭州一日游',start_new=True,command_id='e'*32)
    before=len(runtime.provider.requests),len(runtime.model.calls)
    second=runtime.agent.chat_enhanced('synthetic-a','第1天怎么安排',conversation_id=first.conversation_id,command_id='f'*32)
    assert before==(len(runtime.provider.requests),len(runtime.model.calls))
    from agent.run_journal import RunJournal
    journal=RunJournal(runtime.agent._dialogue_store)
    value=journal.compare_observations('synthetic-a',first.conversation_id,
        first.personalization_info['run']['run_id'],second.personalization_info['run']['run_id'])
    assert value['comparison_status']=='insufficient_observations'
    assert value['right']['binding_status']=='not_observed'
    assert all(row['relation']=='only_left_observed' and row['right']=='not_observed' for row in value['entries'])


@pytest.fixture
def pair(journal_case):
    case=journal_case;case.append();case.append(case.leg)
    case.journal.finish('synthetic-run','synthetic-a','synthetic-chat',status='done',budget={})
    case.journal.start('right-run','synthetic-a','synthetic-chat')
    case.append(run_id='right-run');case.append(case.leg,run_id='right-run')
    def compare(**changes):
        args=dict(user_id='synthetic-a',conversation_id='synthetic-chat',left_run_id='synthetic-run',right_run_id='right-run')
        args.update(changes)
        return case.journal.compare_observations(**args)
    case.compare=compare
    return case


def test_fixed_scope_original_time_segments_and_no_private_metadata(pair):
    value=pair.compare();assert value['scope']=='acquired_public_observations_not_plan_versions'
    assert value['left']['run_status']=='done' and value['right']['run_status']=='running'
    assert value['task_version_equal'] is True
    for entry in value['entries']:
        assert entry['relation']=='both_observed' and entry['payload_equal'] is True
        assert entry['left']['payload']==entry['right']['payload']
        assert entry['left']['payload_sha256']!=entry['right']['payload_sha256']
    leg=next(e['left']['payload'] for e in value['entries'] if e['kind']=='leg')
    assert leg['origin']['verified_at']==pair.leg['origin']['verified_at']
    for before,after in zip(pair.leg['leg']['routes'],leg['routes']):
        assert before['polyline']==after['polyline']
        if 'geometry_segments' in before:assert before['geometry_segments']==after['geometry_segments']
    text=json.dumps(value,ensure_ascii=False)
    for field in ('owner_epoch','claim_token','created_at','address','requested_name','state_revision','budget_json'):
        assert field not in text


def test_self_comparison_outputs_are_independent_of_each_other_and_storage(pair):
    original=pair.compare()
    result=pair.compare(right_run_id='synthetic-run')
    assert all(e['payload_equal'] is True for e in result['entries'])
    entry=next(e for e in result['entries'] if e['kind']=='point')
    entry['left']['payload']['point']['name']='synthetic-mutated'
    assert entry['right']['payload']['point']['name']!='synthetic-mutated'
    assert pair.compare()==original


@pytest.mark.parametrize('changes',[{'user_id':'synthetic-b'},{'conversation_id':'foreign-chat'},
    {'left_run_id':'missing'},{'right_run_id':'missing'},{'left_run_id':'missing','right_run_id':'missing'}])
def test_unknown_or_wrong_scope_returns_no_partial_side(pair,changes):
    assert pair.compare(**changes) is None


@pytest.mark.parametrize('column,value',[('user_id','synthetic-b'),('conversation_id','foreign-chat')])
def test_one_foreign_side_does_not_disclose_owned_side_or_decode_it(pair,column,value):
    with sqlite3.connect(pair.store.path) as conn:
        conn.execute('UPDATE agent_runs SET '+column+'=? WHERE run_id=?',(value,'right-run'))
        conn.execute("UPDATE agent_run_observations SET payload_json='private-invalid' WHERE run_id='synthetic-run'")
    assert pair.compare() is None


@pytest.mark.parametrize('value',[None,True,1,'','x'*81,'invalid id','../path'])
def test_invalid_run_identity_is_rejected_before_database_access(pair,value,monkeypatch):
    monkeypatch.setattr(sqlite3,'connect',lambda *a,**k:pytest.fail('invalid call reached DB'))
    with pytest.raises(ValueError,match='invalid observation comparison run identity'):
        pair.compare(left_run_id=value)


def test_missing_database_and_old_owned_runs_do_not_create_or_migrate(tmp_path):
    from agent.run_journal import RunJournal
    missing=tmp_path/'missing.db';journal=RunJournal(SimpleNamespace(path=missing))
    assert journal.compare_observations('a','c','left','right') is None and not missing.exists()
    old=tmp_path/'old.db'
    with sqlite3.connect(old) as conn:
        conn.execute('CREATE TABLE agent_runs(run_id TEXT,user_id TEXT,conversation_id TEXT,status TEXT)')
        conn.executemany('INSERT INTO agent_runs VALUES(?,?,?,?)',[('left','a','c','done'),('right','a','c','interrupted')])
    before=old.read_bytes()
    result=RunJournal(SimpleNamespace(path=old)).compare_observations('a','c','left','right')
    assert result['comparison_status']=='insufficient_observations' and result['entries']==[]
    assert result['left']['task_id'] is None and result['right']['task_version'] is None
    assert old.read_bytes()==before
    with sqlite3.connect(old) as conn:assert {r[0] for r in conn.execute('SELECT name FROM sqlite_master')}=={'agent_runs'}


def test_reader_uses_query_only_and_never_store_initializer(pair,monkeypatch):
    calls=[];original=sqlite3.connect
    def connect(path,*args,**kwargs):
        assert kwargs.get('uri') is True and str(path).endswith('?mode=ro')
        conn=original(path,*args,**kwargs)
        def authorize(action,*args):
            assert action not in {sqlite3.SQLITE_INSERT,sqlite3.SQLITE_UPDATE,sqlite3.SQLITE_DELETE,
                sqlite3.SQLITE_CREATE_TABLE,sqlite3.SQLITE_CREATE_INDEX,sqlite3.SQLITE_ALTER_TABLE}
            return sqlite3.SQLITE_OK
        conn.set_authorizer(authorize);conn.set_trace_callback(calls.append)
        return conn
    monkeypatch.setattr(sqlite3,'connect',connect)
    monkeypatch.setattr(pair.journal,'_connection',lambda:pytest.fail('schema initializer called'))
    monkeypatch.setattr(pair.store,'_connect',lambda:pytest.fail('store writer called'))
    assert pair.compare()['comparison_status']=='same_task'
    assert any('query_only=ON' in sql for sql in calls) and calls.count('BEGIN')==1


def test_both_sides_share_one_sqlite_snapshot_during_legal_append(journal_case,monkeypatch):
    case=journal_case;case.append();case.journal.start('right-run','synthetic-a','synthetic-chat')
    with sqlite3.connect(case.store.path) as conn:assert conn.execute('PRAGMA journal_mode=WAL').fetchone()[0]=='wal'
    original=sqlite3.connect;fired=[];callback_errors=[]
    event=deepcopy(case.point);event['position']=2;event['point']=deepcopy(case.leg['destination'])
    def connect(*args,**kwargs):
        conn=original(*args,**kwargs)
        if kwargs.get('uri'):
            def trace(sql):
                if sql.startswith('SELECT observation_id,run_id') and not fired:
                    fired.append(True)
                    try:case.append(event,run_id='right-run')
                    except BaseException as error:callback_errors.append(error)
            conn.set_trace_callback(trace)
        return conn
    monkeypatch.setattr(sqlite3,'connect',connect)
    first=case.journal.compare_observations('synthetic-a','synthetic-chat','synthetic-run','right-run')
    assert not callback_errors,callback_errors
    assert fired and first['right']['observation_count']==0 and first['comparison_status']=='insufficient_observations'
    second=case.journal.compare_observations('synthetic-a','synthetic-chat','synthetic-run','right-run')
    assert second['right']['observation_count']==1 and second['comparison_status']=='same_task'


@pytest.mark.parametrize('field,value',[('payload_json','private-invalid'),('payload_sha256','f'*64),
    ('input_signature','f'*64),('task_version',9),('observation_id','forged')])
def test_damaged_records_are_fixed_error_without_partial_comparison(pair,field,value):
    from agent.run_journal import RunJournalUnavailable
    with sqlite3.connect(pair.store.path) as conn:
        conn.execute('UPDATE agent_run_observations SET '+field+'=? WHERE run_id=? AND kind=?',(value,'right-run','point'))
    with pytest.raises(RunJournalUnavailable) as error:pair.compare()
    assert 'private-invalid' not in str(error.value)


def test_bad_run_status_never_becomes_free_text_in_comparison(pair):
    from agent.run_journal import RunJournalUnavailable
    with sqlite3.connect(pair.store.path) as conn:conn.execute("UPDATE agent_runs SET status='private-invalid' WHERE run_id='right-run'")
    with pytest.raises(RunJournalUnavailable) as error:pair.compare()
    assert 'private-invalid' not in str(error.value)


def test_different_tasks_are_not_aligned_by_identical_public_place(pair):
    from agent.travel.observations import encode_observation
    with sqlite3.connect(pair.store.path) as conn:
        conn.row_factory=sqlite3.Row
        for raw in conn.execute("SELECT * FROM agent_run_observations WHERE run_id='right-run'").fetchall():
            event=pair.point if raw['kind']=='point' else pair.leg
            rebuilt=encode_observation('other-task',raw['task_version'],event,run_id='right-run')
            conn.execute('UPDATE agent_run_observations SET task_id=?,payload_sha256=? WHERE observation_id=?',
                ('other-task',rebuilt['payload_sha256'],raw['observation_id']))
    value=pair.compare()
    assert value['comparison_status']=='different_tasks' and value['entries']==[]
    assert value['task_version_equal'] is None


@pytest.mark.parametrize('field,value',[('version',4),('task_id','other-task')])
def test_mixed_binding_run_is_explicitly_incomparable(journal_case,field,value):
    case=journal_case;case.append();task=deepcopy(case.task);task[field]=value
    case.store.save('synthetic-a','synthetic-chat',{'active_domain':'travel','task_envelopes':{'travel':task}})
    event=deepcopy(case.point);event['position']=2;event['point']=deepcopy(case.leg['destination'])
    case.append(event,task_id=task['task_id'],task_version=task['version'])
    case.journal.start('right-run','synthetic-a','synthetic-chat')
    value=case.journal.compare_observations('synthetic-a','synthetic-chat','synthetic-run','right-run')
    assert value['comparison_status']=='mixed_task_bindings' and value['entries']==[]
    assert value['left']['task_id'] is None and value['left']['binding_status']=='mixed_task_bindings'


def test_payload_equality_preserves_canonical_numeric_representation(journal_case):
    case=journal_case;point=deepcopy(case.point);point['point']['lng']=120.0;case.append(point)
    case.journal.start('right-run','synthetic-a','synthetic-chat');point['point']['lng']=120
    case.append(point,run_id='right-run')
    result=case.journal.compare_observations('synthetic-a','synthetic-chat','synthetic-run','right-run')
    assert result['entries'][0]['input_signature_equal'] is True and result['entries'][0]['payload_equal'] is False


def test_changed_input_is_reported_even_when_payload_is_identical(journal_case):
    case=journal_case;case.append();case.journal.start('right-run','synthetic-a','synthetic-chat')
    point=deepcopy(case.point);point['signature']='f'*64;case.append(point,run_id='right-run')
    value=case.journal.compare_observations('synthetic-a','synthetic-chat','synthetic-run','right-run')
    entry=value['entries'][0]
    assert entry['input_relation']=='different_inputs' and entry['input_signature_equal'] is False
    assert entry['payload_equal'] is True


def test_oversized_stored_payload_is_rejected_before_decode(pair,monkeypatch):
    from agent.travel import observations
    from agent.run_journal import RunJournalUnavailable
    with sqlite3.connect(pair.store.path) as conn:
        conn.execute("UPDATE agent_run_observations SET payload_json=? WHERE run_id='right-run'",('x'*(observations.MAX_RECORD_BYTES+1),))
    def decode(row):
        assert row['run_id']!='right-run','oversized payload reached decoder'
        return original(row)
    original=observations.decode_observation;monkeypatch.setattr(observations,'decode_observation',decode)
    with pytest.raises(RunJournalUnavailable):pair.compare()


def test_total_payload_size_is_not_silently_truncated(pair,monkeypatch):
    from agent.travel import observations
    from agent.run_journal import RunJournalUnavailable
    with sqlite3.connect(pair.store.path) as conn:
        size=conn.execute("SELECT SUM(length(CAST(payload_json AS BLOB))) FROM agent_run_observations WHERE run_id='right-run'").fetchone()[0]
    monkeypatch.setattr(observations,'MAX_RUN_BYTES',size-1)
    with pytest.raises(RunJournalUnavailable):pair.compare()


@pytest.mark.parametrize('count',[32,33])
def test_entire_bounded_side_is_read_or_rejected_without_truncation(journal_case,count):
    from agent.travel.observations import encode_observation
    from agent.run_journal import RunJournalUnavailable
    case=journal_case
    with sqlite3.connect(case.store.path) as conn:
        for day in range(count,0,-1):
            event=deepcopy(case.point);event['day']=day
            record=encode_observation(case.task['task_id'],case.task['version'],event,run_id='synthetic-run')
            columns=('task_id','task_version','kind','day','position','input_signature','payload_json','payload_sha256')
            conn.execute('INSERT INTO agent_run_observations(observation_id,run_id,'+','.join(columns)+') VALUES(?,?,?,?,?,?,?,?,?,?)',
                (f'synthetic-run:travel:point:{day}:1','synthetic-run',*(record[k] for k in columns)))
    if count==33:
        with pytest.raises(RunJournalUnavailable):case.journal.compare_observations('synthetic-a','synthetic-chat','synthetic-run','synthetic-run')
    else:
        value=case.journal.compare_observations('synthetic-a','synthetic-chat','synthetic-run','synthetic-run')
        assert len(value['entries'])==32 and value['left']['observation_count']==32
        assert [row['day'] for row in value['entries']]==list(range(1,33))


def test_confirmed_point_can_exist_in_plan_without_a_new_point_acquisition(runtime,monkeypatch):
    from agent.travel import journey
    from tests.test_itinerary_map_entry_20261029 import JsonBody
    original=runtime.provider.open
    def places(request,**kwargs):
        import urllib.parse
        url=urllib.parse.urlsplit(request.full_url);query=urllib.parse.parse_qs(url.query)
        if url.path.endswith('/place/text') and query['keywords'][0]=='西湖博物馆':
            return JsonBody({'status':'1','pois':[{'id':identity,'name':name,'cityname':'杭州市','adcode':'330100',
                'location':'120.15,30.24','type':'科教文化服务;博物馆'} for identity,name in
                [('main','西湖博物馆(总馆)'),('branch','西湖博物馆(分馆)')]]})
        return original(request,**kwargs)
    monkeypatch.setattr(journey,'urlopen',places)
    first=runtime.agent.chat_enhanced('synthetic-a','杭州一日游，必须去西湖博物馆和断桥',start_new=True,command_id='e'*32)
    task=runtime.agent._dialogue_store.load('synthetic-a',first.conversation_id)['task_envelopes']['travel']
    action={'type':'travel_place','task_id':task['task_id'],'task_version':task['version'],'day':1,'place_index':1,'poi_id':'main'}
    second=runtime.agent.chat_enhanced('synthetic-a','确认第1天第1站：西湖博物馆(总馆)',conversation_id=first.conversation_id,
        command_id='f'*32,plan_action=action)
    assert second.tool_result['itinerary']['days'][0]['places'][0]['id']=='main' and len(runtime.model.calls)==1
    from agent.run_journal import RunJournal
    journal=RunJournal(runtime.agent._dialogue_store)
    value=journal.compare_observations('synthetic-a',first.conversation_id,
        first.personalization_info['run']['run_id'],second.personalization_info['run']['run_id'])
    assert value['comparison_status']=='same_task'
    assert not any(e['kind']=='point' and e['position']==1 for e in value['entries'])
    lookup=next(e for e in value['entries'] if e['kind']=='place_status')
    assert lookup['relation']=='only_left_observed' and lookup['right']=='not_observed'
    before=len(runtime.provider.requests)
    replay=runtime.agent.chat_enhanced('synthetic-a','确认第1天第1站：西湖博物馆(总馆)',conversation_id=first.conversation_id,
        command_id='f'*32,plan_action=action)
    assert replay.personalization_info['command']['replayed'] and len(runtime.provider.requests)==before
    assert journal.compare_observations('synthetic-a',first.conversation_id,
        first.personalization_info['run']['run_id'],second.personalization_info['run']['run_id'])==value


def test_internal_revision_preserves_original_acquisition_position_and_signature(runtime,monkeypatch):
    from tests.test_itinerary_revision_loop20 import candidates,MISSING
    from agent.run_journal import RunJournal
    candidates(runtime,monkeypatch,['西湖博物馆',MISSING,'断桥'])
    result=runtime.agent.chat_enhanced('synthetic-a','杭州一日游',start_new=True,command_id='e'*32)
    final=result.tool_result['itinerary']['days'][0]
    assert [p['place_index'] for p in final['places']]==[1,2]
    run=result.personalization_info['run']['run_id']
    value=RunJournal(runtime.agent._dialogue_store).compare_observations('synthetic-a',result.conversation_id,run,run)
    points=[e for e in value['entries'] if e['kind']=='point']
    assert [e['position'] for e in points]==[1,3]
    assert all(e['left']['input_signature']!=final['signature'] for e in points)
    assert all(e['left']['input_signature']==e['right']['input_signature'] for e in points)
    assert MISSING not in json.dumps(value,ensure_ascii=False)


def test_new_process_reads_without_agent_network_or_new_store_initialization(pair,tmp_path):
    root=Path(__file__).resolve().parents[1]
    code='''import sys,importlib.abc,socket
from pathlib import Path
from types import SimpleNamespace
class Guard(importlib.abc.MetaPathFinder):
 def find_spec(self,name,*args):
  if name in ('agent.core','main'):raise AssertionError('reader initialized agent')
sys.meta_path.insert(0,Guard())
def deny(*args,**kwargs):raise AssertionError('reader used network')
socket.socket.connect=deny;socket.create_connection=deny
from agent.run_journal import RunJournal
j=RunJournal(SimpleNamespace(path=Path(sys.argv[1])))
v=j.compare_observations('synthetic-a','synthetic-chat','synthetic-run','right-run')
assert v['comparison_status']=='same_task' and len(v['entries'])==2
assert j.compare_observations('synthetic-b','synthetic-chat','synthetic-run','right-run') is None
print('independent-comparison-pass')
'''
    def snapshot():
        with sqlite3.connect(pair.store.path) as conn:
            return {name:conn.execute('SELECT * FROM '+name).fetchall() for name in
                ('dialogue_state','agent_runs','agent_run_steps','agent_state_commits','agent_run_observations')}
    before=snapshot();isolated=tmp_path/'child-no-data'
    child=subprocess.run([sys.executable,'-c',code,str(pair.store.path)],cwd=tmp_path,text=True,capture_output=True,timeout=20,
        env=dict(os.environ,PYTHONPATH=str(root/'src'),DATA_DIR=str(isolated),PYTHONDONTWRITEBYTECODE='1'))
    assert child.returncode==0,child.stderr
    assert child.stdout.strip()=='independent-comparison-pass' and not isolated.exists()
    assert snapshot()==before
