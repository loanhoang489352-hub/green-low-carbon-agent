"""Durable public evidence after real isolated domain execution boundaries."""
import json
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime,timezone
from pathlib import Path
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
from threading import Event
from types import SimpleNamespace

import pytest

from tests.test_agent_stage_tasks_loop11 import runtime
from tests.test_itinerary_revision_loop20 import observed_work


def stored_observations(runtime):
    with sqlite3.connect(runtime.agent._dialogue_store.path) as conn:
        conn.row_factory=sqlite3.Row
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='agent_run_observations'").fetchone():
            return []
        return [dict(row) for row in conn.execute('SELECT * FROM agent_run_observations ORDER BY observation_id')]


def test_completed_points_and_real_adjacent_road_are_durable(runtime):
    result=runtime.agent.chat_enhanced('synthetic-a','杭州一日游',start_new=True,command_id='e'*32)
    rows=stored_observations(runtime)
    assert len(rows)==3
    assert sorted(row['kind'] for row in rows)==['leg','point','point']
    assert {row['run_id'] for row in rows}=={result.personalization_info['run']['run_id']}
    assert all(json.loads(row['payload_json']) for row in rows)


def test_point_completed_before_next_request_cancellation_survives(runtime,monkeypatch):
    from agent.travel import journey
    from agent.run_context import current_run
    from agent.trace import JobCancelled
    signal=Event();original=journey._resolve;contexts=[]
    def resolve(*args,**kwargs):
        contexts.append(current_run())
        if len(contexts)==2:signal.set()
        return original(*args,**kwargs)
    monkeypatch.setattr(journey,'_resolve',resolve)
    with pytest.raises(JobCancelled):
        runtime.agent.chat_enhanced('synthetic-a','杭州一日游',start_new=True,command_id='e'*32,cancel_event=signal)
    rows=stored_observations(runtime)
    assert len(rows)==1 and rows[0]['kind']=='point'
    assert json.loads(rows[0]['payload_json'])['point']['id']=='a'
    assert contexts[0].status=='cancelled'
    assert not runtime.agent.short_term_memory.get_conversation_history(contexts[0].conversation_id)


@pytest.fixture
def journal_case(tmp_path,observed_work):
    from agent.routing.demand import DialogueStateStore
    from agent.run_journal import RunJournal
    work,provider=observed_work(['西湖博物馆','断桥'])
    store=DialogueStateStore(tmp_path/'state.db')
    task={**deepcopy(work.task),'itinerary':deepcopy(work.model)}
    state={'active_domain':'travel','task_envelopes':{'travel':task}}
    store.save('synthetic-a','synthetic-chat',state)
    journal=RunJournal(store);journal.start('synthetic-run','synthetic-a','synthetic-chat')
    day=work.journey['days'][0]
    point={'kind':'point','day':1,'position':1,'signature':day['signature'],'point':deepcopy(day['places'][0])}
    leg={'kind':'leg','day':1,'position':1,'signature':day['signature'],
         'origin':deepcopy(day['places'][0]),'destination':deepcopy(day['places'][1]),
         'leg':deepcopy(day['legs'][0]),'observed_at':datetime.now(timezone.utc).isoformat()}
    def append(event=point,**overrides):
        values={'run_id':'synthetic-run','user_id':'synthetic-a','conversation_id':'synthetic-chat',
                'task_id':task['task_id'],'task_version':task['version'],'event':event}
        values.update(overrides)
        return journal.append_observation(**values)
    return SimpleNamespace(store=store,journal=journal,task=task,point=point,leg=leg,append=append,
                           provider=provider,previous=deepcopy(work.journey))


def read(case,**kwargs):
    return case.journal.observations('synthetic-a','synthetic-chat','synthetic-run',**kwargs)


