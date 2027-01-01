"""Configured client methods over synthetic SDK/HTTP, with no external network."""
import asyncio
from types import SimpleNamespace
from threading import Event

import pytest

import llm.client as module
from agent.run_context import RunContext, activate_run
from agent.tool_runtime import RunBudget, RuntimeLimit
from agent.trace import JobCancelled
from tests.test_travel_http_budget_loop14 import virtual
from tests.test_agent_stage_tasks_loop11 import runtime

MESSAGES = [{'role':'user','content':'synthetic public task'}]


@pytest.fixture(autouse=True)
def isolated_io(monkeypatch):
    import socket
    monkeypatch.setenv('LLM_MOCK','false')
    monkeypatch.setenv('LLM_MAX_RETRIES','2')
    for key in ('OPENAI_API_KEY','ZHIPU_API_KEY','ALI_API_KEY','BAIDU_API_KEY','BAIDU_SECRET_KEY','MINIMAX_API_KEY','DEEPSEEK_API_KEY'):
        monkeypatch.delenv(key,raising=False)
    connect=socket.socket.connect
    def local_only(sock,address):
        if isinstance(address,tuple) and address[0] in ('127.0.0.1','::1'):
            return connect(sock,address)  # Windows asyncio's internal socketpair.
        pytest.fail('uncontrolled network')
    monkeypatch.setattr(socket.socket,'connect',local_only)
    monkeypatch.setattr(module.time,'sleep',lambda *a:None)


def response(text='synthetic answer'):
    return SimpleNamespace(model='synthetic-model',usage=SimpleNamespace(prompt_tokens=1,completion_tokens=2,total_tokens=3),
        choices=[SimpleNamespace(message=SimpleNamespace(content=text,tool_calls=None),finish_reason='stop')])


def sdk_client(cls, create):
    client=object.__new__(cls)
    module.LLMClient.__init__(client,model='synthetic-model',temperature=.2,max_tokens=64)
    client.api_key='synthetic-key'
    client._client=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    if cls is module.MiniMaxClient:
        client._max_retries=3;client._rate_limit_delay=1
    return client


@pytest.mark.parametrize('stop',['response_cancel','exception_cancel','deadline'])
def test_sync_client_does_not_return_late_or_retry_after_stop(stop):
    event=Event();clock=[0.0];calls=[]
    context=RunContext('synthetic-a',cancel_event=event,budget=RunBudget(timeout_seconds=.5,clock=lambda:clock[0]))
    def create(**kwargs):
        calls.append(kwargs)
        if stop=='deadline':clock[0]=1
        else:event.set()
        if stop=='exception_cancel':raise TimeoutError('controlled timeout')
        return response()
    client=sdk_client(module.DeepSeekClient,create)
    expected=RuntimeLimit if stop=='deadline' else JobCancelled
    with pytest.raises(expected),activate_run(context):
        client.chat(MESSAGES)
        pytest.fail('client delivered a result or fallback after stop')
    assert len(calls)==1


def test_stream_rejects_late_chunk_and_closes_resource():
    event=Event();context=RunContext('synthetic-a',cancel_event=event);parts=[]
    class Stream:
        closed=0;count=0
        def __iter__(self):return self
        def __next__(self):
            self.count+=1
            if self.count>1:raise StopIteration
            event.set()
            return SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content='late chunk'))])
        def close(self):self.closed+=1
    stream=Stream();client=sdk_client(module.DeepSeekClient,lambda **kw:stream)
    with pytest.raises(JobCancelled),activate_run(context):
        for piece in client.chat_stream(MESSAGES):parts.append(piece)
    assert parts==[] and stream.closed==1


@pytest.mark.parametrize('stop',['cancel','deadline'])
def test_async_client_does_not_return_late_success(monkeypatch,stop):
    import httpx
    event=Event();clock=[0.0];context=RunContext('synthetic-a',cancel_event=event,
        budget=RunBudget(timeout_seconds=.5,clock=lambda:clock[0]));calls=[]
    class Client:
        def __init__(self,**kwargs):calls.append(kwargs)
        async def __aenter__(self):return self
        async def __aexit__(self,*args):return None
        async def post(self,*args,**kwargs):
            if stop=='cancel':event.set()
            else:clock[0]=1
            return SimpleNamespace(raise_for_status=lambda:None,json=lambda:{'choices':[{'message':{'content':'late answer'}}]})
    monkeypatch.setattr(httpx,'AsyncClient',Client)
    client=sdk_client(module.OpenAIClient,lambda **kw:None)
    async def run():
        expected=JobCancelled if stop=='cancel' else RuntimeLimit
        with pytest.raises(expected),activate_run(context):
            await client.achat(MESSAGES)
            pytest.fail('async client delivered a late answer')
    asyncio.run(run())
    assert len(calls)==1


