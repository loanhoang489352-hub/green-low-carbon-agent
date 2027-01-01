"""Explicit clarification is a sealed waiting turn, never completed planning."""
from contextvars import copy_context
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import pytest

from agent.run_journal import RunJournal
from agent.routing.demand import DialogueStateStore
from agent.routing.state_version import StateConflict
from agent.run_context import RunContext,RunScopeError,activate_run,bind_run_journal,mark_waiting_for_user,scoped_agent_run
from agent.commands import CommandLedger,CommandConflict,CommandUnavailable,read_command_status
from agent.run_cancellation import request_run_cancel
from agent.trace import JobCancelled
from tests.test_agent_stage_tasks_loop11 import runtime
from tests.test_chat_polling import routes,Handler,call,finished
from tests.test_transport_cancellation_loop46 import StreamHandler
from tests.test_command_receipts_loop8 import edit_archive


@pytest.fixture(autouse=True)
def source_scope():
    import agent.run_context,agent.run_journal,agent.commands
    expected=Path(os.environ['LOOP49_EXPECTED_ROOT'])
    for module,name in [(agent.run_context,'run_context'),(agent.run_journal,'run_journal'),(agent.commands,'commands')]:
        assert Path(module.__file__).resolve()==expected/f'src/agent/{name}.py'


def question(runtime,key='a'*32):
    return runtime.agent.chat_enhanced('synthetic-a','asdfghjkl',start_new=True,command_id=key)


def paths_for(runtime,monkeypatch):
    import agent.commands
    values=(runtime.agent._dialogue_store.path,runtime.agent.short_term_memory.db_path)
    monkeypatch.setattr(agent.commands,'command_read_paths',lambda:values)
    return values


def test_explicit_clarification_seals_run_and_command_as_waiting(runtime):
    result=runtime.agent.chat_enhanced('synthetic-a','asdfghjkl',start_new=True,command_id='a'*32)
    assert result.personalization_info['understanding']['act']=='clarify'
    assert result.personalization_info['run']['status']=='waiting_user'
    assert result.personalization_info['command']['status']=='waiting_user'
    assert result.message and not runtime.model.calls and not runtime.provider.requests


def test_journal_accepts_waiting_terminal_without_leaving_unfinished_work(tmp_path):
    store=DialogueStateStore(tmp_path/'state.db');journal=RunJournal(store,owner_epoch='synthetic-loop49-owner')
    journal.start('synthetic-run','synthetic-a','chat-a')
    journal.finish('synthetic-run','synthetic-a','chat-a',status='waiting_user',budget={})
    assert journal.get('synthetic-a','chat-a','synthetic-run')['status']=='waiting_user'
    assert journal.list_unfinished('synthetic-a','chat-a')==[]


@pytest.mark.parametrize('next_text, expected_status', [('你好', 'done'), ('杭州一日游', 'waiting_user')])
def test_waiting_replay_is_exact_and_does_not_execute_or_rollback_newer_task(runtime, next_text, expected_status):
    first=question(runtime);agent=runtime.agent
    assert first.trace[-1]['status']=='waiting_user'
    next_result=agent.chat_enhanced('synthetic-a',next_text,conversation_id=first.conversation_id,command_id='b'*32)
    assert next_result.personalization_info['run']['status']==expected_status
    assert next_result.personalization_info['run']['run_id']!=first.personalization_info['run']['run_id']
    before=agent._dialogue_store.load('synthetic-a',first.conversation_id)
    counts=(len(runtime.model.calls),len(runtime.provider.requests))
    replay=agent.chat_enhanced('synthetic-a','asdfghjkl',start_new=True,command_id='a'*32)
    assert replay.message==first.message and replay.trace==first.trace
    assert replay.personalization_info['run']['status']=='waiting_user' and replay.personalization_info['command']['replayed'] is True
    assert replay.personalization_info['run']['run_id']==first.personalization_info['run']['run_id']
    assert (len(runtime.model.calls),len(runtime.provider.requests))==counts
    assert agent._dialogue_store.load('synthetic-a',first.conversation_id)==before
    with pytest.raises(CommandConflict):agent.chat_enhanced('synthetic-a','changed-synthetic',start_new=True,command_id='a'*32)