def test_projection_excludes_query_addresses_urls_and_raw_diagnostics(journal_case):
    case=journal_case;point=deepcopy(case.point);leg=deepcopy(case.leg)
    for p in (point['point'],leg['origin'],leg['destination']):
        p.update(address='synthetic-private-address',requested_name='synthetic-private-query',api_key='synthetic-private-key')
    for route in leg['leg']['routes']:
        route.update(navigation_url='https://example.test/?key=synthetic-private',steps=[{'instruction':'synthetic-private'}])
    case.append(point);case.append(leg)
    encoded=json.dumps(read(case),ensure_ascii=False)
    assert 'synthetic-private' not in encoded
    assert all(field not in encoded for field in ['requested_name','address','navigation_url','instruction','api_key'])
    saved=next(row['payload'] for row in read(case) if row['kind']=='leg')
    for before,after in zip(leg['leg']['routes'],saved['routes']):
        assert after['polyline']==before['polyline']
        if 'geometry_segments' in before:assert after['geometry_segments']==before['geometry_segments']
    assert saved['origin']['verified_at']==leg['origin']['verified_at']
    assert saved['observed_at']==leg['observed_at']


def test_observations_reopen_without_mutating_task_revision_or_receipts(journal_case):
    from agent.run_journal import RunJournal
    from agent.routing.demand import DialogueStateStore
    case=journal_case;before=case.store.load_for_update('synthetic-a','synthetic-chat')
    case.append();case.append(case.leg)
    after=case.store.load_for_update('synthetic-a','synthetic-chat')
    assert before==after and before.revision==after.revision
    assert not case.journal.get('synthetic-a','synthetic-chat','synthetic-run')['state_commits']
    reopened=RunJournal(DialogueStateStore(case.store.path))
    assert reopened.observations('synthetic-a','synthetic-chat','synthetic-run')==read(case)
    assert reopened.observations('synthetic-b','synthetic-chat','synthetic-run')==[]
    assert reopened.observations('synthetic-a','other-chat','synthetic-run')==[]
    assert reopened.observations('synthetic-a','synthetic-chat','other-run')==[]


def test_same_logical_observation_is_idempotent_even_across_connections(journal_case):
    case=journal_case
    def write(_):return case.append()
    with ThreadPoolExecutor(max_workers=3) as pool:ids=list(pool.map(write,range(3)))
    assert len(set(ids))==len(read(case))==1
    changed=deepcopy(case.point);changed['point']['lng']+=.001
    from agent.routing.state_version import StateConflict
    with pytest.raises(StateConflict):case.append(changed)
    assert read(case)[0]['payload']['point']['lng']==case.point['point']['lng']


@pytest.mark.parametrize('binding',['user','conversation','run','task','version','paused','domain','task_owner'])
def test_transaction_refuses_wrong_execution_and_task_scope(journal_case,binding):
    from agent.routing.state_version import StateConflict
    case=journal_case;overrides={}
    if binding=='user':overrides['user_id']='synthetic-b'
    elif binding=='conversation':overrides['conversation_id']='other-chat'
    elif binding=='run':overrides['run_id']='other-run'
    elif binding=='task':overrides['task_id']='other-task'
    elif binding=='version':overrides['task_version']=case.task['version']+1
    else:
        value=case.store.load('synthetic-a','synthetic-chat')
        if binding=='paused':value['task_envelopes']['travel']['status']='paused'
        elif binding=='domain':value['active_domain']='energy'
        else:value['task_envelopes']['travel']['user_id']='synthetic-b'
        # Simulate persisted corrupt binding without violating the public writer's own guard.
        with sqlite3.connect(case.store.path) as conn:conn.execute('UPDATE dialogue_state SET state=?',(json.dumps(value),))
    with pytest.raises(StateConflict):case.append(**overrides)
    assert read(case)==[]


