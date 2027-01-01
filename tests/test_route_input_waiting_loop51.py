"""Explicit unexecuted route input questions share the sealed waiting contract."""
import os
from pathlib import Path
import json
import sqlite3
import subprocess
import sys
from threading import Event
from types import SimpleNamespace
import pytest
from tests.test_route_handler_loop13 import routing,runtime
from tests.test_chat_polling import routes,Handler,call,finished
from tests.test_transport_cancellation_loop46 import StreamHandler

@pytest.fixture(autouse=True)
def source_scope(monkeypatch):
    import agent.domain_execution,agent.travel.route_handler
    # 默认校验本仓库源码树；发布核验时用 LOOP51_EXPECTED_ROOT 指向被核验的源码根。
    # 测试自身也会读取该变量（子进程冷读），缺失时在本次测试内补上，不污染进程环境。
    if not os.environ.get('LOOP51_EXPECTED_ROOT'):
        monkeypatch.setenv('LOOP51_EXPECTED_ROOT',str(Path(__file__).resolve().parents[1]))
    root=Path(os.environ['LOOP51_EXPECTED_ROOT'])
    assert Path(agent.domain_execution.__file__).resolve()==root/'src/agent/domain_execution.py'
    assert Path(agent.travel.route_handler.__file__).resolve()==root/'src/agent/travel/route_handler.py'

@pytest.fixture
def nav(routing,monkeypatch):
    import agent.cache.query_cache as cache
    monkeypatch.setattr(cache,'DATA_DIR',routing.runtime.directory)
    monkeypatch.setattr(cache,'_cache_instance',None)
    return routing

def test_real_home_origin_question_is_waiting_without_tool_execution(nav):
    result=nav.runtime.agent.chat_enhanced('synthetic-a','从我家到北京国贸怎么走',start_new=True,command_id='a'*32)
    info=result.personalization_info
    assert info['domain_execution']['handler']=='point_to_point_route_v1'
    assert result.tool_result['missing_fields']==['origin'] and result.tool_result['routes']==[]
    assert not nav.calls and not nav.runtime.model.calls and info['run']['budget']['tool_calls']==0
    assert info['run']['status']==info['command']['status']=='waiting_user'
    assert info['domain_execution']['validation']=={'status':'waiting_user','scope':'required_route_endpoints','problems':['missing_origin']}
    assert result.trace[-1]['status']=='waiting_user'

def test_shared_domain_validation_accepts_explicit_waiting_status():
    from agent.domain_execution import DomainValidation
    value=DomainValidation('waiting_user','required_route_endpoints',('missing_origin',))
    assert value.status=='waiting_user'

class WaitingHandler:
    domain='travel'
    name='synthetic_explicit_input'
    def __init__(self,saved=True,fail=None,partial=False):self.saved,self.fail,self.partial=saved,fail,partial;self.context=None
    def prepare(self,invocation):
        from agent.run_context import current_run
        self.context=current_run();return invocation
    def propose(self,work):return work
    def execute(self,work):return work
    def validate(self,work):
        from agent.domain_execution import DomainValidation
        return DomainValidation('waiting_user','required_route_endpoints',('missing_origin',))
    def revision_requested(self,*args):raise AssertionError('waiting must not auto-revise')
    def finalize(self,work,validation):
        if self.partial:self.context.completion_status='partial'
        if self.fail is not None:raise self.fail
        info={} if self.saved is None else {'conversation_commit':{'saved':self.saved}}
        return SimpleNamespace(personalization_info=info,message='合成的明确补充问题',tool_result=None,conversation_id=work.conversation_id)

def run_waiting(handler):
    from agent.domain_execution import run_domain,DomainInvocation
    from agent.run_context import scoped_agent_run
    @scoped_agent_run
    def run(self,user_id,message,conversation_id):return run_domain(handler,DomainInvocation(user_id,conversation_id,message))
    return run(object(),'synthetic-a','synthetic-input','chat-a')

@pytest.mark.parametrize('saved',[True,False,None])
def test_common_runner_waiting_skips_revision_and_still_requires_reply_commit(saved):
    handler=WaitingHandler(saved=saved);result=run_waiting(handler)
    expected='waiting_user' if saved is True else 'partial'
    assert result.personalization_info['run']['status']==expected
    domain=result.personalization_info['domain_execution']
    assert domain['phases']==['prepare','propose','execute','validate','finalize']
    assert domain['validation']['status']=='waiting_user' and domain['revision']=={'status':'not_requested'}

def test_domain_waiting_does_not_override_an_existing_partial_result():
    assert run_waiting(WaitingHandler(partial=True)).personalization_info['run']['status']=='partial'

