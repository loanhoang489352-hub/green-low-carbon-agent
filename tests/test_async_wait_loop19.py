"""Owned async attempts over controlled HTTP contexts; all tasks are drained."""
import asyncio,time
from types import SimpleNamespace
import pytest

import llm.client as module
from agent.run_context import RunContext,activate_run,current_run
from agent.tool_runtime import RunBudget,RuntimeLimit
from tests.test_llm_transport_loop15 import isolated_io,sdk_client,MESSAGES
from tests.test_llm_transport_loop15 import response
from agent.trace import JobCancelled
from agent.run_context import bind_run_journal


@pytest.fixture(autouse=True)
def owned_pool(monkeypatch):
    import agent.llm_wait as wait
    pool=wait.BoundedLLMRuntime(max_workers=1)
    monkeypatch.setattr(wait,'_runtime',pool)
    yield pool
    pool.shutdown(wait=True)


async def drained(context):
    deadline=time.monotonic()+2
    while context.budget.llm_async_in_flight and time.monotonic()<deadline:await asyncio.sleep(.005)
    assert context.budget.llm_async_in_flight==0


def answer():return SimpleNamespace(raise_for_status=lambda:None,json=lambda:{'choices':[{'message':{'content':'answer'}}]})


@pytest.mark.parametrize('boundary',['enter','post','exit'])
def test_async_native_timeout_bounds_whole_context(monkeypatch,boundary):
    import httpx
    monkeypatch.setenv('LLM_TIMEOUT_SECONDS','.03')
    async def run():
        release=asyncio.Event();context=RunContext('synthetic-a',budget=RunBudget(timeout_seconds=2))
        class Client:
            def __init__(self,**kw):pass
            async def __aenter__(self):
                if boundary=='enter':await release.wait()
                return self
            async def __aexit__(self,*a):
                if boundary=='exit':await release.wait()
            async def post(self,*a,**kw):
                if boundary=='post':await release.wait()
                return answer()
        monkeypatch.setattr(httpx,'AsyncClient',Client)
        timer=asyncio.get_running_loop().call_later(.3,release.set);begin=time.monotonic()
        try:
            with pytest.raises(RuntimeLimit) as error,activate_run(context):
                await sdk_client(module.OpenAIClient,lambda **kw:None).achat(MESSAGES)
            assert error.value.code=='LLM_WAIT_TIMEOUT' and time.monotonic()-begin<.2
        finally:release.set();timer.cancel();await asyncio.sleep(0)
    asyncio.run(run())


def test_owner_cancel_does_not_wait_for_uncooperative_exit(monkeypatch):
    import httpx
    async def run():
        release=asyncio.Event();entered=asyncio.Event();context=RunContext('synthetic-a')
        class Client:
            def __init__(self,**kw):pass
            async def __aenter__(self):return self
            async def __aexit__(self,*a):await release.wait()
            async def post(self,*a,**kw):entered.set();await asyncio.Event().wait()
        monkeypatch.setattr(httpx,'AsyncClient',Client)
        async def invoke():
            with activate_run(context):await sdk_client(module.OpenAIClient,lambda **kw:None).achat(MESSAGES)
        task=asyncio.create_task(invoke());await entered.wait()
        timer=asyncio.get_running_loop().call_later(.3,release.set);begin=time.monotonic();task.cancel()
        try:
            with pytest.raises(asyncio.CancelledError):await task
            assert time.monotonic()-begin<.2 and context.status=='cancelled'
        finally:release.set();timer.cancel();await asyncio.sleep(0)
    asyncio.run(run())


def test_async_attempt_has_separate_in_flight_count(monkeypatch):
    import httpx
    seen=[];context=RunContext('synthetic-a')
    class Client:
        def __init__(self,**kw):pass
        async def __aenter__(self):return self
        async def __aexit__(self,*a):pass
        async def post(self,*a,**kw):seen.append(current_run().budget.summary().get('llm_async_in_flight'));return answer()
    monkeypatch.setattr(httpx,'AsyncClient',Client)
    async def run():
        with activate_run(context):await sdk_client(module.OpenAIClient,lambda **kw:None).achat(MESSAGES)
    asyncio.run(run());assert seen==[1] and context.budget.summary()['llm_async_in_flight']==0