def test_mock_cannot_hide_stopped_run():
    event=Event();context=RunContext('synthetic-a',cancel_event=event)
    with pytest.raises(JobCancelled),activate_run(context):
        event.set();module.MockLLMClient().chat(MESSAGES)
        pytest.fail('mock returned an answer after cancellation')


SDK = [module.OpenAIClient,module.ZhipuClient,module.AliClient,module.DeepSeekClient,module.MiniMaxClient]


@pytest.mark.parametrize('cls',SDK)
def test_each_sdk_retry_keeps_parameters_and_uses_remaining_timeout(monkeypatch,cls):
    context,clock,event=virtual(4);calls=[]
    monkeypatch.setattr('agent.llm_wait.time',SimpleNamespace(monotonic=lambda:clock[0]))
    def create(**kwargs):
        calls.append(dict(kwargs))
        if len(calls)==1:
            clock[0]+=1;raise TimeoutError('controlled retry')
        return response()
    client=sdk_client(cls,create)
    with activate_run(context):
        result=client.chat(MESSAGES,timeout=30,max_retries=1,temperature=.3,max_tokens=128)
    assert result.content=='synthetic answer' and [call['timeout'] for call in calls]==[4,2]
    assert all(call['messages']==MESSAGES and call['temperature']==.3 and call['max_tokens']==128 for call in calls)
    assert context.budget.llm_transport_attempts==2 and context.budget.provider_attempts==0
    assert context.budget.model_calls==1  # Native retries share one logical admission.
    assert context.budget.summary()['model_call_scope']=='domain_reservations_and_configured_native_entries'


@pytest.mark.parametrize('cls',SDK)
def test_each_sdk_cancelled_retry_does_not_fall_back(cls):
    context,clock,event=virtual(cancel_on_wait=True);calls=[]
    def create(**kwargs):calls.append(1);raise TimeoutError('controlled retry')
    with pytest.raises(JobCancelled),activate_run(context):sdk_client(cls,create).chat(MESSAGES)
    assert calls==[1] and context.budget.llm_transport_attempts==1


@pytest.mark.parametrize('cls',SDK)
def test_no_run_sdk_failure_keeps_ordinary_fallback_and_retry_count(cls):
    calls=[]
    def create(**kwargs):calls.append(kwargs);raise TimeoutError('controlled retry')
    result=sdk_client(cls,create).chat(MESSAGES,max_retries=1,timeout=7)
    assert result.error=='timeout' and result.content and len(calls)==2
    assert all(call['timeout']==7 for call in calls)


@pytest.mark.parametrize('cls',SDK)
def test_non_retryable_auth_failure_is_still_one_attempt(cls):
    context,clock,event=virtual();calls=[]
    def create(**kwargs):calls.append(1);raise ValueError('401 unauthorized')
    with activate_run(context):result=sdk_client(cls,create).chat(MESSAGES,max_retries=3)
    assert result.error and len(calls)==context.budget.llm_transport_attempts==1


def baidu_client():
    client=object.__new__(module.BaiduClient)
    module.LLMClient.__init__(client,model='synthetic-baidu',temperature=.2,max_tokens=64)
    client._access_token='synthetic-token';client.api_key='synthetic-key';client.secret_key='synthetic-secret';client._client=None
    return client


@pytest.mark.parametrize('stop',['none','cancel','deadline'])
def test_baidu_post_has_parent_timeout_and_preserves_stop(monkeypatch,stop):
    import requests
    context,clock,event=virtual(.5);calls=[]
    monkeypatch.setattr('agent.llm_wait.time',SimpleNamespace(monotonic=lambda:clock[0]))
    def post(*args,**kwargs):
        calls.append(kwargs)
        if stop=='cancel':event.set()
        elif stop=='deadline':clock[0]=1
        return SimpleNamespace(ok=True,json=lambda:{'result':'synthetic answer','usage':{}})
    monkeypatch.setattr(requests,'post',post)
    if stop=='none':
        with activate_run(context):assert baidu_client().chat(MESSAGES).content=='synthetic answer'
    else:
        with pytest.raises(JobCancelled if stop=='cancel' else RuntimeLimit),activate_run(context):
            baidu_client().chat(MESSAGES)
    assert calls[0]['timeout']==.5 and context.budget.llm_transport_attempts==1


