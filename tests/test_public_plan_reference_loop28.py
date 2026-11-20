"""Committed public snapshot locators across responses, owned history and replay."""
from copy import deepcopy
import json,sqlite3
from types import SimpleNamespace
import io,time

import pytest

from tests.test_agent_stage_tasks_loop11 import runtime
from tests.test_itinerary_revision_loop20 import observed_work
from tests.test_public_observations_loop23 import journal_case
from tests.test_public_plan_snapshot_loop25 import snapshot_case


def generate(runtime):
    return runtime.agent.chat_enhanced('synthetic-a','杭州一日游',start_new=True,command_id='e'*32)


def test_real_response_has_exact_committed_public_snapshot_reference(runtime):
    from agent.run_journal import RunJournal
    result=generate(runtime)
    ref=result.personalization_info['public_plan_ref']
    snapshot=RunJournal(runtime.agent._dialogue_store).public_plan('synthetic-a',result.conversation_id,result.personalization_info['run']['run_id'])
    for key in ('snapshot_id','run_id','task_id','task_version','state_revision','payload_sha256'):
        assert ref[key]==snapshot[key]
    assert ref['scope']=='public_journey_snapshot_reference_only'
    assert ref['stage']=='state_committed' and ref['response_delivery']=='unknown'


def test_owned_history_has_same_reference_as_original_response(runtime,monkeypatch):
    from server import conversation_archive as archive
    result=generate(runtime)
    monkeypatch.setattr(archive,'archive_path',lambda:runtime.agent.short_term_memory.db_path)
    history=archive.read_history('synthetic-a',result.conversation_id)
    ref=history[-1]['metadata']['public_plan_ref']
    assert ref==result.personalization_info['public_plan_ref']
    assert history[-1]['content']==result.message and 'public_plan_ref' not in history[-2]['metadata']


@pytest.mark.parametrize('schema',[True,1.0])
def test_same_text_with_noncanonical_reference_is_not_claimed_saved(runtime,monkeypatch,schema):
    original=runtime.agent._chat_enhanced_impl
    def precommitted(user_id,message,conversation_id,**kwargs):
        response=original(user_id,message,conversation_id,**kwargs)
        ref=deepcopy(response.personalization_info['public_plan_ref']);ref['schema_version']=schema
        assert runtime.agent.short_term_memory.add_messages(conversation_id,[{'role':'user','content':message},
            {'role':'assistant','content':response.message,'metadata':{'public_plan_ref':ref}}],user_id=user_id)
        return response
    monkeypatch.setattr(runtime.agent,'_chat_enhanced_impl',precommitted)
    result=runtime.agent.chat_enhanced('synthetic-a','杭州一日游',start_new=True)
    assert result.personalization_info['conversation_commit']['saved'] is False
    assert len(runtime.agent.short_term_memory.get_conversation_history(result.conversation_id))==2
    assert result.personalization_info['run']['status']=='partial'


def test_final_save_returns_reference_from_committed_row_and_default_save_returns_none(snapshot_case):
    from agent.run_context import activate_run
    case=snapshot_case;state=case.store.load_for_update('synthetic-a','synthetic-chat')
    with activate_run(case.context):
        assert case.store.save('synthetic-a','synthetic-chat',state) is None
        ref=case.store.save('synthetic-a','synthetic-chat',state,final_public_plan=True)
        assert ref['state_revision']==state.revision
        snapshot=case.read()
        assert all(ref[key]==snapshot[key] for key in ('snapshot_id','run_id','task_id','task_version','state_revision','payload_sha256'))
    ref['payload_sha256']='0'*64
    assert case.read()['payload_sha256']!='0'*64


def test_commit_error_cannot_return_reference_or_advance_snapshot_revision(snapshot_case,monkeypatch):
    from agent.run_context import activate_run
    case=snapshot_case;state=case.store.load_for_update('synthetic-a','synthetic-chat');revision=state.revision;returned=[]
    original=case.store._connect
    class CommitFailure:
        def __init__(self,conn):self.conn=conn
        def __getattr__(self,name):return getattr(self.conn,name)
        def commit(self):raise sqlite3.OperationalError('synthetic commit failure')
    with activate_run(case.context):
        with monkeypatch.context() as patch:
            patch.setattr(case.store,'_connect',lambda:CommitFailure(original()))
            with pytest.raises(sqlite3.OperationalError):
                returned.append(case.store.save('synthetic-a','synthetic-chat',state,final_public_plan=True))
    assert returned==[] and state.revision==revision and case.read() is None
    assert case.store.load_for_update('synthetic-a','synthetic-chat').revision==revision