@pytest.mark.parametrize('status',['done','partial','failed','cancelled','conflicted','interrupted'])
def test_terminal_run_refuses_new_evidence_but_retains_prior_observation(journal_case,status):
    from agent.routing.state_version import StateConflict
    case=journal_case;case.append()
    with sqlite3.connect(case.store.path) as conn:conn.execute('UPDATE agent_runs SET status=?',(status,))
    with pytest.raises(StateConflict):case.append(case.leg)
    assert len(read(case))==1


@pytest.mark.parametrize('fault',['raw_top','private_name','coordinate','nan','source','id','time','signature','position','route_geometry','route_endpoint'])
def test_invalid_or_private_evidence_is_not_persisted(journal_case,fault):
    from agent.run_journal import RunJournalUnavailable
    case=journal_case;event=deepcopy(case.leg if fault.startswith('route') else case.point)
    if fault=='raw_top':event['user_constraint_text']='synthetic-private'
    elif fault=='private_name':event['point']['name']='我家'
    elif fault=='coordinate':event['point']['lng']=300
    elif fault=='nan':event['point']['lat']=float('nan')
    elif fault=='source':event['point']['source']='model_output'
    elif fault=='id':event['point']['id']='https://private.test'
    elif fault=='time':event['point']['verified_at']='private-time'
    elif fault=='signature':event['signature']='private-signature'
    elif fault=='position':event['position']=True
    elif fault=='route_geometry':event['leg']['routes'][0]['polyline']='synthetic-private-route'
    else:event['leg']['destination']='wrong-endpoint'
    with pytest.raises(RunJournalUnavailable) as error:case.append(event)
    assert 'synthetic-private' not in str(error.value) and read(case)==[]


@pytest.mark.parametrize('status',['unmatched','ambiguous','provider_not_configured','provider_unavailable'])
def test_missing_place_stores_only_fixed_status_and_count(journal_case,status):
    case=journal_case
    event={k:v for k,v in case.point.items() if k!='point'}
    event.update(kind='place_status',status=status,candidate_count=0)
    case.append(event)
    assert read(case)[0]['payload']=={'schema_version':1,'acquisition':'lookup_status','status':status,'candidate_count':0}


def test_read_is_query_only_and_legacy_or_missing_file_creates_nothing(journal_case,tmp_path,monkeypatch):
    from agent.run_journal import RunJournal
    from agent.routing.demand import DialogueStateStore
    case=journal_case;case.append();before=read(case);original=sqlite3.connect
    writes={sqlite3.SQLITE_CREATE_TABLE,sqlite3.SQLITE_INSERT,sqlite3.SQLITE_UPDATE,sqlite3.SQLITE_DELETE,sqlite3.SQLITE_ALTER_TABLE}
    statements=[]
    def connect(*args,**kwargs):
        conn=original(*args,**kwargs)
        conn.set_authorizer(lambda action,*a:sqlite3.SQLITE_DENY if action in writes else sqlite3.SQLITE_OK)
        conn.set_trace_callback(statements.append)
        return conn
    with monkeypatch.context() as patch:
        patch.setattr(sqlite3,'connect',connect)
        assert read(case)==before
    assert not any(s.lstrip().split(' ',1)[0].upper() in ('CREATE','INSERT','UPDATE','DELETE','ALTER') for s in statements)
    absent=tmp_path/'missing-parent'/'state.db'
    assert RunJournal(DialogueStateStore(absent)).observations('u','c','r')==[] and not absent.parent.exists()
    old=tmp_path/'old.db'
    with sqlite3.connect(old) as conn:conn.execute('CREATE TABLE old_state(value TEXT)')
    raw=old.read_bytes()
    assert RunJournal(DialogueStateStore(old)).observations('u','c','r')==[] and old.read_bytes()==raw


@pytest.mark.parametrize('limit',[0,33,True,'2'])
def test_invalid_query_limits_are_rejected(journal_case,limit):
    with pytest.raises(ValueError):read(journal_case,limit=limit)


