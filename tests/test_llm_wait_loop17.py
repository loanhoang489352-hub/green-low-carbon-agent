"""Bound sync native waits with synthetic I/O; every blocker is released."""
import time
from threading import Event, Timer

import pytest

import llm.client as module
from agent.run_context import RunContext, activate_run, current_run
from agent.tool_runtime import RunBudget, RuntimeLimit
from agent.trace import JobCancelled
from tests.test_llm_transport_loop15 import isolated_io, sdk_client, response
from tests.test_llm_transport_loop15 import SDK, baidu_client
from tests.test_agent_stage_tasks_loop11 import runtime
from tests.test_state_versioning_loop4 import conflict_transport
from types import SimpleNamespace


@pytest.fixture(autouse=True)
def owned_pool(monkeypatch):
    import agent.llm_wait as wait
    pool=wait.BoundedLLMRuntime(max_workers=1)
    monkeypatch.setattr(wait,'_runtime',pool)
    yield pool
    pool.shutdown(wait=True)


def drained(budget):
    deadline=time.monotonic()+2
    while budget.summary()['llm_in_flight'] and time.monotonic()<deadline:Event().wait(.005)
    assert budget.summary()['llm_in_flight']==0


@pytest.mark.parametrize('cls',SDK)
def test_sdk_ignoring_native_timeout_does_not_hold_the_caller(cls):
    released=Event();started=Event();calls=[]
    def create(**kw):
        calls.append(kw);started.set();released.wait(8);return response('late answer')
    timer=Timer(5,released.set);timer.start()
    context=RunContext('synthetic-a',budget=RunBudget(timeout_seconds=10))
    begin=time.monotonic()
    try:
        with pytest.raises(RuntimeLimit) as error,activate_run(context):
            sdk_client(cls,create).chat([{'role':'user','content':'synthetic task'}],timeout=1,max_retries=0)
        assert error.value.code=='LLM_WAIT_TIMEOUT' and error.value.may_still_run
        assert time.monotonic()-begin<4 and started.is_set() and len(calls)==1
    finally:
        released.set();timer.cancel();timer.join()


def test_sync_native_operation_has_separate_in_flight_observation():
    seen=[];context=RunContext('synthetic-a')
    def create(**kw):seen.append(current_run().budget.summary().get('llm_in_flight'));return response()
    with activate_run(context):sdk_client(module.DeepSeekClient,create).chat([])
    assert seen==[1] and context.budget.summary()['llm_in_flight']==0


def test_cancel_stops_waiting_before_blocked_sdk_finishes():
    released=Event();event=Event();started=Event()
    def create(**kw):started.set();released.wait(2);return response('late answer')
    cancel=Timer(.03,event.set);finish=Timer(.3,released.set)
    cancel.start();finish.start();context=RunContext('synthetic-a',cancel_event=event)
    begin=time.monotonic()
    try:
        with pytest.raises(JobCancelled),activate_run(context):sdk_client(module.DeepSeekClient,create).chat([])
        assert time.monotonic()-begin<.2 and started.is_set()
    finally:
        released.set();cancel.cancel();finish.cancel();cancel.join();finish.join()


@pytest.mark.parametrize('stop',['deadline','cancel'])
def test_parent_stop_keeps_reason_and_journal_in_flight_snapshot(tmp_path,stop):
    import json
    from agent.run_context import bind_run_journal
    from agent.run_journal import RunJournal
    from agent.routing.demand import DialogueStateStore
    released=Event();event=Event();started=Event();completed=Event()
    clock=[0.0];timers=[];began=[]
    context=RunContext('synthetic-a','chat',cancel_event=event,
        budget=RunBudget(timeout_seconds=.5,clock=lambda:clock[0]))
    store=DialogueStateStore(tmp_path/'state.db')
    def create(**kw):
        started.set();began.append(time.monotonic())
        timer=Timer(.025,event.set if stop=='cancel' else lambda:clock.__setitem__(0,1.0))
        timers.append(timer);timer.start()
        released.wait(2);completed.set();return response('private late output')
    try:
        expected=RuntimeLimit if stop=='deadline' else JobCancelled
        with pytest.raises(expected),activate_run(context):
            bind_run_journal(store);sdk_client(module.DeepSeekClient,create).chat([],timeout=30)
        assert started.is_set() and time.monotonic()-began[0]<.5 and not completed.is_set()
        record=RunJournal(store).get('synthetic-a','chat',context.run_id)
        assert record['status']==('failed' if stop=='deadline' else 'cancelled')
        assert record['budget']['llm_in_flight']==1
        assert record['budget']['llm_wait_scope']=='bound_sync_client_operations'
        assert record['error_code']==('RUN_DEADLINE' if stop=='deadline' else 'CANCELLED')
        assert 'private' not in json.dumps(record)
    finally:
        released.set()
        for timer in timers:timer.cancel();timer.join()
    drained(context.budget)
    assert RunJournal(store).get('synthetic-a','chat',context.run_id)==record


