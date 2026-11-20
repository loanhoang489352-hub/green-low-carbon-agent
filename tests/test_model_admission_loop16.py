"""Logical admissions are distinct from native retry attempts and route aliases."""
import asyncio
from contextvars import copy_context
from types import SimpleNamespace

import pytest

import llm.client as module
from agent.run_context import RunContext, activate_run, RunScopeError
from agent.tool_runtime import RunBudget, RuntimeLimit
from agent.routing.state_version import StateConflict
from tests.test_llm_transport_loop15 import isolated_io, sdk_client, response, baidu_client, Chunks, MESSAGES, SDK
from tests.test_agent_stage_tasks_loop11 import runtime
from agent.model_admission import reserve_model_call
from agent.tool_runtime import BudgetedLLM
from agent.trace import JobCancelled

SCOPE = 'domain_reservations_and_configured_native_entries'


@pytest.mark.parametrize('cls',SDK)
def test_direct_sdk_cannot_bypass_parent_zero_model_quota(cls):
    calls=[];client=sdk_client(cls,lambda **kw:(calls.append(kw) or response()))
    context=RunContext('synthetic-a',budget=RunBudget(max_model_calls=0))
    with pytest.raises(RuntimeLimit) as error,activate_run(context):
        client.chat(MESSAGES);pytest.fail('native model bypassed quota')
    assert error.value.code=='MODEL_CALL_BUDGET' and not calls
    assert context.budget.model_calls==context.budget.llm_transport_attempts==0


def test_baidu_cannot_bypass_parent_zero_model_quota(monkeypatch):
    import requests
    calls=[];monkeypatch.setattr(requests,'post',lambda *a,**kw:(calls.append(kw) or SimpleNamespace(ok=True,json=lambda:{'result':'answer'})))
    context=RunContext('synthetic-a',budget=RunBudget(max_model_calls=0))
    with pytest.raises(RuntimeLimit),activate_run(context):
        baidu_client().chat(MESSAGES);pytest.fail('Baidu bypassed quota')
    assert not calls


def test_async_cannot_bypass_parent_zero_model_quota(monkeypatch):
    import httpx
    calls=[];context=RunContext('synthetic-a',budget=RunBudget(max_model_calls=0))
    class Client:
        def __init__(self,**kwargs):calls.append(kwargs)
        async def __aenter__(self):return self
        async def __aexit__(self,*args):pass
        async def post(self,*a,**kw):return SimpleNamespace(raise_for_status=lambda:None,json=lambda:{'choices':[{'message':{'content':'answer'}}]})
    monkeypatch.setattr(httpx,'AsyncClient',Client)
    async def run():
        with pytest.raises(RuntimeLimit),activate_run(context):
            await sdk_client(module.OpenAIClient,lambda **kw:None).achat(MESSAGES)
            pytest.fail('async bypassed quota')
    asyncio.run(run());assert not calls


def test_stream_cannot_bypass_parent_zero_model_quota():
    calls=[];stream=Chunks(['answer']);context=RunContext('synthetic-a',budget=RunBudget(max_model_calls=0))
    client=sdk_client(module.DeepSeekClient,lambda **kw:(calls.append(kw) or stream))
    with pytest.raises(RuntimeLimit),activate_run(context):
        list(client.chat_stream(MESSAGES));pytest.fail('stream bypassed quota')
    assert not calls and stream.next_calls==0


@pytest.mark.parametrize('status',['done','partial','failed','conflicted'])
def test_copied_completed_run_cannot_start_new_client_call(status):
    context=RunContext('synthetic-a');copied=None
    try:
        with activate_run(context):
            copied=copy_context()
            if status=='partial':context.completion_status='partial'
            elif status=='failed':raise ValueError('controlled failure')
            elif status=='conflicted':raise StateConflict()
    except (ValueError,StateConflict):pass
    assert context.status==status
    calls=[];client=sdk_client(module.DeepSeekClient,lambda **kw:(calls.append(kw) or response()))
    with pytest.raises(RunScopeError):copied.run(client.chat,MESSAGES)
    assert not calls and context.status==status


@pytest.mark.parametrize('cls',SDK)
def test_domain_reservation_and_native_retries_share_one_admission(cls):
    calls=[];context=RunContext('synthetic-a',budget=RunBudget(max_model_calls=1))
    def create(**kw):
        calls.append(kw)
        if len(calls)==1:raise TimeoutError('controlled retry')
        return response()
    with activate_run(context),reserve_model_call():
        assert sdk_client(cls,create).chat(MESSAGES,max_retries=1).content=='synthetic answer'
    assert len(calls)==context.budget.llm_transport_attempts==2
    assert context.budget.model_calls==1