@pytest.mark.parametrize('cancelled',[False,True])
def test_finalize_failure_or_cancel_is_never_a_waiting_completion(cancelled):
    from agent.trace import JobCancelled
    error=JobCancelled() if cancelled else RuntimeError('synthetic-finalize-error')
    handler=WaitingHandler(fail=error)
    with pytest.raises(type(error)) as caught:run_waiting(handler)
    assert caught.value is error and handler.context.status==('cancelled' if cancelled else 'failed')
    assert handler.context.completion_status=='done'

def test_unscoped_domain_metadata_does_not_create_a_run_or_database(tmp_path):
    from agent.domain_execution import run_domain,DomainInvocation
    from agent.run_context import current_run
    result=run_domain(WaitingHandler(),DomainInvocation('synthetic-a','chat-a','synthetic-input'))
    assert current_run() is None and 'run' not in result.personalization_info
    assert result.personalization_info['domain_execution']['validation']['status']=='waiting_user'
    assert list(tmp_path.iterdir())==[]

HOME='从我家到北京国贸怎么走'
def ask(nav,message=HOME,cid=None,key='a'*32,**kwargs):
    return nav.runtime.agent.chat_enhanced('synthetic-a',message,conversation_id=cid,start_new=cid is None,command_id=key,**kwargs)

def test_missing_both_endpoints_is_an_unexecuted_question(nav):
    result=ask(nav,'从北京西单怎么走')
    assert result.tool_result['missing_fields']==['origin','destination']
    assert result.personalization_info['run']['status']=='waiting_user'
    assert result.personalization_info['run']['budget']['tool_calls']==0 and not nav.calls

def test_old_question_replay_does_not_rewind_a_later_route(nav):
    first=ask(nav);agent=nav.runtime.agent
    newer=ask(nav,'从北京西单到北京国贸怎么走',first.conversation_id,'b'*32)
    assert newer.personalization_info['run']['status']=='done' and len(nav.calls)==1
    assert newer.personalization_info['run']['run_id']!=first.personalization_info['run']['run_id']
    before=agent._dialogue_store.load('synthetic-a',first.conversation_id)
    history=agent.short_term_memory.get_conversation_history(first.conversation_id)
    with sqlite3.connect(agent._dialogue_store.path) as conn:count=conn.execute('SELECT COUNT(*) FROM agent_runs').fetchone()[0]
    replay=ask(nav)
    assert replay.message==first.message and replay.trace==first.trace
    assert replay.personalization_info['run']['run_id']==first.personalization_info['run']['run_id']
    assert replay.personalization_info['run']['status']=='waiting_user' and replay.personalization_info['command']['replayed'] is True
    assert agent._dialogue_store.load('synthetic-a',first.conversation_id)==before
    assert agent.short_term_memory.get_conversation_history(first.conversation_id)==history and len(nav.calls)==1
    with sqlite3.connect(agent._dialogue_store.path) as conn:assert conn.execute('SELECT COUNT(*) FROM agent_runs').fetchone()[0]==count

def test_cold_and_independent_reader_restore_only_the_saved_route_question(nav,monkeypatch):
    from agent.commands import read_command_status
    first=ask(nav);agent=nav.runtime.agent;paths=(agent._dialogue_store.path,agent.short_term_memory.db_path)
    before=[p.read_bytes() for p in paths];connect=sqlite3.connect
    def readonly(*args,**kwargs):
        conn=connect(*args,**kwargs)
        forbidden={sqlite3.SQLITE_INSERT,sqlite3.SQLITE_UPDATE,sqlite3.SQLITE_DELETE,sqlite3.SQLITE_CREATE_TABLE,sqlite3.SQLITE_ALTER_TABLE}
        conn.set_authorizer(lambda action,*args:sqlite3.SQLITE_DENY if action in forbidden else sqlite3.SQLITE_OK)
        return conn
    with monkeypatch.context() as patch:
        patch.setattr(sqlite3,'connect',readonly)
        value=read_command_status('synthetic-a','a'*32)
        assert read_command_status('synthetic-b','a'*32) is None
    assert value['status']=='waiting_user' and value['result']['tool_result']['missing_fields']==['origin']
    assert value['result']['personalization']['domain_execution']['validation']['scope']=='required_route_endpoints'
    assert 'cancel_ref' not in value and [p.read_bytes() for p in paths]==before
    code="""
from pathlib import Path
import sys,json
sys.path.insert(0,sys.argv[1]);import agent.commands as c
c.command_read_paths=lambda:(Path(sys.argv[2]),Path(sys.argv[3]))
value=c.read_command_status('synthetic-a','a'*32)
assert 'agent.core' not in sys.modules
print(json.dumps(value))
"""
    result=subprocess.run([sys.executable,'-X','utf8','-c',code,str(Path(os.environ['LOOP51_EXPECTED_ROOT'])/'src'),*map(str,paths)],capture_output=True,text=True,encoding='utf-8',timeout=20)
    assert result.returncode==0,result.stderr
    restored=json.loads(result.stdout)
    assert restored['status']=='waiting_user' and restored['result']['message']==first.message
    assert [p.read_bytes() for p in paths]==before and not nav.calls