def test_capacity_is_retained_until_worker_finishes_then_recovers():
    import agent.llm_wait as wait
    released=Event();calls=[];first=RunContext('synthetic-a')
    def create(**kw):calls.append(1);released.wait(2);return response()
    try:
        with pytest.raises(RuntimeLimit),activate_run(first):sdk_client(module.DeepSeekClient,create).chat([],timeout=.03)
        assert first.budget.summary()['llm_in_flight']==1
        second=RunContext('synthetic-b')
        with pytest.raises(RuntimeLimit) as error,activate_run(second):sdk_client(module.DeepSeekClient,create).chat([])
        assert error.value.code=='LLM_CAPACITY' and not error.value.may_still_run
        assert len(calls)==1 and second.budget.llm_transport_attempts==0
    finally:released.set()
    drained(first.budget)
    third=RunContext('synthetic-c')
    with activate_run(third):assert sdk_client(module.DeepSeekClient,lambda **kw:response()).chat([]).content
    with pytest.raises(RuntimeLimit) as error:first.budget.check_time()
    assert error.value.code=='LLM_WAIT_TIMEOUT' and not error.value.may_still_run


def test_native_timeout_error_still_uses_existing_retry_policy(monkeypatch):
    calls=[];context=RunContext('synthetic-a')
    monkeypatch.setattr(module,'provider_pause',lambda *a,**kw:None)
    def create(**kw):
        calls.append(kw)
        if len(calls)==1:raise TimeoutError('controlled native timeout')
        return response()
    with activate_run(context):result=sdk_client(module.DeepSeekClient,create).chat([],max_retries=1,temperature=.4,max_tokens=33)
    assert result.content=='synthetic answer' and len(calls)==context.budget.llm_transport_attempts==2
    assert all(c['temperature']==.4 and c['max_tokens']==33 for c in calls)
    assert context.budget.model_calls==1 and context.budget.summary()['llm_in_flight']==0


def test_worker_keeps_run_identity_but_has_no_business_commit_role():
    from threading import current_thread
    seen=[];context=RunContext('synthetic-a','chat')
    def create(**kw):seen.append((current_run(),current_thread().name));return response()
    with activate_run(context):sdk_client(module.DeepSeekClient,create).chat([])
    assert seen[0][0] is context and seen[0][1].startswith('agent-llm')


@pytest.mark.parametrize('operation',['inference','oauth'])
def test_baidu_blocked_transport_returns_without_late_token_commit(monkeypatch,operation):
    import requests
    released=Event();calls=[];client=baidu_client()
    def call(*a,**kw):
        calls.append(kw);released.wait(2)
        return SimpleNamespace(ok=True,status_code=200,json=lambda:{'access_token':'late-token','result':'late answer'})
    monkeypatch.setattr(requests,'get',call);monkeypatch.setattr(requests,'post',call)
    monkeypatch.setenv('LLM_TIMEOUT_SECONDS','.03');context=RunContext('synthetic-a')
    before=client._access_token
    try:
        with pytest.raises(RuntimeLimit) as error,activate_run(context):
            client._init_client() if operation=='oauth' else client.chat([],timeout=.03)
        assert error.value.code=='LLM_WAIT_TIMEOUT' and error.value.may_still_run
        assert len(calls)==1 and client._access_token==before
    finally:released.set()
    drained(context.budget);assert client._access_token==before
    assert context.budget.model_calls==int(operation=='inference')


def test_without_bound_run_keeps_native_timeout_behavior():
    from threading import current_thread
    seen=[];caller=current_thread().name
    def create(**kw):seen.append((kw,current_thread().name));return response()
    assert sdk_client(module.DeepSeekClient,create).chat([],timeout=7).content
    assert seen[0][0]['timeout']==7 and seen[0][1]==caller


@pytest.mark.parametrize('value',[0,2,True,-1,'private'])
def test_journal_in_flight_is_strict_nonnegative_observation(value):
    import json
    from agent.run_journal import _budget
    stored=json.loads(_budget({'llm_in_flight':value,'llm_wait_scope':'bound_sync_client_operations'}))
    valid=type(value) is int and value>=0
    assert ('llm_in_flight' in stored)==valid and ('llm_wait_scope' in stored)==valid
    assert 'private' not in json.dumps(stored)


@pytest.mark.parametrize('code',['LLM_WAIT_TIMEOUT','LLM_CAPACITY','RUN_DEADLINE','unknown'])
def test_public_projection_never_echoes_exception_text(code):
    from agent.llm_wait import public_wait_error
    public=public_wait_error(RuntimeLimit(code,'private provider URL/key/prompt',may_still_run=True))
    if code in ('LLM_WAIT_TIMEOUT','LLM_CAPACITY'):
        assert public['code']==code and public['may_still_run'] is True and 'private' not in str(public)
    else:assert public is None