@pytest.mark.parametrize('bound',[False,True])
@pytest.mark.parametrize('native',[False,True])
def test_budgeted_proxy_keeps_single_admission_with_or_without_parent(bound,native):
    from contextlib import nullcontext
    budget=RunBudget(max_model_calls=1);calls=[]
    create=lambda **kw:(calls.append(1) or response())
    client=sdk_client(module.DeepSeekClient,create) if native else SimpleNamespace(
        chat=lambda *a,**kw:(calls.append(1) or SimpleNamespace(content='synthetic answer')))
    context=RunContext('synthetic-a',budget=budget)
    proxy=BudgetedLLM(client,budget)
    with activate_run(context) if bound else nullcontext():
        assert proxy.chat(MESSAGES).content=='synthetic answer'
    assert calls==[1] and budget.model_calls==1


def test_second_native_request_inside_reservation_is_not_free():
    context=RunContext('synthetic-a',budget=RunBudget(max_model_calls=2));calls=[]
    client=sdk_client(module.DeepSeekClient,lambda **kw:(calls.append(kw) or response()))
    with pytest.raises(RuntimeLimit) as error,activate_run(context),reserve_model_call():
        client.chat(MESSAGES);client.chat(MESSAGES);client.chat(MESSAGES)
    assert error.value.code=='MODEL_CALL_BUDGET'
    assert len(calls)==context.budget.model_calls==context.budget.llm_transport_attempts==2


@pytest.mark.parametrize('consume',[False,True])
def test_copied_expired_reservation_cannot_supply_a_free_call(consume):
    context=RunContext('synthetic-a',budget=RunBudget(max_model_calls=2));calls=[]
    client=sdk_client(module.DeepSeekClient,lambda **kw:(calls.append(1) or response()))
    with activate_run(context):
        with reserve_model_call():
            copied=copy_context()
            if consume:client.chat(MESSAGES)
        copied.run(client.chat,MESSAGES)
    assert context.budget.model_calls==2 and len(calls)==1+consume


@pytest.mark.parametrize('failure',[ValueError,asyncio.CancelledError])
def test_exception_invalidates_reservation_without_refund_or_new_run_leak(failure):
    first=RunContext('synthetic-a');calls=[]
    client=sdk_client(module.DeepSeekClient,lambda **kw:(calls.append(1) or response()))
    with activate_run(first):
        try:
            with reserve_model_call():
                copied=copy_context();raise failure()
        except failure:pass
        copied.run(client.chat,MESSAGES)
    second=RunContext('synthetic-a')
    with activate_run(second):client.chat(MESSAGES)
    assert first.budget.model_calls==2 and second.budget.model_calls==1 and len(calls)==2


def test_parent_budget_cannot_be_replaced_by_proxy_budget():
    parent=RunContext('synthetic-a',budget=RunBudget(max_model_calls=0));child=RunBudget();calls=[]
    proxy=BudgetedLLM(sdk_client(module.DeepSeekClient,lambda **kw:(calls.append(1) or response())),child)
    with pytest.raises(RunScopeError),activate_run(parent):proxy.chat(MESSAGES)
    assert not calls and parent.budget.model_calls==child.model_calls==0


def test_independent_reservation_cannot_cross_into_another_run():
    outside=RunBudget();inside=RunContext('synthetic-a');calls=[]
    client=sdk_client(module.DeepSeekClient,lambda **kw:(calls.append(1) or response()))
    with reserve_model_call(outside):
        with pytest.raises(RunScopeError),activate_run(inside):client.chat(MESSAGES)
    assert not calls and outside.model_calls==1 and inside.budget.model_calls==0