@pytest.mark.parametrize('boundary',['enter','post','exit'])
def test_suppressed_cancel_keeps_capacity_and_terminal_snapshot(monkeypatch,tmp_path,boundary):
    import httpx
    from agent.run_journal import RunJournal
    from agent.routing.demand import DialogueStateStore
    monkeypatch.setenv('LLM_TIMEOUT_SECONDS','.03')
    async def run():
        release=asyncio.Event();swallowed=asyncio.Event();posts=[];parsed=[];closed=[]
        context=RunContext('synthetic-a','chat');store=DialogueStateStore(tmp_path/'state.db')
        async def block():
            try:await release.wait()
            except asyncio.CancelledError:swallowed.set();await release.wait()
        class Client:
            def __init__(self,**kw):pass
            async def __aenter__(self):
                if boundary=='enter':await block()
                return self
            async def __aexit__(self,*a):
                if boundary=='exit':await block()
                closed.append(1)
            async def post(self,*a,**kw):
                posts.append(kw)
                if boundary=='post':await block()
                return SimpleNamespace(raise_for_status=lambda:None,json=lambda:(parsed.append(1) or answer().json()))
        monkeypatch.setattr(httpx,'AsyncClient',Client)
        try:
            begin=time.monotonic()
            with pytest.raises(RuntimeLimit) as error,activate_run(context):
                bind_run_journal(store);await sdk_client(module.OpenAIClient,lambda **kw:None).achat(MESSAGES)
            assert error.value.code=='LLM_WAIT_TIMEOUT' and error.value.may_still_run
            assert time.monotonic()-begin<.5 and swallowed.is_set() and not closed
            record=RunJournal(store).get('synthetic-a','chat',context.run_id)
            assert record['status']=='failed' and record['error_code']=='LLM_WAIT_TIMEOUT'
            assert record['budget']['llm_async_in_flight']==1
            assert record['budget']['llm_async_scope']=='bound_openai_async_operations'
            assert record['budget']['llm_in_flight']==record['budget']['llm_streams_in_flight']==0
        finally:release.set();await drained(context)
        assert RunJournal(store).get('synthetic-a','chat',context.run_id)==record and closed==[1]
        assert len(posts)==int(boundary!='enter') and len(parsed)==int(boundary=='exit')
    asyncio.run(run())


@pytest.mark.parametrize('stop',['event','deadline','native'])
def test_parent_stop_keeps_reason_while_child_is_still_exiting(monkeypatch,tmp_path,stop):
    import httpx
    from agent.run_journal import RunJournal
    from agent.routing.demand import DialogueStateStore
    async def run():
        release=asyncio.Event();started=asyncio.Event();exiting=asyncio.Event();clock=[0.0]
        context=RunContext('synthetic-a','chat',budget=RunBudget(timeout_seconds=1,clock=lambda:clock[0]))
        store=DialogueStateStore(tmp_path/'state.db');timers=[]
        class Client:
            def __init__(self,**kw):pass
            async def __aenter__(self):return self
            async def __aexit__(self,*a):exiting.set();await release.wait()
            async def post(self,*a,**kw):
                started.set()
                if stop!='native':
                    callback=context.cancel_event.set if stop=='event' else lambda:clock.__setitem__(0,2.0)
                    timers.append(asyncio.get_running_loop().call_later(.025,callback))
                await asyncio.Event().wait()
        monkeypatch.setattr(httpx,'AsyncClient',Client)
        async def invoke():
            with activate_run(context):
                bind_run_journal(store);await sdk_client(module.OpenAIClient,lambda **kw:None).achat(MESSAGES)
        owner=asyncio.create_task(invoke());await started.wait();begin=time.monotonic()
        if stop=='native':owner.cancel()
        expected=asyncio.CancelledError if stop=='native' else RuntimeLimit if stop=='deadline' else JobCancelled
        try:
            with pytest.raises(expected) as error:await owner
            if stop=='deadline':assert error.value.code=='RUN_DEADLINE'
            assert time.monotonic()-begin<.3 and exiting.is_set()
            assert context.budget.llm_async_in_flight==1
            record=RunJournal(store).get('synthetic-a','chat',context.run_id)
            assert record['status']==('failed' if stop=='deadline' else 'cancelled')
            assert record['budget']['llm_async_in_flight']==1
            if stop=='native':assert context.cancel_event.is_set()
        finally:
            release.set()
            for timer in timers:timer.cancel()
            await drained(context)
        assert RunJournal(store).get('synthetic-a','chat',context.run_id)==record
    asyncio.run(run())