@pytest.mark.parametrize('cancel',[False,True])
def test_baidu_auth_has_bounded_transport_and_no_late_token_commit(monkeypatch,cancel):
    import requests
    context,clock,event=virtual(.5);calls=[];client=baidu_client();client._access_token=None
    monkeypatch.setattr('agent.llm_wait.time',SimpleNamespace(monotonic=lambda:clock[0]))
    def get(*args,**kwargs):
        calls.append(kwargs)
        if cancel:event.set()
        return SimpleNamespace(ok=True,json=lambda:{'access_token':'synthetic-new-token'})
    monkeypatch.setattr(requests,'get',get)
    if cancel:
        with pytest.raises(JobCancelled),activate_run(context):client._init_client()
        assert client._access_token is None
    else:
        with activate_run(context):client._init_client()
        assert client._access_token=='synthetic-new-token'
    assert calls[0]['timeout']==.5 and context.budget.llm_transport_attempts==1


def test_baidu_auth_without_run_uses_existing_llm_timeout(monkeypatch):
    import requests
    monkeypatch.setenv('LLM_TIMEOUT_SECONDS','9');calls=[]
    monkeypatch.setattr(requests,'get',lambda *a,**kw:(calls.append(kw) or SimpleNamespace(ok=False)))
    baidu_client()._init_client()
    assert calls==[{'timeout':9}]


class Chunks:
    def __init__(self,texts):self.values=iter(texts);self.closed=0;self.next_calls=0
    def __iter__(self):return self
    def __next__(self):
        self.next_calls+=1
        return SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=next(self.values)))])
    def close(self):self.closed+=1


def test_stream_normal_completion_counts_create_once_and_closes(monkeypatch):
    entries=[];monkeypatch.setattr(module,'get_metrics_collector',lambda:SimpleNamespace(record=lambda **kw:entries.append(kw)))
    context,clock,event=virtual();stream=Chunks(['one','two']);calls=[]
    monkeypatch.setattr('agent.llm_stream.time',SimpleNamespace(monotonic=lambda:clock[0]))
    monkeypatch.setattr('agent.llm_wait.time',SimpleNamespace(monotonic=lambda:clock[0]))
    client=sdk_client(module.DeepSeekClient,lambda **kw:(calls.append(kw) or stream))
    with activate_run(context):parts=list(client.chat_stream(MESSAGES))
    assert parts==['one','two'] and stream.closed==1 and len(calls)==context.budget.llm_transport_attempts==1
    assert entries[-1]['success'] is True and calls[0]['timeout']==1


def test_stream_cancel_between_chunks_never_fetches_next_or_calls_sync_fallback(monkeypatch):
    entries=[];monkeypatch.setattr(module,'get_metrics_collector',lambda:SimpleNamespace(record=lambda **kw:entries.append(kw)))
    context,clock,event=virtual();stream=Chunks(['one','two']);calls=[]
    client=sdk_client(module.DeepSeekClient,lambda **kw:(calls.append(kw) or stream))
    with pytest.raises(JobCancelled),activate_run(context):
        iterator=client.chat_stream(MESSAGES);assert next(iterator)=='one';event.set();next(iterator)
    assert stream.next_calls==1 and stream.closed==1 and len(calls)==1
    assert entries[-1]['success'] is False
    assert entries[-1]['error'] == 'interrupted'


def test_late_stream_creation_is_closed_and_never_consumed():
    context,clock,event=virtual();stream=Chunks(['one']);calls=[]
    def create(**kwargs):calls.append(1);event.set();return stream
    with pytest.raises(JobCancelled),activate_run(context):list(sdk_client(module.DeepSeekClient,create).chat_stream(MESSAGES))
    assert stream.closed==1 and stream.next_calls==0 and calls==[1]


