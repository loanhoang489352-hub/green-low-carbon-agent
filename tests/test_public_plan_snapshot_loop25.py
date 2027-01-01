"""Explicit final public state snapshots, separate from reply delivery."""
from copy import deepcopy
import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from threading import Event
import os
import subprocess
import sys

import pytest

from tests.test_agent_stage_tasks_loop11 import runtime
from tests.test_public_observations_loop23 import journal_case
from tests.test_itinerary_revision_loop20 import observed_work


def read(runtime,result):
    from agent.run_journal import RunJournal
    return RunJournal(runtime.agent._dialogue_store).public_plan('synthetic-a',result.conversation_id,
        result.personalization_info['run']['run_id'])


@pytest.fixture
def post_intake_points(monkeypatch):
    """Test the final snapshot layer after the preceding consent phase.

    These fixtures exercise acquisition attribution for two fixed synthetic
    constraints. Never promote an alias, ambiguous branch, or unknown stop.
    The real sequential consent path is covered in test_experience1222.
    """
    from agent.travel import journey
    monkeypatch.setenv('TRAVEL_INTAKE_AUTO', 'false')
    original = journey._resolve

    def constrained(name, *args, **kwargs):
        point, status = original(name, *args, **kwargs)
        if point and name in ('西湖博物馆', '断桥') and point.get('name') == name:
            point.update(provenance='user_constraint')
        return point, status

    monkeypatch.setattr(journey, '_resolve', constrained)


@pytest.mark.parametrize('auto', ['true', 'false'])
def test_no_final_snapshot_while_awaiting_date_or_stop(runtime, monkeypatch, auto):
    monkeypatch.setenv('TRAVEL_INTAKE_AUTO', auto)
    result = runtime.agent.chat_enhanced('synthetic-a', '杭州一日游', start_new=True, command_id='e'*32)
    assert result.personalization_info['runtime']['next_input'] == ('trip_date' if auto == 'true' else 'confirm_stop')
    assert result.personalization_info['run']['status'] == 'waiting_user'
    assert read(runtime, result) is None


def test_real_final_public_snapshot_is_bound_to_final_cas_receipt(runtime, post_intake_points):
    result=runtime.agent.chat_enhanced('synthetic-a','杭州一日游',start_new=True,command_id='e'*32)
    value=read(runtime,result)
    assert value['stage']=='state_committed' and value['response_delivery']=='unknown'
    assert value['run_status']=='done'
    task=runtime.agent._dialogue_store.load('synthetic-a',result.conversation_id)['task_envelopes']['travel']
    assert value['task_id']==task['task_id'] and value['task_version']==task['version']
    current=runtime.agent._dialogue_store.load_for_update('synthetic-a',result.conversation_id)
    assert value['state_revision']==current.revision
    assert value['payload']['scope']=='public_journey_state_snapshot_not_full_plan'
    assert len(value['payload']['days'][0]['places'])==2 and len(value['payload']['days'][0]['legs'])==1
    assert len(value['payload']['acquisitions_for_task_version'])==3


def test_older_final_snapshot_survives_later_plan_edit(runtime, post_intake_points):
    first=runtime.agent.chat_enhanced('synthetic-a','杭州一日游',start_new=True,command_id='e'*32)
    old=read(runtime,first)
    second=runtime.agent.chat_enhanced('synthetic-a','第1天改去西湖博物馆和断桥',conversation_id=first.conversation_id,command_id='f'*32)
    new=read(runtime,second)
    assert read(runtime,first)==old
    assert old['snapshot_id']!=new['snapshot_id'] and old['task_id']==new['task_id']
    assert old['state_revision']<new['state_revision']


@pytest.fixture
def snapshot_case(journal_case):
    from agent.run_context import RunContext,activate_run
    case=journal_case;case.task['itinerary']['journey']=deepcopy(case.previous)
    case.state={'active_domain':'travel','task_envelopes':{'travel':case.task}}
    case.store.save('synthetic-a','synthetic-chat',case.state)
    case.append();point=deepcopy(case.point);point.update(position=2,point=deepcopy(case.leg['destination']))
    case.append(point);case.append(case.leg)
    case.context=RunContext('synthetic-a','synthetic-chat');case.context.run_id='synthetic-run';case.context.journal=case.journal
    case.read=lambda:case.journal.public_plan('synthetic-a','synthetic-chat','synthetic-run')
    def commit(snapshot=None,final=True):
        value=snapshot if snapshot is not None else case.store.load_for_update('synthetic-a','synthetic-chat')
        with activate_run(case.context):
            if final:case.store.save('synthetic-a','synthetic-chat',value,final_public_plan=True)
            else:case.store.save('synthetic-a','synthetic-chat',value)
        return case.read()
    case.commit=commit
    return case