@pytest.mark.parametrize('field',['payload_json','payload_sha256','observation_id','input_signature'])
def test_corrupt_evidence_is_not_returned(journal_case,field):
    from agent.run_journal import RunJournalUnavailable
    case=journal_case;case.append()
    with sqlite3.connect(case.store.path) as conn:conn.execute('UPDATE agent_run_observations SET '+field+'=?',('corrupt synthetic',))
    with pytest.raises(RunJournalUnavailable):read(case)


def test_record_and_total_capacity_do_not_truncate_geometry(journal_case,monkeypatch):
    from agent.travel import observations
    from agent.run_journal import RunJournalUnavailable
    case=journal_case
    monkeypatch.setattr(observations,'MAX_RECORD_BYTES',100)
    with pytest.raises(RunJournalUnavailable):case.append(case.leg)
    assert read(case)==[]
    monkeypatch.setattr(observations,'MAX_RECORD_BYTES',256*1024)
    case.append()
    monkeypatch.setattr(observations,'MAX_RUN_BYTES',1)
    with pytest.raises(RunJournalUnavailable):case.append(case.leg)
    assert len(read(case))==1


def test_record_count_capacity_is_atomic(journal_case,monkeypatch):
    from agent.travel import observations
    from agent.run_journal import RunJournalUnavailable
    case=journal_case;monkeypatch.setattr(observations,'MAX_RECORDS',1)
    case.append()
    with pytest.raises(RunJournalUnavailable):case.append(case.leg)
    assert len(read(case,limit=1))==1


def test_storage_fault_cannot_fall_through_to_provider_fallback_or_saved_answer(runtime,monkeypatch):
    from agent.run_journal import RunJournal,RunJournalUnavailable
    def fail(*args,**kwargs):raise sqlite3.OperationalError('synthetic private storage detail')
    monkeypatch.setattr(RunJournal,'append_observation',fail)
    with pytest.raises(RunJournalUnavailable) as error:
        runtime.agent.chat_enhanced('synthetic-a','杭州一日游',start_new=True,command_id='e'*32)
    assert 'synthetic private' not in str(error.value)
    assert len(runtime.provider.requests)==1
    with sqlite3.connect(runtime.agent._dialogue_store.path) as conn:
        row=conn.execute('SELECT conversation_id,status FROM agent_runs').fetchone()
    assert row[1]=='failed' and not runtime.agent.short_term_memory.get_conversation_history(row[0])


def test_task_version_change_after_provider_result_rejects_old_observation(runtime,monkeypatch):
    from agent.travel import journey
    from agent.routing.state_version import StateConflict
    from agent.run_context import current_run
    original=journey._resolve
    def resolve(*args,**kwargs):
        value=original(*args,**kwargs)
        context=current_run();state=runtime.agent._dialogue_store.load(context.user_id,context.conversation_id)
        state['task_envelopes']['travel']['version']+=1
        runtime.agent._dialogue_store.save(context.user_id,context.conversation_id,state)
        return value
    monkeypatch.setattr(journey,'_resolve',resolve)
    with pytest.raises(StateConflict):
        runtime.agent.chat_enhanced('synthetic-a','杭州一日游',start_new=True,command_id='e'*32)
    assert stored_observations(runtime)==[] and len(runtime.provider.requests)==1


def test_cancellation_after_provider_return_refuses_late_first_point(runtime,monkeypatch):
    from agent.travel import journey
    from agent.trace import JobCancelled
    stop=Event();original=journey._resolve
    def resolve(*args,**kwargs):
        value=original(*args,**kwargs);stop.set();return value
    monkeypatch.setattr(journey,'_resolve',resolve)
    with pytest.raises(JobCancelled):
        runtime.agent.chat_enhanced('synthetic-a','杭州一日游',start_new=True,command_id='e'*32,cancel_event=stop)
    assert stored_observations(runtime)==[]