def test_default_origin_keeps_current_gps_and_never_overwrites_home(nav):
    from tests.test_location_map_precision import gps
    first=ask(nav,'去北京国贸怎么走',user_location=gps())
    assert first.personalization_info['run']['status']=='done' and first.tool_result['origin']=='当前位置'
    assert len(nav.calls)==1
    second=ask(nav,key='b'*32,user_location=gps())
    assert second.personalization_info['run']['status']=='waiting_user'
    assert second.tool_result['missing_fields']==['origin'] and len(nav.calls)==1

def test_default_origin_without_precise_gps_keeps_the_original_failure_partial(nav):
    result=ask(nav,'去北京国贸怎么走')
    assert result.tool_result['origin']=='当前位置' and result.tool_result['provider_code']=='PRECISE_LOCATION_REQUIRED'
    assert result.personalization_info['run']['status']=='partial'
    assert result.personalization_info['domain_execution']['validation']['status']=='partial'
    assert result.personalization_info['run']['budget']['tool_calls']==1 and not nav.calls

@pytest.mark.parametrize('keyed',[False,True])
def test_actual_question_save_failure_has_precedence(nav,monkeypatch,keyed):
    from agent.commands import CommandUnavailable,CommandLedger
    monkeypatch.setattr(nav.runtime.agent,'_save_conversation',lambda *args,**kwargs:False)
    if keyed:
        with pytest.raises(CommandUnavailable):ask(nav)
        assert CommandLedger(nav.runtime.agent._dialogue_store).get('synthetic-a','a'*32)['status']=='failed'
    else:
        result=ask(nav,key=None)
        assert result.personalization_info['run']['status']=='partial' and result.trace[-1]['status']!='waiting_user'
    assert not nav.calls

@pytest.mark.parametrize('transport',['json','sse','jobs'])
def test_navigation_question_has_the_same_saved_business_state_in_all_transports(nav,routes,transport):
    registry,store,_=routes;handler=(StreamHandler if transport=='sse' else Handler)(user='synthetic-a',agent=nav.runtime.agent)
    data={'message':HOME,'start_new':True,'command_id':'a'*32}
    try:
        if transport=='json':
            call(registry,handler,'POST','/api/chat/enhanced',data);status,value=handler.response;assert status==200
        elif transport=='sse':
            call(registry,handler,'POST','/api/chat/stream-trace',data)
            block=next(x for x in handler.wfile.getvalue().decode('utf-8').split('\n\n') if x.startswith('event: done\n'))
            value=json.loads(block.split('\ndata: ',1)[1])
        else:
            call(registry,handler,'POST','/api/chat/jobs',data);_,accepted=handler.response
            job=finished(store,'synthetic-a',accepted['job_id']);assert job['status']=='done';value=job['result']
        assert value['personalization']['run']['status']==value['personalization']['command']['status']=='waiting_user'
        assert value['personalization']['domain_execution']['validation']['scope']=='required_route_endpoints'
        assert value['tool_result']['routes']==[] and value['trace'][-1]['status']=='waiting_user'
        with store.inline_turn('synthetic-a'):pass
        assert not nav.calls and not nav.runtime.model.calls
    finally:store.shutdown(wait=True)

def test_persistent_turn_cancellation_at_wait_marker_prevents_the_question_commit(nav,monkeypatch):
    import agent.turn_runtime as domain
    from agent.trace import JobCancelled
    from agent.commands import CommandLedger
    event=Event();original=domain.mark_waiting_for_user
    def stop(*args):event.set();return original(*args)
    monkeypatch.setattr(domain,'mark_waiting_for_user',stop)
    with pytest.raises(JobCancelled):ask(nav,cancel_event=event)
    row=CommandLedger(nav.runtime.agent._dialogue_store).get('synthetic-a','a'*32)
    assert row['status']=='cancelled'
    assert not nav.runtime.agent.short_term_memory.get_conversation_history(row['conversation_id'])
    assert not nav.calls
