"""Observed control exceptions keep identity across a later exit checkpoint."""
import asyncio
import json
import os
from pathlib import Path
import tempfile

import pytest

from agent.provider_runtime import provider_attempt,llm_transport_attempt,checked_llm_call,checked_async_llm_call
from agent.run_context import RunContext,activate_run,current_run,bind_run_journal,scoped_agent_run
from agent.tool_runtime import RunBudget,RuntimeLimit,BoundedToolRuntime
from agent.trace import JobCancelled
from agent.commands import CommandLedger,CommandConflict,idempotent_agent_command
from agent.routing.demand import DialogueStateStore


@pytest.fixture(autouse=True)
def source_scope():
    import agent.provider_runtime,agent.tool_runtime
    expected=Path(os.environ['LOOP48_EXPECTED_ROOT'])
    assert Path(agent.provider_runtime.__file__).resolve()==expected/'src/agent/provider_runtime.py'
    assert Path(agent.tool_runtime.__file__).resolve()==expected/'src/agent/tool_runtime.py'


def error_for(kind):
    return {'native':asyncio.CancelledError,'existing':JobCancelled,'keyboard':KeyboardInterrupt,
            'system':SystemExit,'ordinary':ValueError,'fake_name':type('CancelledError',(Exception,),{})}[kind]('synthetic-private-control')


def trigger_stop(context,clock,stop):
    if stop=='event':context.cancel_event.set()
    elif stop=='deadline':clock[0]=2.0
    elif stop!='none':raise ValueError('invalid test stop')


def invoke(boundary,context,clock,stop,error):
    def trigger():trigger_stop(context,clock,stop)
    def result():
        if error is not None:raise error
        return 'synthetic-late-result'
    def operation():trigger();return result()
    if boundary in ('http','llm_transport'):
        with (provider_attempt if boundary=='http' else llm_transport_attempt)(1):return operation()
    if boundary=='sync':return checked_llm_call(operation)()
    if boundary=='async':
        @checked_async_llm_call
        async def wrapped():return operation()
        return asyncio.run(wrapped())
    if boundary=='tool':
        pool=BoundedToolRuntime(max_workers=1);submit=pool._pool.submit
        def observed_submit(*args,**kwargs):
            future=submit(*args,**kwargs);native_result=future.result
            def observed_result(*a,**kw):
                try:value=native_result(*a,**kw)
                except BaseException:
                    # Stop is introduced only after an actual worker outcome was
                    # observed, not on an unfinished polling timeout.
                    if future.done():trigger()
                    raise
                else:trigger();return value
            future.result=observed_result
            return future
        pool._pool.submit=observed_submit
        try:return pool.execute(result,1)
        finally:
            pool.shutdown(wait=True)
            assert context.budget.summary()['tool_in_flight']==0
    raise ValueError('invalid test boundary')


def test_native_cancel_observed_by_provider_boundary_is_not_replaced_by_event():
    context=RunContext('synthetic-a');original=asyncio.CancelledError('synthetic-private-native')
    with pytest.raises(asyncio.CancelledError) as caught,activate_run(context):
        with provider_attempt(1):
            context.cancel_event.set();raise original
    assert caught.value is original and context.status=='cancelled'


def test_sync_exit_deadline_does_not_replace_observed_keyboard_interrupt():
    clock=[0.0];context=RunContext('synthetic-a',budget=RunBudget(timeout_seconds=1,clock=lambda:clock[0]))
    original=KeyboardInterrupt('synthetic-private-control')
    @checked_llm_call
    def operation():clock[0]=2.0;raise original
    with pytest.raises(KeyboardInterrupt) as caught,activate_run(context):operation()
    assert caught.value is original and context.status=='failed'