def business(case):
    with sqlite3.connect(case.store.path) as conn:
        return (conn.execute('SELECT state,revision FROM dialogue_state').fetchall(),
            conn.execute('SELECT * FROM agent_state_commits').fetchall(),
            conn.execute('SELECT * FROM agent_public_plan_snapshots').fetchall())


def test_input_and_unmarked_saves_do_not_create_final_public_artifact(snapshot_case):
    case=snapshot_case
    assert case.read() is None
    assert case.commit(final=False) is None
    assert len(case.journal.get('synthetic-a','synthetic-chat','synthetic-run')['state_commits'])==1


def test_public_projection_preserves_geometry_times_and_strips_private_material(snapshot_case):
    case=snapshot_case;value=case.store.load_for_update('synthetic-a','synthetic-chat')
    task=value['task_envelopes']['travel'];task.update(goal='private-synthetic',wiki='private-synthetic',profile='private-synthetic')
    model=task['itinerary'];model.update(origin='private-synthetic',origin_coord=[120,30],day_suggestions={'1':{'text':'private-synthetic'}})
    day=model['journey']['days'][0]
    for point in day['places']:point.update(address='private-synthetic',requested_name='private-synthetic',api_key='private-synthetic')
    for route in day['legs'][0]['routes']:route.update(navigation_url='https://example.test/private-synthetic',steps=[{'instruction':'private-synthetic'}])
    result=case.commit(value);text=json.dumps(result,ensure_ascii=False)
    assert 'private-synthetic' not in text
    final=result['payload']['days'][0]
    assert final['day_observed_at']==day['observed_at']
    for before,after in zip(day['places'],final['places']):
        assert before['verified_at']==after['point']['verified_at'] and after['acquisition_ids']
    for before,after in zip(day['legs'][0]['routes'],final['legs'][0]['routes']):
        assert before['polyline']==after['polyline']
        if 'geometry_segments' in before:assert before['geometry_segments']==after['geometry_segments']
    assert final['legs'][0]['acquisition_ids']
    assert not any(key in text for key in ('owner_epoch','claim_token','payload_json','queried_at','profile_revision'))


def test_snapshot_uses_serialized_database_state_not_later_mutated_python_object(snapshot_case,monkeypatch):
    case=snapshot_case;state=case.store.load_for_update('synthetic-a','synthetic-chat');calls=[];original=case.store._connect
    name=state['task_envelopes']['travel']['itinerary']['journey']['days'][0]['places'][0]['name']
    def connect():
        conn=original()
        def trace(sql):
            if sql.startswith('UPDATE dialogue_state SET state='):
                calls.append(True)
                state['task_envelopes']['travel']['itinerary']['journey']['days'][0]['places'][0]['name']='private-synthetic'
        conn.set_trace_callback(trace);return conn
    monkeypatch.setattr(case.store,'_connect',connect)
    result=case.commit(state)
    assert calls and state['task_envelopes']['travel']['itinerary']['journey']['days'][0]['places'][0]['name']=='private-synthetic'
    assert result['payload']['days'][0]['places'][0]['point']['name']==name
    assert case.store.load('synthetic-a','synthetic-chat')['task_envelopes']['travel']['itinerary']['journey']['days'][0]['places'][0]['name']==name


@pytest.mark.parametrize('fault',['snapshot_insert','receipt_ignored'])
def test_final_write_fault_rolls_back_state_receipt_and_snapshot(snapshot_case,fault):
    from agent.run_journal import RunJournalUnavailable
    case=snapshot_case;before=business(case)
    with sqlite3.connect(case.store.path) as conn:
        if fault=='snapshot_insert':conn.execute("CREATE TRIGGER fail_snapshot BEFORE INSERT ON agent_public_plan_snapshots BEGIN SELECT RAISE(ABORT,'private-synthetic'); END")
        else:conn.execute('CREATE TRIGGER ignore_receipt BEFORE INSERT ON agent_state_commits BEGIN SELECT RAISE(IGNORE); END')
    with pytest.raises(RunJournalUnavailable) as error:case.commit()
    assert 'private-synthetic' not in str(error.value)
    assert business(case)==before and case.read() is None
    assert len(case.journal.observations('synthetic-a','synthetic-chat','synthetic-run'))==3