@pytest.mark.parametrize('quota',[1,2])
def test_async_children_share_reservation_at_most_once(monkeypatch,quota):
    import httpx
    calls=[];signals={};context=RunContext('synthetic-a',budget=RunBudget(max_model_calls=quota))
    class Client:
        def __init__(self,**kwargs):calls.append(kwargs)
        async def __aenter__(self):return self
        async def __aexit__(self,*a):pass
        async def post(self,*a,**kw):
            signals['started'].set()
            await signals['release'].wait()
            return SimpleNamespace(raise_for_status=lambda:None,json=lambda:{'choices':[{'message':{'content':'answer'}}]})
    monkeypatch.setattr(httpx,'AsyncClient',Client)
    async def run():
        signals.update(started=asyncio.Event(),release=asyncio.Event())
        client=sdk_client(module.OpenAIClient,lambda **kw:None)
        async def children():
            first=asyncio.create_task(client.achat(MESSAGES))
            await signals['started'].wait()
            second=asyncio.create_task(client.achat(MESSAGES))
            await asyncio.sleep(0)
            signals['release'].set()
            return await asyncio.gather(first,second,return_exceptions=True)
        if quota==1:
            with pytest.raises(RuntimeLimit),activate_run(context),reserve_model_call():
                results=await children()
                assert all(isinstance(item,RuntimeLimit) for item in results)
        else:
            with activate_run(context),reserve_model_call():
                results=await children()
                assert all(item.content=='answer' for item in results)
    asyncio.run(run())
    assert len(calls)==context.budget.model_calls==quota


def test_parallel_threads_consume_one_reservation_only():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    barrier=Barrier(2);context=RunContext('synthetic-a',budget=RunBudget(max_model_calls=2));calls=[]
    client=sdk_client(module.DeepSeekClient,lambda **kw:(calls.append(1) or response()))
    def invoke():barrier.wait(timeout=5);return client.chat(MESSAGES)
    with activate_run(context),reserve_model_call(),ThreadPoolExecutor(max_workers=2) as pool:
        futures=[pool.submit(copy_context().run,invoke) for _ in range(2)]
        assert all(f.result(timeout=10).content=='synthetic answer' for f in futures)
    assert len(calls)==context.budget.model_calls==2


@pytest.mark.parametrize('quota',[1,2])
def test_empty_stream_fallback_is_a_second_logical_request(quota):
    calls=[];empty=Chunks([]);context=RunContext('synthetic-a',budget=RunBudget(max_model_calls=quota))
    def create(**kw):calls.append(kw);return empty if kw.get('stream') else response()
    client=sdk_client(module.DeepSeekClient,create)
    if quota==1:
        with pytest.raises(RuntimeLimit),activate_run(context),reserve_model_call():list(client.chat_stream(MESSAGES))
    else:
        with activate_run(context),reserve_model_call():assert list(client.chat_stream(MESSAGES))==['synthetic answer']
    assert len(calls)==context.budget.model_calls==quota and empty.closed==1


def test_stream_chunks_and_creation_retry_are_one_request():
    calls=[];stream=Chunks(['a','b','c']);context=RunContext('synthetic-a',budget=RunBudget(max_model_calls=1))
    def create(**kw):
        calls.append(kw)
        if len(calls)==1:raise TimeoutError('controlled stream retry')
        return stream
    with activate_run(context),reserve_model_call():
        assert list(sdk_client(module.DeepSeekClient,create).chat_stream(MESSAGES,max_retries=1))==['a','b','c']
    assert context.budget.model_calls==1 and len(calls)==context.budget.llm_transport_attempts==2
    assert stream.closed==1


def test_router_and_wrapper_are_aliases_not_additional_model_calls():
    calls=[];records=[];router=object.__new__(module.BayesianModelRouter)
    router._clients={'synthetic-model':sdk_client(module.DeepSeekClient,lambda **kw:(calls.append(1) or response()))}
    router.record_result=lambda *a:records.append(a)
    wrapper=object.__new__(module.BayesianLLMClient);wrapper.router=router
    context=RunContext('synthetic-a',budget=RunBudget(max_model_calls=1))
    with activate_run(context),reserve_model_call():
        assert wrapper.chat(MESSAGES,force_model='synthetic-model').content=='synthetic answer'
    assert calls==[1] and len(records)==1 and context.budget.model_calls==1


@pytest.mark.parametrize('reserved',[False,True])
def test_mock_keeps_explicit_domain_admission_but_no_native_inference(reserved):
    from contextlib import nullcontext
    context=RunContext('synthetic-a',budget=RunBudget(max_model_calls=int(reserved)))
    with activate_run(context),reserve_model_call() if reserved else nullcontext():
        assert module.MockLLMClient().chat(MESSAGES).content
    assert context.budget.model_calls==int(reserved) and context.budget.llm_transport_attempts==0