def test_real_process_interruption_retains_committed_evidence_and_owned_reader(journal_case,tmp_path,monkeypatch):
    from agent.run_journal import RunJournal
    from agent.routing.demand import DialogueStateStore
    case=journal_case;monkeypatch.setattr(tempfile,'tempdir',str(tmp_path))
    event_path,ready=tmp_path/'point.json',tmp_path/'ready'
    event_path.write_text(json.dumps(case.point,ensure_ascii=False),encoding='utf-8')
    code='''import json,sys
from pathlib import Path
from agent.routing.demand import DialogueStateStore
from agent.run_journal import RunJournal
store=DialogueStateStore(sys.argv[1]);journal=RunJournal(store)
journal.start('terminated-run','synthetic-a','synthetic-chat')
journal.append_observation('terminated-run','synthetic-a','synthetic-chat',task_id='synthetic-task',task_version=3,event=json.loads(Path(sys.argv[2]).read_text(encoding='utf-8')))
Path(sys.argv[3]).write_text('saved')
sys.stdin.readline()
'''
    env=dict(os.environ,PYTHONPATH=str(Path(__file__).resolve().parents[1]/'src'),TEMP=str(tmp_path),TMP=str(tmp_path))
    process=subprocess.Popen([sys.executable,'-c',code,str(case.store.path),str(event_path),str(ready)],
        env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    try:
        deadline=time.monotonic()+10
        while not ready.exists() and process.poll() is None and time.monotonic()<deadline:time.sleep(.01)
        assert ready.exists(),process.communicate(timeout=2)
        process.terminate();process.communicate(timeout=5)
        reopened=RunJournal(DialogueStateStore(case.store.path))
        assert reopened.reconcile_interrupted('synthetic-a','synthetic-chat')==1
        record=reopened.get('synthetic-a','synthetic-chat','terminated-run')
        evidence=reopened.observations('synthetic-a','synthetic-chat','terminated-run')
        assert record['status']=='interrupted' and len(evidence)==1
        assert evidence[0]['payload']['point']['id']=='a'
        assert reopened.observations('synthetic-b','synthetic-chat','terminated-run')==[]
    finally:
        if process.poll() is None:process.terminate();process.communicate(timeout=5)


@pytest.mark.parametrize('case_name',['wrong_run','cancelled','commit_cancel'])
def test_direct_journal_write_honors_current_run_and_precommit_stop(journal_case,monkeypatch,case_name):
    from agent.run_context import RunContext,activate_run
    from agent.routing.state_version import StateConflict
    from agent.trace import JobCancelled
    case=journal_case;context=RunContext('synthetic-a','synthetic-chat')
    context.run_id='other-run' if case_name=='wrong_run' else 'synthetic-run'
    context.journal=case.journal
    expected=StateConflict if case_name=='wrong_run' else JobCancelled
    with pytest.raises(expected):
        with activate_run(context):
            if case_name=='cancelled':context.cancel_event.set()
            if case_name=='commit_cancel':
                original=case.store._connect
                def connect():
                    conn=original()
                    def authorize(action,table,*args):
                        if action==sqlite3.SQLITE_INSERT and table=='agent_run_observations':context.cancel_event.set()
                        return sqlite3.SQLITE_OK
                    conn.set_authorizer(authorize)
                    return conn
                monkeypatch.setattr(case.store,'_connect',connect)
            case.append()
    assert read(case)==[]


@pytest.mark.parametrize('field,value',[('task_id','other-task'),('task_version',4),('input_signature','f'*64)])
def test_binding_change_cannot_pass_payload_hash(journal_case,field,value):
    from agent.run_journal import RunJournalUnavailable
    case=journal_case;case.append()
    with sqlite3.connect(case.store.path) as conn:conn.execute('UPDATE agent_run_observations SET '+field+'=?',(value,))
    with pytest.raises(RunJournalUnavailable):read(case)


def test_insert_fault_rolls_back_without_touching_task_state(journal_case):
    from agent.run_journal import RunJournalUnavailable
    case=journal_case;before=case.store.load_for_update('synthetic-a','synthetic-chat')
    with sqlite3.connect(case.store.path) as conn:
        conn.execute("CREATE TRIGGER fail_evidence BEFORE INSERT ON agent_run_observations BEGIN SELECT RAISE(ABORT,'synthetic-private'); END")
    with pytest.raises(RunJournalUnavailable) as error:case.append()
    assert 'synthetic-private' not in str(error.value) and read(case)==[]
    after=case.store.load_for_update('synthetic-a','synthetic-chat')
    assert after==before and after.revision==before.revision


def test_cached_day_emits_no_fresh_provider_evidence(journal_case):
    from agent.travel.journey import build_journey
    case=journal_case;events=[];before=len(case.provider.requests)
    model=deepcopy(case.task['itinerary']);model.update(task_id=case.task['task_id'],task_version=3)
    result=build_journey(model,'',previous=case.previous,on_evidence=events.append)
    assert result['coverage']['reused_days']==1 and events==[] and len(case.provider.requests)==before


def test_internal_revision_and_command_replay_do_not_fabricate_new_query_records(runtime,monkeypatch):
    from tests.test_itinerary_revision_loop20 import candidates,MISSING
    candidates(runtime,monkeypatch,['西湖博物馆',MISSING,'断桥'])
    result=runtime.agent.chat_enhanced('synthetic-a','杭州一日游',start_new=True,command_id='e'*32)
    rows=stored_observations(runtime)
    assert len(rows)==3 and sorted(row['kind'] for row in rows)==['place_status','point','point']
    assert MISSING not in json.dumps([json.loads(row['payload_json']) for row in rows],ensure_ascii=False)
    assert result.personalization_info['domain_execution']['revision']['status']=='applied'
    assert result.personalization_info['run']['budget']['tool_calls']==1 and len(runtime.model.calls)==1
    provider_calls=len(runtime.provider.requests)
    again=runtime.agent.chat_enhanced('synthetic-a','杭州一日游',start_new=True,command_id='e'*32)
    assert again.message==result.message and stored_observations(runtime)==rows
    assert len(runtime.provider.requests)==provider_calls


def test_normalized_point_gets_one_stable_record_despite_two_trace_events(runtime,monkeypatch):
    from agent.travel import journey
    original=runtime.provider.open
    def open_request(request,**kwargs):
        response=original(request,**kwargs)
        for point in response.value.get('pois',[]):
            if point.get('name')=='断桥':point['name']='断桥残雪'
        return response
    monkeypatch.setattr(journey,'urlopen',open_request)
    runtime.agent.chat_enhanced('synthetic-a','杭州一日游',start_new=True,command_id='e'*32)
    rows=stored_observations(runtime)
    assert len(rows)==3
    normalized=[json.loads(row['payload_json'])['point'] for row in rows if row['kind']=='point' and row['position']==2]
    assert len(normalized)==1 and normalized[0]['selection_status']=='normalized_name'


def test_unfinished_child_budget_leg_remains_partial_without_fake_completed_road(runtime,monkeypatch):
    from agent.travel import journey
    def stop(*args,**kwargs):
        args[3].reason='deadline'
        raise journey._StopBatch()
    monkeypatch.setattr(journey,'_route',stop)
    result=runtime.agent.chat_enhanced('synthetic-a','杭州一日游',start_new=True,command_id='e'*32)
    assert result.tool_result['itinerary']['coverage']['partial'] is True
    assert result.personalization_info['run']['status']=='partial'
    rows=stored_observations(runtime)
    assert len(rows)==2 and all(row['kind']=='point' for row in rows)


def test_place_rate_limit_remains_partial_with_fixed_lookup_status(runtime,monkeypatch):
    from agent.travel import journey
    from tests.test_itinerary_map_entry_20261029 import JsonBody
    monkeypatch.setattr(journey,'RATE_RETRY_DELAY',0)
    calls=[]
    def limited(*args,**kwargs):
        calls.append(1)
        return JsonBody({'status':'0','infocode':'10021','info':'QPS_LIMIT'})
    monkeypatch.setattr(journey,'urlopen',limited)
    result=runtime.agent.chat_enhanced('synthetic-a','杭州一日游',start_new=True,command_id='e'*32)
    assert result.tool_result['itinerary']['coverage']['partial'] is True
    assert result.tool_result['itinerary']['coverage']['budget_reason']=='provider_rate_limited'
    assert result.personalization_info['run']['status']=='partial' and len(calls)==2
    rows=stored_observations(runtime)
    assert len(rows)==1 and rows[0]['kind']=='place_status'
    assert json.loads(rows[0]['payload_json'])=={'schema_version':1,'acquisition':'lookup_status',
        'status':'provider_rate_limited','candidate_count':0}


def test_evidence_port_preserves_precommit_cancellation_and_prior_record(journal_case,monkeypatch):
    from agent.run_context import RunContext,activate_run
    from agent.travel.observations import record_current_observation
    from agent.trace import JobCancelled
    case=journal_case;case.append()
    context=RunContext('synthetic-a','synthetic-chat');context.run_id='synthetic-run';context.journal=case.journal
    original=case.store._connect
    def connect():
        conn=original()
        def authorize(action,table,*args):
            if action==sqlite3.SQLITE_INSERT and table=='agent_run_observations':context.cancel_event.set()
            return sqlite3.SQLITE_OK
        conn.set_authorizer(authorize)
        return conn
    monkeypatch.setattr(case.store,'_connect',connect)
    with pytest.raises(JobCancelled),activate_run(context):record_current_observation(case.task,case.leg)
    assert context.journal_incomplete is False
    assert len(read(case))==1 and read(case)[0]['kind']=='point'


def test_evidence_port_preserves_parent_deadline_and_prior_record(journal_case,monkeypatch):
    from agent.run_context import RunContext,activate_run
    from agent.tool_runtime import RunBudget,RuntimeLimit
    from agent.travel.observations import record_current_observation
    case=journal_case;case.append();clock=[0.0]
    context=RunContext('synthetic-a','synthetic-chat',budget=RunBudget(timeout_seconds=1,clock=lambda:clock[0]))
    context.run_id='synthetic-run';context.journal=case.journal;original=case.store._connect
    def connect():
        conn=original()
        def authorize(action,table,*args):
            if action==sqlite3.SQLITE_INSERT and table=='agent_run_observations':clock[0]=2.0
            return sqlite3.SQLITE_OK
        conn.set_authorizer(authorize)
        return conn
    monkeypatch.setattr(case.store,'_connect',connect)
    with pytest.raises(RuntimeLimit) as error,activate_run(context):record_current_observation(case.task,case.leg)
    assert error.value.code=='RUN_DEADLINE' and context.journal_incomplete is False
    assert len(read(case))==1 and read(case)[0]['kind']=='point'


@pytest.mark.parametrize('endpoint',['origin','destination'])
def test_confirmed_city_alias_keeps_original_public_point_evidence(journal_case,endpoint):
    case=journal_case;leg=deepcopy(case.leg);point=leg[endpoint]
    point['city']='杭州';point['selection_status']='user_confirmed'
    case.append(leg)
    stored=read(case)[0]['payload']
    assert stored[endpoint]['city']=='杭州' and stored[endpoint]['verified_at']==point['verified_at']
    other='destination' if endpoint=='origin' else 'origin'
    assert stored[other]['city']=='杭州市'


def test_leg_still_refuses_two_individually_valid_points_in_different_cities(journal_case):
    from agent.run_journal import RunJournalUnavailable
    case=journal_case;leg=deepcopy(case.leg)
    leg['destination'].update(city='苏州市',adcode='320500')
    with pytest.raises(RunJournalUnavailable):case.append(leg)
    assert read(case)==[]