@pytest.mark.parametrize('stop',['cancel','deadline'])
def test_stop_during_snapshot_insert_preserves_original_stop_and_rolls_back(snapshot_case,monkeypatch,stop):
    from agent.trace import JobCancelled
    from agent.tool_runtime import RunBudget,RuntimeLimit
    case=snapshot_case;before=business(case);clock=[0.0]
    if stop=='deadline':case.context.budget=RunBudget(timeout_seconds=1,clock=lambda:clock[0],cancel_event=case.context.cancel_event)
    original=case.store._connect
    def connect():
        conn=original()
        def authorize(action,table,*args):
            if action==sqlite3.SQLITE_INSERT and table=='agent_public_plan_snapshots':
                if stop=='cancel':case.context.cancel_event.set()
                else:clock[0]=2.0
            return sqlite3.SQLITE_OK
        conn.set_authorizer(authorize);return conn
    monkeypatch.setattr(case.store,'_connect',connect)
    with pytest.raises(JobCancelled if stop=='cancel' else RuntimeLimit) as error:case.commit()
    if stop=='deadline':assert error.value.code=='RUN_DEADLINE'
    assert business(case)==before and case.read() is None and case.context.journal_incomplete is False


def test_second_final_commit_in_same_run_cannot_overwrite_first_snapshot(snapshot_case):
    from agent.run_context import activate_run
    from agent.routing.state_version import StateConflict
    case=snapshot_case;state=case.store.load_for_update('synthetic-a','synthetic-chat');saved=[]
    with pytest.raises(StateConflict),activate_run(case.context):
        case.store.save('synthetic-a','synthetic-chat',state,final_public_plan=True)
        saved.append(case.read());before=business(case)
        state['extra']='must-not-commit'
        case.store.save('synthetic-a','synthetic-chat',state,final_public_plan=True)
    assert business(case)==before
    assert case.read()['payload_sha256']==saved[0]['payload_sha256']
    assert case.read()['run_status']=='conflicted'


def test_stale_state_cannot_commit_snapshot(snapshot_case):
    from agent.routing.state_version import StateConflict
    case=snapshot_case;old=case.store.load_for_update('synthetic-a','synthetic-chat')
    newer=case.store.load_for_update('synthetic-a','synthetic-chat');newer['external']='newer'
    case.store.save('synthetic-a','synthetic-chat',newer);before=business(case)
    with pytest.raises(StateConflict):case.commit(old)
    assert business(case)==before and case.read() is None


@pytest.mark.parametrize('marker',[1,'true',None,[],{}])
def test_final_marker_is_strict_and_requires_durable_guarded_run(snapshot_case,marker):
    case=snapshot_case;before=business(case)
    with pytest.raises(TypeError):case.store.save('synthetic-a','synthetic-chat',case.state,final_public_plan=marker)
    assert business(case)==before


def test_final_marker_without_scoped_run_is_rejected_before_write(snapshot_case):
    from agent.run_context import RunScopeError
    case=snapshot_case;before=business(case);state=case.store.load_for_update('synthetic-a','synthetic-chat')
    with pytest.raises(RunScopeError):case.store.save('synthetic-a','synthetic-chat',state,final_public_plan=True)
    assert business(case)==before


@pytest.mark.parametrize('condition',['unresolved','unloaded_place','unloaded_leg'])
def test_explicit_unfinished_day_never_reports_complete_public_coverage(snapshot_case,condition):
    case=snapshot_case;state=case.store.load_for_update('synthetic-a','synthetic-chat')
    day=state['task_envelopes']['travel']['itinerary']['journey']['days'][0]
    if condition=='unresolved':day['unresolved_places']=[{'name':'private-synthetic','place_index':3,'status':'unmatched'}]
    elif condition=='unloaded_place':day['unloaded_place_count']=1
    else:day['unloaded_leg_count']=1
    result=case.commit(state)
    assert result['payload']['availability']=='partial_public_coverage'
    assert 'private-synthetic' not in json.dumps(result)