def test_async_pending_cleanup_blocks_sync_and_stream_until_task_done(monkeypatch):
    import httpx
    async def run():
        release=asyncio.Event();context=RunContext('synthetic-a')
        class Client:
            def __init__(self,**kw):pass
            async def __aenter__(self):return self
            async def __aexit__(self,*a):
                try:await release.wait()
                except asyncio.CancelledError:await release.wait()
            async def post(self,*a,**kw):return answer()
        monkeypatch.setattr(httpx,'AsyncClient',Client);monkeypatch.setenv('LLM_TIMEOUT_SECONDS','.03')
        try:
            with pytest.raises(RuntimeLimit),activate_run(context):await sdk_client(module.OpenAIClient,lambda **kw:None).achat(MESSAGES)
            for stream in (False,True):
                peer=RunContext('synthetic-b');calls=[]
                with pytest.raises(RuntimeLimit) as error,activate_run(peer):
                    client=sdk_client(module.DeepSeekClient,lambda **kw:(calls.append(1) or response()))
                    list(client.chat_stream(MESSAGES)) if stream else client.chat(MESSAGES)
                assert error.value.code=='LLM_CAPACITY' and not calls and peer.budget.llm_transport_attempts==0
        finally:release.set();await drained(context)
        healthy=RunContext('synthetic-c')
        with activate_run(healthy):assert (await sdk_client(module.OpenAIClient,lambda **kw:None).achat(MESSAGES)).content=='answer'
    asyncio.run(run())


def test_task_keeps_identity_and_owns_entire_context(monkeypatch):
    import httpx
    seen=[];context=RunContext('synthetic-a','chat')
    def note(stage):seen.append((stage,asyncio.current_task(),current_run(),context.budget.llm_async_in_flight))
    class Client:
        def __init__(self,**kw):note('construct')
        async def __aenter__(self):note('enter');return self
        async def __aexit__(self,*a):note('exit')
        async def post(self,*a,**kw):note('post');return answer()
    monkeypatch.setattr(httpx,'AsyncClient',Client)
    async def run():
        parent=asyncio.current_task()
        with activate_run(context):await sdk_client(module.OpenAIClient,lambda **kw:None).achat(MESSAGES)
        assert {task for _,task,_,_ in seen}!={parent} and len({task for _,task,_,_ in seen})==1
    asyncio.run(run())
    assert all(owner is context and count==1 for _,_,owner,count in seen)
    assert [stage for stage,*_ in seen]==['construct','enter','post','exit']
    assert context.budget.model_calls==context.budget.llm_transport_attempts==1


def test_native_async_error_retries_after_context_exit_and_keeps_payload(monkeypatch):
    import httpx
    calls=[];closed=[];context=RunContext('synthetic-a')
    class Client:
        def __init__(self,**kw):pass
        async def __aenter__(self):return self
        async def __aexit__(self,*a):closed.append(1)
        async def post(self,*a,**kw):
            calls.append(kw)
            if len(calls)==1:raise TimeoutError('controlled native error')
            assert closed==[1]
            return answer()
    async def pause(*a):pass
    monkeypatch.setattr(httpx,'AsyncClient',Client);monkeypatch.setattr(module,'async_provider_pause',pause)
    async def run():
        with activate_run(context):assert (await sdk_client(module.OpenAIClient,lambda **kw:None).achat(MESSAGES,temperature=.3,max_tokens=128)).content=='answer'
    asyncio.run(run());assert len(calls)==len(closed)==context.budget.llm_transport_attempts==2
    assert context.budget.model_calls==1 and all(c['json']['temperature']==.3 and c['json']['max_tokens']==128 for c in calls)


def test_unbound_async_keeps_same_task(monkeypatch):
    import httpx
    seen=[]
    class Client:
        def __init__(self,**kw):pass
        async def __aenter__(self):return self
        async def __aexit__(self,*a):pass
        async def post(self,*a,**kw):seen.append(asyncio.current_task());return answer()
    monkeypatch.setattr(httpx,'AsyncClient',Client)
    async def run():
        task=asyncio.current_task();assert (await sdk_client(module.OpenAIClient,lambda **kw:None).achat(MESSAGES)).content=='answer'
        assert seen==[task]
    asyncio.run(run())