def test_waiting_cold_read_is_owned_read_only_and_identical(runtime,monkeypatch):
    first=question(runtime);paths=paths_for(runtime,monkeypatch)
    before=[p.read_bytes() for p in paths];original=sqlite3.connect
    def connect(*args,**kwargs):
        conn=original(*args,**kwargs)
        forbidden={sqlite3.SQLITE_INSERT,sqlite3.SQLITE_UPDATE,sqlite3.SQLITE_DELETE,sqlite3.SQLITE_CREATE_TABLE,sqlite3.SQLITE_ALTER_TABLE}
        conn.set_authorizer(lambda action,*args:sqlite3.SQLITE_DENY if action in forbidden else sqlite3.SQLITE_OK)
        return conn
    with monkeypatch.context() as patch:
        patch.setattr(sqlite3,'connect',connect)
        value=read_command_status('synthetic-a','a'*32)
        assert read_command_status('synthetic-b','a'*32) is None
    assert value['status']=='waiting_user' and value['receipt_pending'] is False
    assert value['result']['message']==first.message
    assert value['result']['personalization']['run']==first.personalization_info['run']
    assert not any(k in value for k in ('cancel_ref','admission_cancel_ref'))
    assert [p.read_bytes() for p in paths]==before


def test_independent_process_recovers_waiting_without_agent_or_writes(runtime):
    first=question(runtime);agent=runtime.agent
    paths=(agent._dialogue_store.path,agent.short_term_memory.db_path);before=[p.read_bytes() for p in paths]
    code=r'''
from pathlib import Path
import json,sys
sys.path.insert(0,sys.argv[1]);import agent.commands as module
module.command_read_paths=lambda:(Path(sys.argv[2]),Path(sys.argv[3]))
value=module.read_command_status('synthetic-a','a'*32)
assert 'agent.core' not in sys.modules
print(json.dumps(value))
'''
    result=subprocess.run([sys.executable,'-X','utf8','-c',code,str(Path(os.environ['LOOP49_EXPECTED_ROOT'])/'src'),*map(str,paths)],
                          capture_output=True,text=True,encoding='utf-8',timeout=20)
    assert result.returncode==0,result.stderr
    value=json.loads(result.stdout);assert value['status']=='waiting_user' and value['result']['message']==first.message
    assert [p.read_bytes() for p in paths]==before


def test_missing_receipt_repair_reuses_the_waiting_artifact(runtime,monkeypatch):
    first=question(runtime);paths=paths_for(runtime,monkeypatch);agent=runtime.agent
    with sqlite3.connect(paths[0]) as conn:conn.execute("UPDATE agent_commands SET status='claimed',result_hash=NULL WHERE user_id=? AND command_id=?",('synthetic-a','a'*32))
    value=read_command_status('synthetic-a','a'*32)
    assert value['status']=='waiting_user' and value['receipt_pending'] is True
    counts=(len(runtime.model.calls),len(runtime.provider.requests))
    replay=agent.chat_enhanced('synthetic-a','asdfghjkl',start_new=True,command_id='a'*32)
    assert replay.message==first.message and replay.personalization_info['command']['status']=='waiting_user'
    assert CommandLedger(agent._dialogue_store).get('synthetic-a','a'*32)['status']=='waiting_user'
    assert (len(runtime.model.calls),len(runtime.provider.requests))==counts


def test_corrupt_waiting_archive_is_unavailable_and_never_reexecutes(runtime,monkeypatch):
    first=question(runtime);paths_for(runtime,monkeypatch);agent=runtime.agent
    def corrupt(messages):
        item=next(x for x in messages if x.get('metadata',{}).get('command_result'))
        item['metadata']['command_result']['payload_sha256']='0'*64
    edit_archive(agent,first.conversation_id,corrupt)
    assert read_command_status('synthetic-a','a'*32)['status']=='unavailable'
    with pytest.raises(CommandConflict):agent.chat_enhanced('synthetic-a','asdfghjkl',start_new=True,command_id='a'*32)
    assert not runtime.model.calls and not runtime.provider.requests