@pytest.mark.parametrize('fallback',[False,True])
def test_zero_public_evidence_is_not_complete_even_with_zero_of_zero_counts(snapshot_case,fallback):
    case=snapshot_case;state=case.store.load_for_update('synthetic-a','synthetic-chat')
    model=state['task_envelopes']['travel']['itinerary'];journey=model['journey']
    if fallback:
        model['journey']={'schema_version':1,'days':[],'coverage':{'places_verified':0,'legs_verified':0,
            'partial':True,'status':'unavailable','reason':'provider_unavailable'},'missing_fields':['verified_places','verified_routes']}
    else:
        journey['days'][0].update(places=[],legs=[],unresolved_places=[],requested_places=[])
        journey['coverage'].update(places_requested=0,places_verified=0,legs_requested=0,legs_verified=0,partial=False)
    result=case.commit(state)
    assert result['payload']['availability']=='no_public_evidence'
    if not fallback:assert result['payload']['coverage']['reported_partial'] is False
    assert result['stage']=='state_committed' and result['response_delivery']=='unknown'


def test_payload_cap_refuses_commit_without_truncating_roads(snapshot_case,monkeypatch):
    from agent.travel import public_plan
    from agent.run_journal import RunJournalUnavailable
    case=snapshot_case;before=business(case);monkeypatch.setattr(public_plan,'MAX_PLAN_BYTES',64)
    with pytest.raises(RunJournalUnavailable):case.commit()
    assert business(case)==before and case.read() is None


@pytest.mark.parametrize('changed',[{'user_id':'synthetic-b'},{'conversation_id':'other-chat'},{'run_id':'missing'}])
def test_snapshot_read_scope_never_returns_foreign_or_unknown_data(snapshot_case,changed):
    case=snapshot_case;case.commit();args={'user_id':'synthetic-a','conversation_id':'synthetic-chat','run_id':'synthetic-run'}
    args.update(changed);assert case.journal.public_plan(**args) is None


@pytest.mark.parametrize('field,value',[('payload_json','private-synthetic'),('payload_sha256','f'*64),
    ('state_revision',123),('task_version',99),('snapshot_id','forged')])
def test_corrupt_snapshot_cannot_be_read_as_half_a_plan(snapshot_case,field,value):
    from agent.run_journal import RunJournalUnavailable
    case=snapshot_case;case.commit()
    with sqlite3.connect(case.store.path) as conn:conn.execute('UPDATE agent_public_plan_snapshots SET '+field+'=?',(value,))
    with pytest.raises(RunJournalUnavailable) as error:case.read()
    assert 'private-synthetic' not in str(error.value)


@pytest.mark.parametrize('damage',['receipt_deleted','receipt_unguarded','observation_deleted','observation_hash'])
def test_snapshot_receipt_and_frozen_acquisitions_are_validated(snapshot_case,damage):
    from agent.run_journal import RunJournalUnavailable
    case=snapshot_case;case.commit()
    with sqlite3.connect(case.store.path) as conn:
        if damage=='receipt_deleted':conn.execute('DELETE FROM agent_state_commits')
        elif damage=='receipt_unguarded':conn.execute('UPDATE agent_state_commits SET guarded=0')
        elif damage=='observation_deleted':conn.execute("DELETE FROM agent_run_observations WHERE kind='point' AND position=1")
        else:conn.execute("UPDATE agent_run_observations SET payload_sha256=? WHERE kind='leg'",('f'*64,))
    with pytest.raises(RunJournalUnavailable):case.read()


def test_response_save_failure_does_not_become_snapshot_delivery_confirmation(runtime,monkeypatch, post_intake_points):
    monkeypatch.setattr(runtime.agent,'_save_conversation',lambda *a,**kw:False)
    result=runtime.agent.chat_enhanced('synthetic-a','杭州一日游',start_new=True)
    value=read(runtime,result)
    assert value['run_status']=='partial' and value['stage']=='state_committed' and value['response_delivery']=='unknown'
    assert result.personalization_info['conversation_commit']['saved'] is False