@pytest.mark.parametrize('code',['LLM_WAIT_TIMEOUT','LLM_CAPACITY'])
@pytest.mark.parametrize('mode',['json','trace','legacy'])
def test_http_transports_show_fixed_wait_error_and_no_done(conflict_transport,monkeypatch,code,mode):
    import sys,json
    from server.errors import APIError
    from agent.llm_wait import public_wait_error
    registry,handler=conflict_transport
    executed=[]
    def fail(*a,**kw):
        executed.append(1)
        raise RuntimeLimit(code,'private payload',may_still_run=True)
    handler.agent.chat_enhanced=fail
    if mode=='legacy':
        from llm.client import _current_user_ctx
        from server.chat_jobs import get_chat_job_store
        headers=[]
        handler.send_response=lambda *a:headers.append(('status',a))
        handler.send_header=lambda *a:headers.append(('header',a))
        handler.end_headers=lambda:headers.append(('end',))
        monkeypatch.setitem(sys.modules,'src.main',SimpleNamespace(get_agent=lambda:pytest.fail('legacy agent resolved')))
        with pytest.raises(APIError) as error:
            registry.find('POST','/api/chat/stream').handler(handler,{'message':'合成任务'})
        payload=error.value.to_dict()
        assert error.value.status==503 and payload['error']['reason_code']=='EXECUTION_PROTOCOL_NOT_READY'
        assert 'private' not in json.dumps(payload) and not executed
        assert headers==[] and handler.wfile.getvalue()==b'' and _current_user_ctx.get() is None
        with get_chat_job_store().inline_turn('synthetic-a'):pass
        return
    if mode=='json':
        with pytest.raises(APIError) as error:
            registry.find('POST','/api/chat/enhanced').handler(handler,{'message':'合成任务'})
        payload=error.value.to_dict()
        assert error.value.status==503 and payload['error']['reason_code']==code
        assert payload['error']['may_still_run'] is True and 'private' not in json.dumps(payload)
    else:
        path='/api/chat/stream-trace' if mode=='trace' else '/api/chat/stream'
        registry.find('POST',path).handler(handler,{'message':'合成任务'})
        text=handler.wfile.getvalue().decode('utf-8')
        assert 'event: error' in text and 'event: done' not in text and 'private' not in text
        assert code in text and '"may_still_run": true' in text


@pytest.mark.parametrize('code',['LLM_WAIT_TIMEOUT','LLM_CAPACITY'])
def test_jobs_show_wait_error_and_503_audit(code):
    from server.chat_jobs import ChatJobStore
    from agent.llm_wait import public_wait_error
    store=ChatJobStore(max_running=1);audits=[]
    def fail(*a):raise RuntimeLimit(code,'private provider output',may_still_run=True)
    try:
        key=store.start('synthetic-a',fail,audit=lambda *a:audits.append(a))
        deadline=time.monotonic()+2
        while time.monotonic()<deadline:
            item=store.poll('synthetic-a',key)
            if item['status']!='running' and audits:break
            Event().wait(.005)
        assert item['status']=='failed' and item['result'] is None
        assert item['error']==public_wait_error(RuntimeLimit(code,'ignored',may_still_run=True))
        assert 503 in audits[0] and 'private' not in str(item)
    finally:store.shutdown(wait=True)


def test_actual_enhanced_timeout_has_no_late_turn_or_command_reexecution(runtime,monkeypatch):
    # Exercise the generation boundary instead of stopping at automatic intake.
    monkeypatch.setenv('TRAVEL_INTAKE_AUTO', 'false')
    from agent.run_journal import RunJournal
    from agent.commands import CommandConflict
    released=Event();seen=[];calls=[];monkeypatch.setenv('LLM_TIMEOUT_SECONDS','1')
    def create(**kw):
        calls.append(1);seen.append(current_run());released.wait(10)
        return response('private late model output')
    monkeypatch.setattr(runtime.agent.response_generator,'_get_llm_client',lambda:sdk_client(module.DeepSeekClient,create))
    try:
        with pytest.raises(RuntimeLimit) as error:
            runtime.agent.chat_enhanced('synthetic-a','杭州一日游',start_new=True,command_id='e'*32)
        assert error.value.code=='LLM_WAIT_TIMEOUT' and len(calls)==1 and not runtime.provider.requests
        context=seen[0];journal=RunJournal(runtime.agent._dialogue_store)
        record=journal.get('synthetic-a',context.conversation_id,context.run_id)
        assert record['status']=='failed' and record['error_code']=='LLM_WAIT_TIMEOUT'
        assert record['budget']['llm_in_flight']==1
        with pytest.raises(CommandConflict):
            runtime.agent.chat_enhanced('synthetic-a','杭州一日游',start_new=True,command_id='e'*32)
        assert len(calls)==1 and not runtime.agent.short_term_memory.get_conversation_history(context.conversation_id)
    finally:released.set()
    drained(context.budget)
    assert journal.get('synthetic-a',context.conversation_id,context.run_id)==record
    assert not runtime.agent.short_term_memory.get_conversation_history(context.conversation_id)