@pytest.mark.parametrize('boundary',['http','llm_transport','sync','async','tool'])
@pytest.mark.parametrize('kind',['native','existing','keyboard','system'])
@pytest.mark.parametrize('stop',['event','deadline'])
def test_observed_control_identity_is_preserved_at_each_exit(boundary,kind,stop):
    clock=[0.0];context=RunContext('synthetic-a',budget=RunBudget(timeout_seconds=1,clock=lambda:clock[0]))
    original=error_for(kind)
    with pytest.raises(type(original)) as caught,activate_run(context):invoke(boundary,context,clock,stop,original)
    assert caught.value is original
    assert context.status==('cancelled' if kind in ('native','existing') else 'failed')
    assert context.budget.model_calls==context.budget.tool_calls==0


@pytest.mark.parametrize('boundary',['http','llm_transport','sync','async','tool'])
@pytest.mark.parametrize('kind',['value','ordinary','fake_name'])
@pytest.mark.parametrize('stop',['event','deadline'])
def test_late_success_and_noncontrol_errors_still_observe_original_stop_gate(boundary,kind,stop):
    clock=[0.0];context=RunContext('synthetic-a',budget=RunBudget(timeout_seconds=1,clock=lambda:clock[0]))
    error=None if kind=='value' else error_for(kind)
    with pytest.raises(JobCancelled if stop=='event' else RuntimeLimit) as caught,activate_run(context):
        invoke(boundary,context,clock,stop,error)
    assert caught.value is not error and context.status==('cancelled' if stop=='event' else 'failed')
    if stop=='deadline':assert caught.value.code=='RUN_DEADLINE'


@pytest.mark.parametrize('kind',['native','existing','keyboard','system'])
@pytest.mark.parametrize('boundary',['http','sync','tool'])
@pytest.mark.parametrize('stop',['event','deadline'])
def test_real_command_and_journal_receive_original_exception_without_replay(kind,boundary,stop,tmp_path,monkeypatch):
    import agent.run_context as module
    monkeypatch.setattr(tempfile,'tempdir',str(tmp_path));clock=[0.0];contexts=[];entered=[]
    original=error_for(kind)
    def create(*args,**kwargs):
        context=RunContext(*args,**kwargs,budget=RunBudget(timeout_seconds=1,clock=lambda:clock[0]))
        contexts.append(context);return context
    monkeypatch.setattr(module,'RunContext',create)
    class Agent:
        _dialogue_store=DialogueStateStore(tmp_path/'state.db')
        @idempotent_agent_command
        @scoped_agent_run
        def turn(self,user_id,message,conversation_id=None,command_id=None):
            entered.append(1);bind_run_journal(self._dialogue_store)
            return invoke(boundary,current_run(),clock,stop,original)
    agent=Agent()
    with pytest.raises(type(original)) as caught:agent.turn('synthetic-a','synthetic',conversation_id='chat-a',command_id='a'*32)
    assert caught.value is original
    expected='cancelled' if kind in ('native','existing') else 'failed'
    row=CommandLedger(agent._dialogue_store).get('synthetic-a','a'*32)
    saved=contexts[0].journal.get('synthetic-a','chat-a',contexts[0].run_id)
    assert row['status']==saved['status']==contexts[0].status==expected
    assert 'synthetic-private-control' not in json.dumps([row,saved])
    with pytest.raises(CommandConflict):agent.turn('synthetic-a','synthetic',conversation_id='chat-a',command_id='a'*32)
    assert entered==[1]


def test_actual_async_task_cancel_retains_original_through_transport_and_decorator():
    context=RunContext('synthetic-a');seen=[]
    @checked_async_llm_call
    async def operation():
        with llm_transport_attempt(1):
            asyncio.current_task().cancel('synthetic-private-native')
            try:await asyncio.sleep(0)
            except asyncio.CancelledError as error:
                seen.append(error);context.cancel_event.set();raise
    with pytest.raises(asyncio.CancelledError) as caught,activate_run(context):asyncio.run(operation())
    assert caught.value is seen[0] and context.status=='cancelled'
