"""Current explicit intake questions are sealed waiting turns, not active workers."""
import os
from pathlib import Path
import json
import sqlite3
import subprocess
import sys
from threading import Event
import pytest
from tests.test_agent_stage_tasks_loop11 import runtime
from tests.test_chat_polling import routes,Handler,call,finished
from tests.test_transport_cancellation_loop46 import StreamHandler

@pytest.fixture(autouse=True)
def source_scope(runtime,monkeypatch):
    import agent.core
    import agent.cache.query_cache as cache
    monkeypatch.setattr(cache,'DATA_DIR',runtime.directory)
    monkeypatch.setattr(cache,'_cache_instance',None)
    assert Path(agent.core.__file__).resolve()==Path(os.environ['LOOP50_EXPECTED_ROOT'])/'src/agent/core.py'

def turn(runtime,text,cid=None,key='a'*32):
    return runtime.agent.chat_enhanced('synthetic-a',text,conversation_id=cid,start_new=cid is None,command_id=key)

def begin(runtime):
    first=turn(runtime,'我家3人住北京，有冰箱和洗衣机，每月电费200元，不用燃气，请给我家庭节能方案')
    return first,turn(runtime,'补充精算信息',first.conversation_id,'b'*32)

def test_explicit_nonempty_intake_is_waiting(runtime):
    first,result=begin(runtime)
    assert result.personalization_info['understanding']['act']=='update'
    assert result.personalization_info['understanding']['rule']=='intake_opt_in'
    assert result.personalization_info['energy_intake_active'] is True
    assert result.personalization_info['run']['status']==result.personalization_info['command']['status']=='waiting_user'
    assert result.trace[-1]['status']=='waiting_user'
    assert not runtime.model.calls and not runtime.provider.requests

def snapshot(runtime,cid):
    agent=runtime.agent
    return (agent._dialogue_store.load('synthetic-a',cid),agent.profile_manager.get_profile('synthetic-a',refresh=True),
            [p.read_bytes() for p in (agent._dialogue_store.path,agent.short_term_memory.db_path)])

def test_old_question_replay_does_not_rewind_answered_queue_or_duplicate_plans(runtime):
    from agent.commands import read_command_status,CommandLedger
    first,old=begin(runtime)
    newer=turn(runtime,'90平米',first.conversation_id,'c'*32)
    before=snapshot(runtime,first.conversation_id)
    ledger=CommandLedger(runtime.agent._dialogue_store);record=ledger.get('synthetic-a','b'*32)
    with sqlite3.connect(runtime.agent._dialogue_store.path) as conn:runs=conn.execute('SELECT COUNT(*) FROM agent_runs').fetchone()[0]
    with sqlite3.connect(runtime.directory/'households.db') as conn:plans=conn.execute('SELECT COUNT(*) FROM household_plans').fetchone()[0]
    replay=turn(runtime,'补充精算信息',first.conversation_id,'b'*32)
    assert replay.message==old.message and replay.personalization_info['run']==old.personalization_info['run']
    assert replay.personalization_info['command']['replayed'] is True
    assert newer.personalization_info['run']['run_id']!=old.personalization_info['run']['run_id']
    after=snapshot(runtime,first.conversation_id)
    assert after[:2]==before[:2] and after[2][1]==before[2][1]
    assert {k:v for k,v in ledger.get('synthetic-a','b'*32).items() if k!='updated_at'}=={k:v for k,v in record.items() if k!='updated_at'}
    with sqlite3.connect(runtime.agent._dialogue_store.path) as conn:assert conn.execute('SELECT COUNT(*) FROM agent_runs').fetchone()[0]==runs
    with sqlite3.connect(runtime.directory/'households.db') as conn:assert conn.execute('SELECT COUNT(*) FROM household_plans').fetchone()[0]==plans
    value=read_command_status('synthetic-a','b'*32)
    assert value['status']=='waiting_user' and value['result']['personalization']['energy_intake_active'] is True
    assert read_command_status('synthetic-b','b'*32) is None
    assert not runtime.model.calls and not runtime.provider.requests

def test_independent_cold_reader_recovers_intake_question_without_agent(runtime):
    first,question=begin(runtime);agent=runtime.agent
    before=snapshot(runtime,first.conversation_id)
    code="""
from pathlib import Path
import sys,json
sys.path.insert(0,sys.argv[1]);import agent.commands as commands
commands.command_read_paths=lambda:(Path(sys.argv[2]),Path(sys.argv[3]))
value=commands.read_command_status('synthetic-a','b'*32)
assert 'agent.core' not in sys.modules
print(json.dumps(value))
"""
    result=subprocess.run([sys.executable,'-X','utf8','-c',code,str(Path(os.environ['LOOP50_EXPECTED_ROOT'])/'src'),
        str(agent._dialogue_store.path),str(agent.short_term_memory.db_path)],capture_output=True,text=True,encoding='utf-8',timeout=20)
    assert result.returncode==0,result.stderr
    value=json.loads(result.stdout)
    assert value['status']=='waiting_user' and value['result']['message']==question.message
    assert value['result']['personalization']['energy_intake_active'] is True
    assert snapshot(runtime,first.conversation_id)==before