@pytest.mark.parametrize('kind',['cancel','deadline'])
def test_stop_after_identity_select_rolls_back_without_reference(snapshot_case,monkeypatch,kind):
    from agent.run_context import activate_run
    from agent.trace import JobCancelled
    from agent.tool_runtime import RunBudget,RuntimeLimit
    case=snapshot_case;clock=[0.0];returned=[];fired=[]
    if kind=='deadline':case.context.budget=RunBudget(timeout_seconds=1,clock=lambda:clock[0],cancel_event=case.context.cancel_event)
    original=case.store._connect
    def connect():
        conn=original()
        def trace(sql):
            if sql.startswith('SELECT snapshot_id,run_id,task_id,task_version,state_revision,payload_sha256 FROM'):
                fired.append(True)
                if kind=='cancel':case.context.cancel_event.set()
                else:clock[0]=2.0
        conn.set_trace_callback(trace);return conn
    monkeypatch.setattr(case.store,'_connect',connect)
    with pytest.raises(JobCancelled if kind=='cancel' else RuntimeLimit),activate_run(case.context):
        returned.append(case.store.save('synthetic-a','synthetic-chat',case.store.load_for_update('synthetic-a','synthetic-chat'),final_public_plan=True))
    assert fired and returned==[] and case.read() is None


def test_command_replay_history_edit_and_cold_recovery_keep_original_reference(runtime,monkeypatch):
    from agent.commands import read_command_status
    from server import conversation_archive as archive
    first=generate(runtime);ref=deepcopy(first.personalization_info['public_plan_ref'])
    before=len(runtime.model.calls),len(runtime.provider.requests)
    replay=generate(runtime)
    assert replay.personalization_info['public_plan_ref']==ref and replay.personalization_info['command']['replayed']
    assert before==(len(runtime.model.calls),len(runtime.provider.requests))
    second=runtime.agent.chat_enhanced('synthetic-a','第1天改去博物馆',conversation_id=first.conversation_id,command_id='f'*32)
    other=second.personalization_info['public_plan_ref']
    assert other['run_id']!=ref['run_id'] and other['task_id']==ref['task_id'] and other['task_version']>ref['task_version']
    monkeypatch.setattr(archive,'archive_path',lambda:runtime.agent.short_term_memory.db_path)
    history=archive.read_history('synthetic-a',first.conversation_id)
    assert [item['metadata']['public_plan_ref'] for item in history if item['role']=='assistant']==[ref,other]
    before=len(runtime.model.calls),len(runtime.provider.requests)
    cold=read_command_status('synthetic-a','e'*32)
    assert cold['result']['personalization']['public_plan_ref']==ref
    assert before==(len(runtime.model.calls),len(runtime.provider.requests))
    cold['result']['personalization']['public_plan_ref']['task_version']=999
    assert first.personalization_info['public_plan_ref']==ref


def test_navigation_does_not_relabel_old_snapshot_as_current_final(runtime):
    first=generate(runtime);before=len(runtime.model.calls),len(runtime.provider.requests)
    second=runtime.agent.chat_enhanced('synthetic-a','第1天怎么安排',conversation_id=first.conversation_id,command_id='f'*32)
    assert 'public_plan_ref' not in second.personalization_info
    assert before==(len(runtime.model.calls),len(runtime.provider.requests))
    messages=runtime.agent.short_term_memory.get_conversation_history(first.conversation_id)
    assert 'public_plan_ref' not in messages[-1].get('metadata',{})