def test_stream_consumer_close_marks_interrupted_and_releases_resource(monkeypatch):
    entries=[];monkeypatch.setattr(module,'get_metrics_collector',lambda:SimpleNamespace(record=lambda **kw:entries.append(kw)))
    context,clock,event=virtual();stream=Chunks(['one','two']);client=sdk_client(module.DeepSeekClient,lambda **kw:stream)
    with activate_run(context):
        iterator=client.chat_stream(MESSAGES);assert next(iterator)=='one';iterator.close()
    assert stream.closed==1 and entries[-1]['success'] is False


def test_bayesian_router_does_not_record_budget_stop_as_model_failure(monkeypatch):
    router=object.__new__(module.BayesianModelRouter);records=[]
    def fail(*a,**kw):raise RuntimeLimit('MODEL_CALL_BUDGET','controlled stop')
    router._clients={'synthetic-model':SimpleNamespace(chat=fail)}
    router.record_result=lambda *a:records.append(a)
    with pytest.raises(RuntimeLimit):router.chat(MESSAGES,force_model='synthetic-model')
    assert records==[]


def test_async_retry_timeout_shrinks_and_transports_are_counted(monkeypatch):
    import httpx
    context,clock,event=virtual(4);calls=[];waits=[]
    monkeypatch.setattr('agent.llm_async.time',SimpleNamespace(monotonic=lambda:clock[0]))
    class Client:
        def __init__(self,**kwargs):calls.append(kwargs)
        async def __aenter__(self):return self
        async def __aexit__(self,*args):return None
        async def post(self,*a,**kw):
            if len(calls)==1:clock[0]+=1;raise TimeoutError('controlled retry')
            return SimpleNamespace(raise_for_status=lambda:None,json=lambda:{'choices':[{'message':{'content':'answer'}}]})
    async def pause(seconds):waits.append(seconds);clock[0]+=seconds
    monkeypatch.setattr(httpx,'AsyncClient',Client)
    monkeypatch.setattr(asyncio,'sleep',pause)
    async def run():
        with activate_run(context):assert (await sdk_client(module.OpenAIClient,lambda **kw:None).achat(MESSAGES)).content=='answer'
    asyncio.run(run())
    assert calls[0]['timeout']==4 and calls[1]['timeout']==pytest.approx(2)
    assert context.budget.llm_transport_attempts==2 and sum(waits)==pytest.approx(1)


def test_async_cancel_during_retry_pause_starts_no_second_transport(monkeypatch):
    import httpx
    context,clock,event=virtual(4);calls=[];closed=[]
    class Client:
        def __init__(self,**kwargs):calls.append(kwargs)
        async def __aenter__(self):return self
        async def __aexit__(self,*args):closed.append(1)
        async def post(self,*a,**kw):raise TimeoutError('controlled retry')
    async def pause(seconds):event.set();clock[0]+=seconds
    monkeypatch.setattr(httpx,'AsyncClient',Client);monkeypatch.setattr(asyncio,'sleep',pause)
    async def run():
        with pytest.raises(JobCancelled),activate_run(context):await sdk_client(module.OpenAIClient,lambda **kw:None).achat(MESSAGES)
    asyncio.run(run())
    assert len(calls)==len(closed)==context.budget.llm_transport_attempts==1


@pytest.mark.parametrize('count',[0,2,True,-1,'2'])
def test_journal_llm_counter_is_separate_and_strict(tmp_path,count):
    from agent.run_journal import RunJournal
    from agent.routing.demand import DialogueStateStore
    journal=RunJournal(DialogueStateStore(tmp_path/'state.db'));journal.start('r','u','c')
    journal.finish('r','u','c',status='done',budget={'llm_transport_attempts':count,'llm_transport_scope':'private-payload'})
    value=journal.get('u','c','r')['budget']
    assert ('llm_transport_attempts' in value) is (type(count) is int and count>=0)
    if 'llm_transport_attempts' in value:assert value['llm_transport_scope']=='configured_client_hooks_including_auth'
    assert 'private-' not in str(value)