def test_command_response_save_failure_preserves_original_unavailable_contract(runtime,monkeypatch, post_intake_points):
    from agent.commands import CommandUnavailable
    from agent.run_context import current_run
    from agent.run_journal import RunJournal
    captured=[]
    def failed(*a,**kw):captured.append(current_run());return False
    monkeypatch.setattr(runtime.agent,'_save_conversation',failed)
    with pytest.raises(CommandUnavailable):runtime.agent.chat_enhanced('synthetic-a','杭州一日游',start_new=True,command_id='e'*32)
    context=captured[0];value=RunJournal(runtime.agent._dialogue_store).public_plan('synthetic-a',context.conversation_id,context.run_id)
    assert value['run_status']=='failed' and value['stage']=='state_committed' and value['response_delivery']=='unknown'


def test_deeply_nested_corrupt_snapshot_has_fixed_error(snapshot_case):
    from agent.run_journal import RunJournalUnavailable
    case=snapshot_case;case.commit()
    with sqlite3.connect(case.store.path) as conn:
        depth=sys.getrecursionlimit()+100
        conn.execute('UPDATE agent_public_plan_snapshots SET payload_json=?',('['*depth+']'*depth,))
    with pytest.raises(RunJournalUnavailable):case.read()


def test_confirmed_public_point_has_no_fabricated_new_acquisition(runtime,monkeypatch, post_intake_points):
    from agent.travel import journey
    from tests.test_itinerary_map_entry_20261029 import JsonBody
    original=runtime.provider.open
    def places(request,**kwargs):
        import urllib.parse
        parsed=urllib.parse.urlsplit(request.full_url);query=urllib.parse.parse_qs(parsed.query)
        if parsed.path.endswith('/place/text') and query['keywords'][0]=='西湖博物馆':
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
    value=read(runtime,second);point=value['payload']['days'][0]['places'][0]
    assert point['point']['selection_status']=='user_confirmed' and point['acquisition_ids']==[]
    assert len(value['payload']['acquisitions_for_task_version'])==2
    assert value['payload']['days'][0]['legs'][0]['acquisition_ids']
    before=len(runtime.provider.requests),len(runtime.model.calls)
    again=runtime.agent.chat_enhanced('synthetic-a','确认第1天第1站：西湖博物馆(总馆)',conversation_id=first.conversation_id,
        command_id='f'*32,plan_action=action)
    assert again.personalization_info['command']['replayed'] and before==(len(runtime.provider.requests),len(runtime.model.calls))
    assert read(runtime,second)==value


def test_revised_final_positions_link_to_original_acquisition_positions(runtime,monkeypatch, post_intake_points):
    from tests.test_itinerary_revision_loop20 import candidates,MISSING
    candidates(runtime,monkeypatch,['西湖博物馆',MISSING,'断桥'])
    result=runtime.agent.chat_enhanced('synthetic-a','杭州一日游',start_new=True,command_id='e'*32)
    snapshot=read(runtime,result);payload=snapshot['payload'];day=payload['days'][0]
    assert [p['position'] for p in day['places']]==[1,2] and day['legs']==[]
    assert day['places'][1]['acquisition_ids']==[snapshot['run_id']+':travel:point:1:3']
    refs={r['observation_id']:r for r in payload['acquisitions_for_task_version']}
    assert refs[day['places'][1]['acquisition_ids'][0]]['position']==3
    assert any(r['kind']=='place_status' and r['position']==2 for r in refs.values())
    assert payload['availability']=='partial_public_coverage' and MISSING not in json.dumps(snapshot,ensure_ascii=False)


def test_navigation_without_new_finalization_does_not_create_another_snapshot(runtime, post_intake_points):
    from agent.run_journal import RunJournal
    first=runtime.agent.chat_enhanced('synthetic-a','杭州一日游',start_new=True,command_id='e'*32)
    before=read(runtime,first);counts=len(runtime.provider.requests),len(runtime.model.calls)
    second=runtime.agent.chat_enhanced('synthetic-a','第1天怎么安排',conversation_id=first.conversation_id,command_id='f'*32)
    assert read(runtime,second) is None and read(runtime,first)==before
    assert counts==(len(runtime.provider.requests),len(runtime.model.calls))