@pytest.mark.parametrize('keyed',[False,True])
def test_save_failure_has_precedence_over_waiting(runtime,monkeypatch,keyed):
    agent=runtime.agent;monkeypatch.setattr(agent,'_save_conversation',lambda *args,**kwargs:False)
    if keyed:
        with pytest.raises(CommandUnavailable):question(runtime)
        row=CommandLedger(agent._dialogue_store).get('synthetic-a','a'*32);assert row['status']=='failed'
    else:
        result=agent.chat_enhanced('synthetic-a','asdfghjkl',start_new=True)
        assert result.personalization_info['run']['status']=='partial'
        assert result.trace[-1]['status']!='waiting_user'


def test_failed_profile_commit_keeps_partial_instead_of_waiting(runtime,monkeypatch):
    import agent.profile_commit
    monkeypatch.setattr(agent.profile_commit,'commit_receipt',lambda trace:{'status':'failed','updated_fields':[]})
    result=question(runtime)
    assert result.personalization_info['run']['status']==result.personalization_info['command']['status']=='partial'
    assert result.trace[-1]['status']!='waiting_user'


def test_explicit_cancel_is_completed_acknowledgement_not_waiting(runtime):
    first=question(runtime)
    result=runtime.agent.chat_enhanced('synthetic-a','取消',conversation_id=first.conversation_id,command_id='b'*32)
    assert result.personalization_info['understanding']['act']=='cancel'
    assert result.personalization_info['run']['status']=='done'


def test_marker_checks_scope_does_not_override_partial_or_infer_question_marks():
    assert mark_waiting_for_user('synthetic-a','chat-a') is False
    context=RunContext('synthetic-a','chat-a')
    with activate_run(context):
        with pytest.raises(RunScopeError):mark_waiting_for_user('synthetic-b','chat-a')
        assert context.completion_status=='done'
        context.completion_status='partial';assert mark_waiting_for_user('synthetic-a','chat-a') is False
    assert context.status=='partial'
    from types import SimpleNamespace
    @scoped_agent_run
    def answer(self,user_id,message):return SimpleNamespace(message=message,personalization_info={},tool_result=None)
    assert answer(object(),'synthetic-a','合成回答里的问号？').personalization_info['run']['status']=='done'


def test_missing_committed_reply_cannot_claim_sealed_waiting():
    from types import SimpleNamespace
    @scoped_agent_run
    def ask(self,user_id,message,conversation_id=None):
        mark_waiting_for_user(user_id,conversation_id)
        return SimpleNamespace(message='合成补充问题',personalization_info={},tool_result=None)
    result=ask(object(),'synthetic-a','synthetic',conversation_id='chat-a')
    assert result.personalization_info['run']['status']=='partial'


def test_waiting_terminal_refuses_late_callback_and_new_cancel_intent(tmp_path):
    store=DialogueStateStore(tmp_path/'state.db');context=RunContext('synthetic-a','chat-a')
    with activate_run(context):
        bind_run_journal(store);snapshot=store.load_for_update('synthetic-a','chat-a');snapshot['synthetic']='retained'
        store.save('synthetic-a','chat-a',snapshot);copied=copy_context()
        assert mark_waiting_for_user('synthetic-a','chat-a')
    with pytest.raises(RunScopeError):copied.run(store.save,'synthetic-a','chat-a',snapshot)
    with pytest.raises(StateConflict):context.journal.finish(context.run_id,'synthetic-a','chat-a',status='done',budget={})
    receipt=request_run_cancel(store.path,'synthetic-a','chat-a',context.run_id)
    assert receipt['request_status']=='not_running' and receipt['run_status']=='waiting_user' and not receipt['cancellation_requested']
    assert store.load('synthetic-a','chat-a')=={'synthetic':'retained'}