@pytest.mark.parametrize('value',[{}, {'model_calls':1}, {'model_calls':True,'model_call_scope':SCOPE},
    {'model_calls':2,'model_call_scope':'untrusted'}, {'model_calls':0,'model_call_scope':SCOPE},
    {'model_calls':3,'model_call_scope':SCOPE}])
def test_journal_preserves_scope_only_with_valid_count_and_known_scope(value):
    import json
    from agent.run_journal import _budget
    stored=json.loads(_budget(value))
    valid=type(value.get('model_calls')) is int and value.get('model_call_scope')==SCOPE
    assert ('model_call_scope' in stored)==valid
    if valid:assert stored['model_call_scope']==SCOPE
    if value=={'model_calls':1}:assert stored=={'model_calls':1,'deadline_mode':'cooperative'}


@pytest.mark.parametrize('operation',['tool','model','state'])
def test_terminal_run_copy_cannot_start_tool_or_commit_state(tmp_path,operation):
    from agent.run_context import admit_tool,admit_model
    from agent.routing.demand import DialogueStateStore
    store=DialogueStateStore(tmp_path/'state.db');context=RunContext('synthetic-a','chat')
    with activate_run(context):copied=copy_context()
    calls=[]
    def invoke():
        if operation=='state':store.save('synthetic-a','chat',{'new':'forbidden'})
        else:
            (admit_tool if operation=='tool' else admit_model)();calls.append(operation)
    with pytest.raises(RunScopeError):copied.run(invoke)
    assert not calls and context.status=='done'
    assert context.budget.model_calls==context.budget.tool_calls==0 and not store.path.exists()


def test_baidu_domain_reservation_is_not_counted_twice(monkeypatch):
    import requests
    calls=[];context=RunContext('synthetic-a',budget=RunBudget(max_model_calls=1))
    monkeypatch.setattr(requests,'post',lambda *a,**kw:(calls.append(kw) or SimpleNamespace(
        ok=True,status_code=200,json=lambda:{'result':'answer'})))
    with activate_run(context),reserve_model_call():assert baidu_client().chat(MESSAGES).content=='answer'
    assert len(calls)==context.budget.model_calls==context.budget.llm_transport_attempts==1


def test_standalone_admission_import_does_not_initialize_agent(tmp_path):
    import os,subprocess,sys
    from pathlib import Path
    source=Path(__file__).resolve().parents[1]/'src'
    code="import sys; import agent.model_admission; assert 'agent.core' not in sys.modules; assert 'main' not in sys.modules"
    result=subprocess.run([sys.executable,'-c',code],cwd=tmp_path,env=dict(os.environ,PYTHONPATH=str(source)),
        capture_output=True,text=True,timeout=15)
    assert result.returncode==0,result.stderr
    assert not list(tmp_path.iterdir())


def test_actual_energy_native_admission_is_once_and_replay_has_no_model_effect(runtime,monkeypatch):
    import json
    import llm
    from agent.run_journal import RunJournal
    from tests.test_energy_handler_loop12 import MESSAGE,plan_count,reports
    calls=[];monkeypatch.setenv('ENERGY_LLM_EXPLANATION','true')
    value={'explanation':'优先检查已登记冰箱，保持当前舒适安排。',
        'selected_action_ids':['fridge_temp_setting'],'confidence':.7}
    client=sdk_client(module.DeepSeekClient,lambda **kw:(calls.append(kw) or response(json.dumps(value,ensure_ascii=False))))
    monkeypatch.setattr(llm,'get_llm_client',lambda **kw:client)
    result=runtime.agent.chat_enhanced('synthetic-a',MESSAGE,start_new=True,command_id='d'*32)
    budget=result.personalization_info['run']['budget']
    assert len(calls)==budget['model_calls']==budget['llm_transport_attempts']==1
    assert budget['model_call_scope']==SCOPE and result.personalization_info['run']['status']=='done'
    record=RunJournal(runtime.agent._dialogue_store).get('synthetic-a',result.conversation_id,result.personalization_info['run']['run_id'])
    assert record['budget']['model_call_scope']==SCOPE
    counts=(plan_count(runtime),len(reports(runtime)))
    cached=runtime.agent.chat_enhanced('synthetic-a',MESSAGE,start_new=True,command_id='d'*32)
    assert cached.message==result.message and len(calls)==1
    assert (plan_count(runtime),len(reports(runtime)))==counts