@pytest.mark.parametrize('corrupt',['schema_bool','schema_float','task_bool','revision_float','hash','id','scope','delivery','extra','missing'])
def test_bad_legacy_metadata_reference_is_omitted_without_losing_text_or_card(corrupt):
    from agent.travel.public_plan_reference import reference_from_snapshot
    from server.conversation_archive import _display_message
    ref=reference_from_snapshot({'snapshot_id':'r:travel:final_public','run_id':'r','task_id':'t',
        'task_version':2,'state_revision':3,'payload_sha256':'a'*64})
    if corrupt=='schema_bool':ref['schema_version']=True
    elif corrupt=='schema_float':ref['schema_version']=1.0
    elif corrupt=='task_bool':ref['task_version']=True
    elif corrupt=='revision_float':ref['state_revision']=3.0
    elif corrupt=='hash':ref['payload_sha256']='private-invalid'
    elif corrupt=='id':ref['snapshot_id']='different:travel:final_public'
    elif corrupt=='scope':ref['scope']='full_plan'
    elif corrupt=='delivery':ref['response_delivery']='delivered'
    elif corrupt=='extra':ref['private']='private-synthetic'
    else:ref.pop('task_id')
    item={'role':'assistant','content':'旧正文保留','metadata':{'public_plan_ref':ref,'presentation':{
        'schema_version':1,'presentation_status':'omitted_private_location','tool_result':{'request_kind':'route'}}}}
    view=_display_message(item)
    assert view['content']=='旧正文保留' and 'public_plan_ref' not in view['metadata']
    assert view['metadata']['presentation']['presentation_status']=='omitted_private_location'
    assert 'private-synthetic' not in json.dumps(view)


@pytest.mark.parametrize('command',[False,True])
def test_stm_failure_does_not_erase_committed_snapshot_or_claim_delivery(runtime,monkeypatch,command):
    from agent.commands import CommandUnavailable
    from agent.run_journal import RunJournal
    from agent.run_context import current_run
    contexts=[]
    def fail(*args,**kwargs):contexts.append(current_run());return False
    monkeypatch.setattr(runtime.agent,'_save_conversation',fail)
    if command:
        with pytest.raises(CommandUnavailable):generate(runtime)
    else:
        result=runtime.agent.chat_enhanced('synthetic-a','杭州一日游',start_new=True)
        assert result.personalization_info['conversation_commit']['saved'] is False
        assert result.personalization_info['public_plan_ref']['response_delivery']=='unknown'
    context=contexts[0]
    saved=RunJournal(runtime.agent._dialogue_store).public_plan('synthetic-a',context.conversation_id,context.run_id)
    assert saved is not None and saved['response_delivery']=='unknown'


def test_json_sse_jobs_serialize_reference_bound_to_each_original_run(runtime,monkeypatch):
    from server.router import RouterRegistry
    from server.routers.chat import register_chat_routes
    import server.chat_jobs as jobs_module
    import llm.user_keys
    import utils.geolocate
    from agent.run_journal import RunJournal
    jobs=jobs_module.ChatJobStore(max_running=1)
    monkeypatch.setattr(jobs_module,'get_chat_job_store',lambda:jobs)
    monkeypatch.setattr(llm.user_keys,'has_key',lambda *a:True)
    monkeypatch.setattr(utils.geolocate,'best_location',lambda **kw:SimpleNamespace(to_dict=lambda:{}))
    registry=RouterRegistry();register_chat_routes(registry);refs=[]
    try:
        for index,path in enumerate(('/api/chat/enhanced','/api/chat/stream-trace','/api/chat/jobs')):
            output=[]
            host=SimpleNamespace(current_user={'user_id':'synthetic-a'},agent=runtime.agent,path=path,
                headers={},client_address=('127.0.0.1',0),wfile=io.BytesIO(),send_response=lambda *a:None,
                send_header=lambda *a:None,end_headers=lambda:None,send_json=lambda value,**kw:output.append(value))
            registry.find('POST',path).handler(host,{'message':'杭州一日游','start_new':True,'command_id':str(index+1)*32})
            if index==0:result=output[-1]
            elif index==1:
                text=host.wfile.getvalue().decode('utf-8');assert 'event: error' not in text
                result=json.loads(text.split('event: done\ndata: ',1)[1].split('\n\n',1)[0])
            else:
                deadline=time.monotonic()+8
                while True:
                    polled=jobs.poll('synthetic-a',output[-1]['job_id'])
                    if polled['status']!='running':break
                    assert time.monotonic()<deadline;time.sleep(.01)
                assert polled['status']=='done';result=polled['result']
            info=result['personalization'];ref=info['public_plan_ref'];refs.append(ref)
            snapshot=RunJournal(runtime.agent._dialogue_store).public_plan('synthetic-a',result['conversation_id'],info['run']['run_id'])
            assert ref['payload_sha256']==snapshot['payload_sha256'] and ref['run_id']==info['run']['run_id']
            history=runtime.agent.short_term_memory.get_conversation_history(result['conversation_id'])
            assert history[-1]['metadata']['public_plan_ref']==ref and ref['response_delivery']=='unknown'
    finally:jobs.shutdown(wait=True)
    assert len({ref['snapshot_id'] for ref in refs})==3