def test_empty_opt_in_is_done_without_a_current_question(runtime,monkeypatch):
    first,_=begin(runtime)
    import agent.energy.intake as intake
    monkeypatch.setattr(intake,'compute_intake_queue',lambda profile:[])
    result=turn(runtime,'补充精算信息',first.conversation_id,'c'*32)
    assert result.personalization_info['energy_intake_active'] is False
    assert '没有需要补充' in result.message
    assert result.personalization_info['run']['status']=='done'
    assert 'energy_intake' not in runtime.agent._dialogue_store.load('synthetic-a',first.conversation_id)

@pytest.mark.parametrize('text',['够了','取消'])
def test_explicit_intake_end_does_not_keep_waiting(runtime,text):
    first,_=begin(runtime)
    result=turn(runtime,text,first.conversation_id,'c'*32)
    assert result.personalization_info['run']['status']==result.personalization_info['command']['status']=='done'
    assert 'energy_intake' not in runtime.agent._dialogue_store.load('synthetic-a',first.conversation_id)
    assert not runtime.model.calls and not runtime.provider.requests

def test_unknown_answer_keeps_missing_value_and_waits_for_the_next_field(runtime):
    from agent.energy.personalization import resolve_profile
    from agent.energy.household_store import load_profile
    first,_=begin(runtime)
    result=turn(runtime,'不知道',first.conversation_id,'c'*32)
    assert result.personalization_info['run']['status']=='waiting_user'
    assert 'home_size_sqm' not in result.personalization_info['remaining_fields']
    profile,_=resolve_profile('synthetic-a',runtime.agent.profile_manager.get_profile('synthetic-a',refresh=True),load_profile('synthetic-a'))
    assert profile.home_size_sqm is None and profile.intake_answers['home_size_sqm']['status']=='unknown'

def test_blocked_plan_stays_partial_but_a_later_explicit_answer_can_wait(runtime):
    first=turn(runtime,'给我家庭节能方案')
    assert first.personalization_info['run']['status']=='partial'
    assert first.personalization_info['should_intake'] is True
    result=turn(runtime,'3人',first.conversation_id,'b'*32)
    assert result.personalization_info['understanding']['act']=='update'
    assert result.personalization_info['run']['status']=='waiting_user'
    assert result.personalization_info['remaining_fields']==['appliances']
    assert not runtime.model.calls and not runtime.provider.requests

def test_knowledge_interrupt_is_not_captured_by_old_intake_and_resume_asks_again(runtime):
    first,_=begin(runtime)
    knowledge=turn(runtime,'什么是碳中和？',first.conversation_id,'c'*32)
    assert knowledge.personalization_info['understanding']['act']=='explain'
    assert knowledge.personalization_info['run']['status']!='waiting_user'
    state=runtime.agent._dialogue_store.load('synthetic-a',first.conversation_id)
    assert state['intake_paused'] is True and state['energy_intake']
    calls=len(runtime.model.calls),len(runtime.provider.requests)
    result=turn(runtime,'继续节能',first.conversation_id,'d'*32)
    assert result.personalization_info['understanding']['relation']=='resume'
    assert result.personalization_info['run']['status']=='waiting_user'
    assert (len(runtime.model.calls),len(runtime.provider.requests))==calls

def test_preview_answers_wait_without_committing_personal_facts(runtime,monkeypatch):
    import agent.energy.delegation as delegation
    from agent.energy.household_store import load_profile
    monkeypatch.setattr(delegation,'get_delegation_level',lambda uid,**kwargs:3)
    before=runtime.agent.profile_manager.get_profile('synthetic-a',refresh=True)
    first,_=begin(runtime)
    result=turn(runtime,'90平米',first.conversation_id,'c'*32)
    assert result.personalization_info['run']['status']=='waiting_user'
    assert result.personalization_info['profile_commit']['mode']=='preview'
    assert runtime.agent.profile_manager.get_profile('synthetic-a',refresh=True)==before
    assert load_profile('synthetic-a') is None
    state=runtime.agent._dialogue_store.load('synthetic-a',first.conversation_id)
    assert state['household_preview']['home_size_sqm']==90