def test_native_task_cancel_preserves_exception_closes_client_and_cancels_run(monkeypatch,tmp_path):
    import httpx
    from agent.run_context import bind_run_journal
    from agent.run_journal import RunJournal
    from agent.routing.demand import DialogueStateStore
    context=RunContext('synthetic-a','async-chat');closed=[]
    store=DialogueStateStore(tmp_path/'state.db')
    async def run():
        started=asyncio.Event()
        class Client:
            def __init__(self,**kwargs):pass
            async def __aenter__(self):return self
            async def __aexit__(self,*args):closed.append(1)
            async def post(self,*a,**kw):
                started.set();await asyncio.Event().wait()
        monkeypatch.setattr(httpx,'AsyncClient',Client)
        async def invoke():
            with activate_run(context):
                bind_run_journal(store)
                await sdk_client(module.OpenAIClient,lambda **kw:None).achat(MESSAGES)
        task=asyncio.create_task(invoke());await started.wait();task.cancel()
        with pytest.raises(asyncio.CancelledError):await task
    asyncio.run(run())
    assert closed==[1] and context.status=='cancelled'
    assert context.cancel_event.is_set()
    assert context.budget.summary()['stop_code']=='CANCELLED'
    assert context.budget.llm_transport_attempts==1
    assert RunJournal(store).get('synthetic-a','async-chat',context.run_id)['status']=='cancelled'


def test_actual_enhanced_itinerary_uses_sdk_once_and_replays_without_new_transport(runtime,monkeypatch):
    import json
    from agent.run_journal import RunJournal
    runtime.agent.use_llm = True
    runtime.agent.response_generator._use_llm = True
    first=runtime.agent.chat_enhanced('synthetic-a','杭州一日游',start_new=True,command_id='a'*32)
    assert first.personalization_info['travel_intake_active']
    calls=[]
    proposal={'schema_version':1,'days':[{'day':1,'city':'杭州','stops':[{'name':'西湖博物馆'},{'name':'断桥'}]}],'assumptions':['合成起点待确认']}
    def create(**kwargs):calls.append(kwargs);return response(json.dumps(proposal,ensure_ascii=False))
    client=sdk_client(module.DeepSeekClient,create)
    monkeypatch.setattr(runtime.agent.response_generator,'_get_llm_client',lambda:client)
    result=runtime.agent.chat_enhanced('synthetic-a','跳过，直接给方案',conversation_id=first.conversation_id,command_id='b'*32)
    budget=result.personalization_info['run']['budget']
    assert budget['model_calls']==budget['llm_transport_attempts']==1 and len(calls)==1
    assert budget['provider_attempts']==len(runtime.provider.requests)>0
    journal=RunJournal(runtime.agent._dialogue_store).get('synthetic-a',result.conversation_id,result.personalization_info['run']['run_id'])
    assert journal['budget']['llm_transport_attempts']==1 and journal['status']=='waiting_user'
    cached=runtime.agent.chat_enhanced('synthetic-a','跳过，直接给方案',conversation_id=first.conversation_id,command_id='b'*32)
    assert cached.message==result.message and len(calls)==1


def test_enhanced_sdk_late_cancel_is_journalled_without_proposal_or_turn(runtime,monkeypatch):
    import json
    from agent.run_journal import RunJournal
    from agent.run_context import current_run
    runtime.agent.use_llm = True
    runtime.agent.response_generator._use_llm = True
    first=runtime.agent.chat_enhanced('synthetic-a','杭州一日游',start_new=True,command_id='a'*32)
    assert first.personalization_info['travel_intake_active']
    history=runtime.agent.short_term_memory.get_conversation_history(first.conversation_id)
    event=Event();contexts=[];calls=[]
    proposal={'schema_version':1,'days':[{'day':1,'city':'杭州','stops':[{'name':'西湖博物馆'}]}],'assumptions':[]}
    def create(**kwargs):
        calls.append(kwargs);contexts.append(current_run());event.set()
        return response(json.dumps(proposal,ensure_ascii=False))
    monkeypatch.setattr(runtime.agent.response_generator,'_get_llm_client',lambda:sdk_client(module.DeepSeekClient,create))
    with pytest.raises(JobCancelled):
        runtime.agent.chat_enhanced('synthetic-a','跳过，直接给方案',conversation_id=first.conversation_id,cancel_event=event,command_id='c'*32)
    context=contexts[0]
    assert len(calls)==1 and not runtime.provider.requests
    assert runtime.agent.short_term_memory.get_conversation_history(context.conversation_id)==history
    record=RunJournal(runtime.agent._dialogue_store).get('synthetic-a',context.conversation_id,context.run_id)
    assert record['status']=='cancelled' and record['budget']['llm_transport_attempts']==1