def test_cancel_after_final_state_commit_preserves_snapshot_without_claiming_delivery(runtime,monkeypatch, post_intake_points):
    from agent.run_context import current_run
    from agent.run_journal import RunJournal
    from agent.trace import JobCancelled
    captured=[]
    def stop(*a,**kw):
        context=current_run();captured.append(context);context.cancel_event.set();return False
    monkeypatch.setattr(runtime.agent,'_save_conversation',stop)
    with pytest.raises(JobCancelled):runtime.agent.chat_enhanced('synthetic-a','杭州一日游',start_new=True,command_id='e'*32)
    context=captured[0];value=RunJournal(runtime.agent._dialogue_store).public_plan('synthetic-a',context.conversation_id,context.run_id)
    assert value['stage']=='state_committed' and value['run_status']=='cancelled' and value['response_delivery']=='unknown'


def test_valid_binding_hash_cannot_attach_wrong_acquisition_to_final_item(snapshot_case):
    from agent.travel.public_plan import encode_snapshot
    from agent.run_journal import RunJournalUnavailable
    case=snapshot_case;value=case.commit();payload=deepcopy(value['payload'])
    places=payload['days'][0]['places'];places[0]['acquisition_ids']=places[1]['acquisition_ids']
    record=encode_snapshot(value['run_id'],value['task_id'],value['task_version'],value['state_revision'],payload)
    with sqlite3.connect(case.store.path) as conn:
        conn.execute('UPDATE agent_public_plan_snapshots SET payload_json=?,payload_sha256=?',(record['payload_json'],record['payload_sha256']))
    with pytest.raises(RunJournalUnavailable):case.read()


def test_public_plan_reader_is_query_only_without_store_initialization(snapshot_case,monkeypatch):
    case=snapshot_case;expected=case.commit();original=sqlite3.connect;trace=[]
    def connect(path,*args,**kwargs):
        assert kwargs.get('uri') and str(path).endswith('?mode=ro')
        conn=original(path,*args,**kwargs)
        def authorize(action,*args):
            assert action not in {sqlite3.SQLITE_INSERT,sqlite3.SQLITE_UPDATE,sqlite3.SQLITE_DELETE,
                sqlite3.SQLITE_CREATE_TABLE,sqlite3.SQLITE_CREATE_INDEX,sqlite3.SQLITE_ALTER_TABLE}
            return sqlite3.SQLITE_OK
        conn.set_authorizer(authorize);conn.set_trace_callback(trace.append);return conn
    monkeypatch.setattr(sqlite3,'connect',connect)
    monkeypatch.setattr(case.store,'_connect',lambda:pytest.fail('reader initialized store'))
    assert case.read()==expected
    assert any('query_only=ON' in sql for sql in trace) and trace.count('BEGIN')==1


def test_public_plan_old_schema_and_missing_database_are_not_created_or_migrated(tmp_path):
    from agent.run_journal import RunJournal
    path=tmp_path/'missing.db';journal=RunJournal(SimpleNamespace(path=path))
    assert journal.public_plan('synthetic-a','synthetic-chat','synthetic-run') is None and not path.exists()
    with sqlite3.connect(path) as conn:conn.execute('CREATE TABLE legacy(value TEXT)')
    before=path.read_bytes()
    assert journal.public_plan('synthetic-a','synthetic-chat','synthetic-run') is None and path.read_bytes()==before
    with sqlite3.connect(path) as conn:assert {r[0] for r in conn.execute('SELECT name FROM sqlite_master')}=={'legacy'}


@pytest.mark.parametrize('case_name',['inactive','different_domain','terminal_run','unprotected_dict'])
def test_final_snapshot_cannot_escape_task_or_run_guards(snapshot_case,case_name):
    from agent.run_context import RunScopeError,activate_run
    from agent.routing.state_version import StateConflict
    case=snapshot_case;state=case.store.load_for_update('synthetic-a','synthetic-chat')
    if case_name=='inactive':state['task_envelopes']['travel']['status']='paused'
    if case_name=='different_domain':state['active_domain']='energy'
    if case_name=='terminal_run':case.journal.finish('synthetic-run','synthetic-a','synthetic-chat',status='done',budget={})
    if case_name=='unprotected_dict':state=dict(state)
    before=business(case)
    with pytest.raises(RunScopeError if case_name=='unprotected_dict' else StateConflict),activate_run(case.context):
        case.store.save('synthetic-a','synthetic-chat',state,final_public_plan=True)
    assert business(case)==before and case.read() is None