def test_forced_mock_does_not_create_async_transport(monkeypatch):
    import httpx
    monkeypatch.setenv('LLM_MOCK','true');monkeypatch.setattr(httpx,'AsyncClient',lambda **kw:pytest.fail('mock created HTTP'))
    context=RunContext('synthetic-a',budget=RunBudget(max_model_calls=0))
    async def run():
        with activate_run(context):assert (await sdk_client(module.OpenAIClient,lambda **kw:None).achat(MESSAGES)).model=='mock'
    asyncio.run(run());assert context.budget.model_calls==context.budget.llm_async_in_flight==0


def test_missing_httpx_uses_existing_sync_fallback_without_double_admission(monkeypatch):
    import builtins
    original=builtins.__import__;calls=[];context=RunContext('synthetic-a',budget=RunBudget(max_model_calls=1))
    def importing(name,*a,**kw):
        if name=='httpx':raise ImportError('controlled optional dependency absence')
        return original(name,*a,**kw)
    client=sdk_client(module.OpenAIClient,lambda **kw:(calls.append(1) or response()))
    async def run():
        with activate_run(context):
            with monkeypatch.context() as local:
                local.setattr(builtins,'__import__',importing)
                assert (await client.achat(MESSAGES)).content=='synthetic answer'
    asyncio.run(run());assert calls==[1] and context.budget.model_calls==1 and context.budget.llm_async_in_flight==0


@pytest.mark.parametrize('value',[0,2,True,-1,'private'])
def test_journal_async_scope_is_strict(value):
    import json
    from agent.run_journal import _budget
    stored=json.loads(_budget({'llm_async_in_flight':value,'llm_async_scope':'bound_openai_async_operations'}))
    valid=type(value) is int and value>=0
    assert ('llm_async_in_flight' in stored)==valid and ('llm_async_scope' in stored)==valid
    assert 'private' not in str(stored)


def test_late_task_exception_is_retrieved_without_loop_log(monkeypatch):
    import httpx,gc
    monkeypatch.setenv('LLM_TIMEOUT_SECONDS','.03')
    async def run():
        release=asyncio.Event();context=RunContext('synthetic-a');errors=[]
        loop=asyncio.get_running_loop();loop.set_exception_handler(lambda _loop,detail:errors.append(detail))
        class Client:
            def __init__(self,**kw):pass
            async def __aenter__(self):return self
            async def __aexit__(self,*a):
                try:await release.wait()
                except asyncio.CancelledError:await release.wait()
                raise ValueError('private late provider exception')
            async def post(self,*a,**kw):return answer()
        monkeypatch.setattr(httpx,'AsyncClient',Client)
        try:
            with pytest.raises(RuntimeLimit),activate_run(context):await sdk_client(module.OpenAIClient,lambda **kw:None).achat(MESSAGES)
        finally:release.set();await drained(context)
        gc.collect();await asyncio.sleep(0)
        assert not errors and context.status=='failed'
    asyncio.run(run())


def test_task_factory_failure_releases_capacity_and_closes_coroutine(monkeypatch):
    from agent.llm_async import async_llm_operation
    context=RunContext('synthetic-a')
    async def operation(timeout):pytest.fail('failed factory started I/O')
    async def run():
        with pytest.raises(ValueError),activate_run(context):
            with monkeypatch.context() as local:
                def fail(*a,**kw):raise ValueError('controlled factory failure')
                local.setattr(asyncio,'create_task',fail)
                await async_llm_operation(operation,1)
        assert context.budget.llm_async_in_flight==0
        healthy=RunContext('synthetic-b')
        with activate_run(healthy):assert sdk_client(module.DeepSeekClient,lambda **kw:response()).chat([]).content
    asyncio.run(run())


def test_stop_before_child_task_starts_has_no_http_request(monkeypatch):
    import httpx
    context=RunContext('synthetic-a');calls=[]
    monkeypatch.setattr(httpx,'AsyncClient',lambda **kw:(calls.append(1) or pytest.fail('late HTTP client')))
    async def run():
        with pytest.raises(JobCancelled),activate_run(context):
            asyncio.get_running_loop().call_soon(context.cancel_event.set)
            await sdk_client(module.OpenAIClient,lambda **kw:None).achat(MESSAGES)
    asyncio.run(run());assert not calls and context.budget.llm_transport_attempts==0