@pytest.mark.parametrize('keyed',[False,True])
def test_question_save_failure_precedes_waiting(runtime,monkeypatch,keyed):
    from agent.commands import CommandLedger,CommandUnavailable
    first,_=begin(runtime)
    monkeypatch.setattr(runtime.agent,'_save_conversation',lambda *args,**kwargs:False)
    if keyed:
        with pytest.raises(CommandUnavailable):turn(runtime,'90平米',first.conversation_id,'c'*32)
        assert CommandLedger(runtime.agent._dialogue_store).get('synthetic-a','c'*32)['status']=='failed'
    else:
        result=turn(runtime,'90平米',first.conversation_id,None)
        assert result.personalization_info['run']['status']=='partial' and result.trace[-1]['status']!='waiting_user'

def test_failed_fact_commit_does_not_advance_or_label_a_question_waiting(runtime,monkeypatch):
    import agent.energy.personalization as personalization
    first,_=begin(runtime);before=runtime.agent._dialogue_store.load('synthetic-a',first.conversation_id)['energy_intake']
    monkeypatch.setattr(personalization,'remember_confirmed',lambda *args,**kwargs:False)
    result=turn(runtime,'90平米',first.conversation_id,'c'*32)
    assert result.personalization_info['energy_intake_active'] is True
    assert result.personalization_info['run']['status']=='partial' and result.trace[-1]['status']!='waiting_user'
    assert runtime.agent._dialogue_store.load('synthetic-a',first.conversation_id)['energy_intake']==before

def test_current_reask_branch_waits_without_accepting_a_rejected_parse(runtime,monkeypatch):
    import agent.energy.intake as intake
    first,_=begin(runtime);before=runtime.agent._dialogue_store.load('synthetic-a',first.conversation_id)['energy_intake']
    monkeypatch.setattr(intake,'parse_intake_patch',lambda *args,**kwargs:{})
    result=turn(runtime,'90平米',first.conversation_id,'c'*32)
    assert result.personalization_info['understanding']['act']=='update'
    assert '还不能作为该项数值' in result.message
    assert result.personalization_info['run']['status']=='waiting_user'
    assert runtime.agent._dialogue_store.load('synthetic-a',first.conversation_id)['energy_intake']==before

def test_cancellation_at_question_boundary_prevents_waiting_commit(runtime,monkeypatch):
    import agent.run_context as run_context
    from agent.commands import CommandLedger
    from agent.trace import JobCancelled
    first,_=begin(runtime);event=Event();original=run_context.mark_waiting_for_user
    before=runtime.agent.short_term_memory.get_conversation_history(first.conversation_id)
    def cancel(*args):event.set();return original(*args)
    monkeypatch.setattr(run_context,'mark_waiting_for_user',cancel)
    with pytest.raises(JobCancelled):runtime.agent.chat_enhanced('synthetic-a','补充精算信息',conversation_id=first.conversation_id,command_id='c'*32,cancel_event=event)
    assert CommandLedger(runtime.agent._dialogue_store).get('synthetic-a','c'*32)['status']=='cancelled'
    assert runtime.agent.short_term_memory.get_conversation_history(first.conversation_id)==before

@pytest.mark.parametrize('transport',['json','sse','jobs'])
def test_intake_question_has_the_same_business_waiting_status_in_all_transports(runtime,routes,transport):
    first,_=begin(runtime);registry,store,_=routes
    handler=(StreamHandler if transport=='sse' else Handler)(user='synthetic-a',agent=runtime.agent)
    data={'message':'补充精算信息','conversation_id':first.conversation_id,'command_id':'c'*32}
    try:
        if transport=='json':
            call(registry,handler,'POST','/api/chat/enhanced',data);status,value=handler.response;assert status==200
        elif transport=='sse':
            call(registry,handler,'POST','/api/chat/stream-trace',data)
            blocks=handler.wfile.getvalue().decode('utf-8').split('\n\n');block=next(x for x in blocks if x.startswith('event: done\n'))
            value=json.loads(block.split('\ndata: ',1)[1])
        else:
            call(registry,handler,'POST','/api/chat/jobs',data);_,accepted=handler.response
            job=finished(store,'synthetic-a',accepted['job_id']);assert job['status']=='done';value=job['result']
        assert value['personalization']['run']['status']==value['personalization']['command']['status']=='waiting_user'
        assert value['personalization']['energy_intake_active'] is True
        assert value['trace'][-1]['status']=='waiting_user'
        assert not runtime.model.calls and not runtime.provider.requests
    finally:
        store.shutdown()

def test_next_intake_question_after_answer_is_waiting(runtime):
    first,question=begin(runtime)
    result=turn(runtime,'90平米',first.conversation_id,'c'*32)
    assert result.personalization_info['understanding']['act']=='update'
    assert result.personalization_info['energy_intake_active'] is True
    assert 'home_size_sqm' not in result.personalization_info['remaining_fields']
    assert result.personalization_info['run']['status']==result.personalization_info['command']['status']=='waiting_user'
    assert result.trace[-1]['status']=='waiting_user'
    assert not runtime.model.calls and not runtime.provider.requests