@pytest.mark.parametrize('kind',['point','leg'])
def test_extracted_public_road_codec_preserves_frozen_record_hash(journal_case,kind):
    import importlib.util
    from agent.travel.observations import encode_observation,decode_observation
    path=Path(__file__).resolve().parents[1]/'.dev-run/architecture-loop25/before/src/agent/travel/observations.py'
    spec=importlib.util.spec_from_file_location('agent.travel.frozen_codec25',path);old=importlib.util.module_from_spec(spec);spec.loader.exec_module(old)
    case=journal_case;event=case.point if kind=='point' else case.leg
    before=old.encode_observation(case.task['task_id'],case.task['version'],event,run_id='synthetic-run')
    after=encode_observation(case.task['task_id'],case.task['version'],event,run_id='synthetic-run')
    assert before==after
    identity=f'synthetic-run:travel:{kind}:1:1';row={'observation_id':identity,'run_id':'synthetic-run',**before}
    assert decode_observation(row)==old.decode_observation(row)


def test_new_process_reads_snapshot_without_agent_or_private_data_store(snapshot_case,tmp_path):
    case=snapshot_case;expected=case.commit();root=Path(__file__).resolve().parents[1]
    code='''import sys,importlib.abc,socket,json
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
v=j.public_plan('synthetic-a','synthetic-chat','synthetic-run')
assert v['payload_sha256']==sys.argv[2] and v['response_delivery']=='unknown'
assert j.public_plan('synthetic-b','synthetic-chat','synthetic-run') is None
print('independent-public-snapshot-pass')
'''
    isolated=tmp_path/'child-no-data'
    child=subprocess.run([sys.executable,'-c',code,str(case.store.path),expected['payload_sha256']],cwd=tmp_path,
        text=True,capture_output=True,timeout=20,env=dict(os.environ,PYTHONPATH=str(root/'src'),DATA_DIR=str(isolated),PYTHONDONTWRITEBYTECODE='1'))
    assert child.returncode==0,child.stderr
    assert child.stdout.strip()=='independent-public-snapshot-pass' and not isolated.exists()


def test_process_exit_after_final_cas_preserves_snapshot_before_response_or_run_terminal(snapshot_case,tmp_path,monkeypatch):
    import queue
    import tempfile
    import threading
    case=snapshot_case;root=Path(__file__).resolve().parents[1]
    monkeypatch.setattr(tempfile,'tempdir',str(tmp_path))
    code='''import sys
from pathlib import Path
from agent.routing.demand import DialogueStateStore
from agent.run_context import RunContext,activate_run,bind_run_journal
store=DialogueStateStore(Path(sys.argv[1]));context=RunContext('synthetic-a','synthetic-chat');context.run_id='child-run'
with activate_run(context):
 bind_run_journal(store)
 value=store.load_for_update('synthetic-a','synthetic-chat')
 store.save('synthetic-a','synthetic-chat',value,final_public_plan=True)
 print('state-committed',flush=True)
 import threading
 threading.Event().wait()
'''
    process=subprocess.Popen([sys.executable,'-c',code,str(case.store.path)],cwd=tmp_path,text=True,
        stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
        env=dict(os.environ,PYTHONPATH=str(root/'src'),DATA_DIR=str(tmp_path/'child-data'),
                 TMP=str(tmp_path),TEMP=str(tmp_path),PYTHONDONTWRITEBYTECODE='1'))
    messages=queue.Queue();thread=threading.Thread(target=lambda:messages.put(process.stdout.readline()),daemon=True);thread.start()
    try:
        assert messages.get(timeout=20).strip()=='state-committed'
        process.terminate();process.communicate(timeout=5);thread.join(timeout=1)
        value=case.journal.public_plan('synthetic-a','synthetic-chat','child-run')
        assert value['run_status']=='running' and value['stage']=='state_committed' and value['response_delivery']=='unknown'
        assert value['payload']['acquisitions_for_task_version']==[]
        assert all(p['acquisition_ids']==[] for day in value['payload']['days'] for p in day['places'])
        case.journal.reconcile_interrupted('synthetic-a','synthetic-chat')
        after=case.journal.public_plan('synthetic-a','synthetic-chat','child-run')
        assert after['run_status']=='interrupted' and after['payload_sha256']==value['payload_sha256']
        assert after['response_delivery']=='unknown'
    finally:
        if process.poll() is None:process.terminate();process.communicate(timeout=5)