def test_cancel_before_waiting_finish_cannot_be_acknowledged_as_waiting(tmp_path):
    store=DialogueStateStore(tmp_path/'state.db');journal=RunJournal(store,owner_epoch='synthetic-loop49-owner')
    journal.start('synthetic-run','synthetic-a','chat-a')
    assert request_run_cancel(store.path,'synthetic-a','chat-a','synthetic-run')['request_status']=='requested'
    with pytest.raises(JobCancelled):journal.finish('synthetic-run','synthetic-a','chat-a',status='waiting_user',budget={})
    assert journal.get('synthetic-a','chat-a','synthetic-run')['status']=='running'
    journal.finish('synthetic-run','synthetic-a','chat-a',status='cancelled',budget={},error_code='CANCELLED')
    assert request_run_cancel(store.path,'synthetic-a','chat-a','synthetic-run')['request_status']=='acknowledged'


def test_waiting_without_public_snapshot_compares_without_inventing_a_plan(tmp_path):
    store=DialogueStateStore(tmp_path/'state.db');journal=RunJournal(store,owner_epoch='synthetic-loop49-owner')
    for rid in ('synthetic-left','synthetic-right'):
        journal.start(rid,'synthetic-a','chat-a');journal.finish(rid,'synthetic-a','chat-a',status='waiting_user',budget={})
    assert journal.public_plan('synthetic-a','chat-a','synthetic-left') is None
    plans=journal.compare_public_plans('synthetic-a','chat-a','synthetic-left','synthetic-right')
    assert plans['comparison_status']=='missing_final_snapshot' and plans['left']['run_status']=='waiting_user'
    assert plans['left']['snapshot_status']=='not_committed'
    observed=journal.compare_observations('synthetic-a','chat-a','synthetic-left','synthetic-right')
    assert observed['left']['run_status']=='waiting_user' and observed['left']['observation_count']==0
    assert journal.compare_public_plans('synthetic-b','chat-a','synthetic-left','synthetic-right') is None


@pytest.mark.parametrize('transport',['json','sse','jobs'])
def test_real_business_waiting_is_shared_by_all_transports(runtime,routes,transport):
    registry,store,_=routes
    handler=(StreamHandler if transport=='sse' else Handler)(user='synthetic-a',agent=runtime.agent)
    data={'message':'asdfghjkl','start_new':True,'command_id':'a'*32}
    try:
        if transport=='json':
            call(registry,handler,'POST','/api/chat/enhanced',data);status,value=handler.response;assert status==200
        elif transport=='sse':
            call(registry,handler,'POST','/api/chat/stream-trace',data)
            blocks=handler.wfile.getvalue().decode('utf-8').split('\n\n')
            block=next(x for x in blocks if x.startswith('event: done\n'))
            value=json.loads(block.split('\ndata: ',1)[1])
        else:
            call(registry,handler,'POST','/api/chat/jobs',data);_,accepted=handler.response
            job=finished(store,'synthetic-a',accepted['job_id']);assert job['status']=='done';value=job['result']
        assert value['personalization']['run']['status']=='waiting_user'
        assert value['personalization']['command']['status']=='waiting_user'
        with store.inline_turn('synthetic-a'):pass
        assert not runtime.model.calls and not runtime.provider.requests
    finally:store.shutdown(wait=True)


@pytest.mark.parametrize('scenario',['waiting_user','done','partial','pending','missing','foreign','cancel','trace'])
def test_actual_frontend_recovery_consumes_waiting_without_replay(scenario):
    node=shutil.which('node');assert node,'native Node required for the isolated UI contract'
    root=Path(os.environ['LOOP49_EXPECTED_ROOT'])
    result=subprocess.run([node,str(root/'tests/waiting_user_recovery_loop49.cjs'),scenario,str(root)],
                          capture_output=True,text=True,encoding='utf-8',timeout=10)
    assert result.returncode==0,result.stdout+result.stderr
    assert f'PASS {scenario}' in result.stdout
