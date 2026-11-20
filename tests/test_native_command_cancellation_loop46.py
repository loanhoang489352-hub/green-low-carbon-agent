"""Original async cancellation identity and terminal command/Run agreement."""
import asyncio
import tempfile

import pytest

from agent.commands import CommandLedger,idempotent_agent_command
from agent.commands import CommandConflict
from agent.routing.demand import DialogueStateStore
from agent.run_context import scoped_agent_run,bind_run_journal,current_run
from agent.trace import JobCancelled


def test_native_cancellation_has_the_same_command_and_run_status(tmp_path,monkeypatch):
    monkeypatch.setattr(tempfile,'tempdir',str(tmp_path))
    error=asyncio.CancelledError('synthetic-private-cancellation');contexts=[]
    class Agent:
        _dialogue_store=DialogueStateStore(tmp_path/'state.db')
        @idempotent_agent_command
        @scoped_agent_run
        def turn(self,user_id,message,conversation_id=None,cancel_event=None,command_id=None,command_fingerprint=None):
            bind_run_journal(self._dialogue_store);contexts.append(current_run());raise error
    agent=Agent()
    with pytest.raises(asyncio.CancelledError) as raised:
        agent.turn('synthetic-a','synthetic',conversation_id='chat-a',command_id='a'*32)
    assert raised.value is error and contexts[0].status=='cancelled'
    record=CommandLedger(agent._dialogue_store).get('synthetic-a','a'*32)
    assert record['status']=='cancelled' and record['error_code']=='CANCELLED'
    assert contexts[0].journal.get('synthetic-a','chat-a',contexts[0].run_id)['status']=='cancelled'


@pytest.mark.parametrize('kind',['native','existing','ordinary','false_name','keyboard','system'])
def test_command_status_and_no_replay_match_the_actual_exception(kind,tmp_path,monkeypatch):
    monkeypatch.setattr(tempfile,'tempdir',str(tmp_path))
    errors={'native':asyncio.CancelledError('synthetic-private'),'existing':JobCancelled('synthetic-private'),
        'ordinary':ValueError('synthetic-private'),'false_name':type('CancelledError',(Exception,),{})('synthetic-private'),
        'keyboard':KeyboardInterrupt('synthetic-private'),'system':SystemExit('synthetic-private')}
    error=errors[kind];contexts=[];entered=[]
    class Agent:
        _dialogue_store=DialogueStateStore(tmp_path/'state.db')
        @idempotent_agent_command
        @scoped_agent_run
        def turn(self,user_id,message,conversation_id=None,cancel_event=None,command_id=None,command_fingerprint=None):
            entered.append(1);bind_run_journal(self._dialogue_store);contexts.append(current_run());raise error
    agent=Agent()
    with pytest.raises(type(error)) as raised:agent.turn('synthetic-a','synthetic',conversation_id='chat-a',command_id='a'*32)
    assert raised.value is error
    cancelled=kind in ('native','existing');status='cancelled' if cancelled else 'failed'
    row=CommandLedger(agent._dialogue_store).get('synthetic-a','a'*32)
    assert row['status']==contexts[0].status==status and row['error_code']==('CANCELLED' if cancelled else 'ERROR')
    assert contexts[0].journal.get('synthetic-a','chat-a',contexts[0].run_id)['status']==status
    with pytest.raises(CommandConflict):agent.turn('synthetic-a','synthetic',conversation_id='chat-a',command_id='a'*32)
    assert entered==[1]


def test_actual_async_task_cancellation_reaches_command_boundary_unchanged(tmp_path,monkeypatch):
    monkeypatch.setattr(tempfile,'tempdir',str(tmp_path));seen=[];contexts=[]
    class Agent:
        _dialogue_store=DialogueStateStore(tmp_path/'state.db')
        @idempotent_agent_command
        @scoped_agent_run
        def turn(self,user_id,message,conversation_id=None,cancel_event=None,command_id=None,command_fingerprint=None):
            bind_run_journal(self._dialogue_store);contexts.append(current_run())
            async def operation():
                asyncio.current_task().cancel('synthetic-private-native')
                await asyncio.sleep(0)
            try:asyncio.run(operation())
            except asyncio.CancelledError as error:seen.append(error);raise
    agent=Agent()
    with pytest.raises(asyncio.CancelledError) as raised:agent.turn('synthetic-a','synthetic',conversation_id='chat-a',command_id='a'*32)
    assert raised.value is seen[0] and contexts[0].cancel_event.is_set()
    row=CommandLedger(agent._dialogue_store).get('synthetic-a','a'*32)
    assert row['status']=='cancelled' and row['error_code']=='CANCELLED'
