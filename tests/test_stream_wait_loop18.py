"""Finite stream waiting with synthetic resources that are always released."""
from threading import Event,Timer
import time
import pytest

import llm.client as module
from agent.run_context import RunContext,activate_run
from agent.tool_runtime import RunBudget,RuntimeLimit
from tests.test_llm_transport_loop15 import isolated_io,sdk_client,Chunks,MESSAGES
from tests.test_llm_transport_loop15 import SDK,response
from agent.run_context import current_run,RunScopeError,bind_run_journal
from agent.trace import JobCancelled
from types import SimpleNamespace


@pytest.fixture(autouse=True)
def owned_pool(monkeypatch):
    import agent.llm_wait as wait
    pool=wait.BoundedLLMRuntime(max_workers=1)
    monkeypatch.setattr(wait,'_runtime',pool)
    yield pool
    pool.shutdown(wait=True)


def drained(context):
    deadline=time.monotonic()+2
    while context.budget.llm_streams_in_flight and time.monotonic()<deadline:Event().wait(.005)
    assert context.budget.llm_streams_in_flight==0


@pytest.mark.parametrize('boundary',['create','iter','next','close'])
def test_blocking_stream_boundary_does_not_hold_caller(boundary):
    released=Event();entered=Event();calls=[]
    def block():entered.set();released.wait(2)
    class Stream(Chunks):
        def __iter__(self):
            if boundary=='iter':block()
            return self
        def __next__(self):
            if boundary=='next':block()
            return super().__next__()
        def close(self):
            if boundary=='close':block()
            super().close()
    stream=Stream(['answer'])
    def create(**kw):
        calls.append(kw)
        if boundary=='create':block()
        return stream
    timer=Timer(.3,released.set);timer.start();context=RunContext('synthetic-a',budget=RunBudget(timeout_seconds=2))
    begin=time.monotonic()
    try:
        with pytest.raises(RuntimeLimit) as error,activate_run(context):
            list(sdk_client(module.DeepSeekClient,create).chat_stream(MESSAGES,timeout=.03,max_retries=0))
        assert error.value.code=='LLM_WAIT_TIMEOUT' and error.value.may_still_run
        assert time.monotonic()-begin<.22 and entered.is_set() and len(calls)==1
    finally:released.set();timer.cancel();timer.join()


@pytest.mark.parametrize('cls',SDK)
def test_configured_sdk_stream_keeps_options_and_single_admission(cls):
    calls=[];context=RunContext('synthetic-a');raw=Chunks(['one','two'])
    client=sdk_client(cls,lambda **kw:(calls.append(kw) or raw))
    with activate_run(context):assert list(client.chat_stream(MESSAGES,temperature=.3,max_tokens=128,timeout=1))==['one','two']
    assert len(calls)==context.budget.model_calls==context.budget.llm_transport_attempts==1
    assert calls[0]['temperature']==.3 and calls[0]['max_tokens']==128 and calls[0]['stream'] is True
    assert raw.closed==1 and context.budget.llm_streams_in_flight==context.budget.llm_in_flight==0


def test_resource_stays_on_one_worker_and_never_prefetches():
    from threading import current_thread
    seen=[];context=RunContext('synthetic-a');raw=None
    def note(kind):seen.append((kind,current_thread().name,current_run()))
    class Stream(Chunks):
        def __iter__(self):note('iter');return self
        def __next__(self):note('next');return super().__next__()
        def close(self):note('close');super().close()
    raw=Stream(['one','two'])
    def create(**kw):note('create');return raw
    with activate_run(context):
        iterator=sdk_client(module.DeepSeekClient,create).chat_stream(MESSAGES)
        assert next(iterator)=='one';Event().wait(.07)
        assert raw.next_calls==1 and context.budget.llm_streams_in_flight==1
        iterator.close()
    assert raw.closed==1 and raw.next_calls==1
    assert len({name for _,name,_ in seen})==1 and seen[0][1].startswith('agent-llm')
    assert all(run is context for _,_,run in seen)


@pytest.mark.parametrize('boundary',['create','iter','next','close'])
def test_late_stream_has_one_serial_close_and_retains_capacity(tmp_path,boundary):
    from agent.run_journal import RunJournal
    from agent.routing.demand import DialogueStateStore
    released=Event();in_operation=Event();concurrent=[];parts=[];calls=[]
    def block():
        in_operation.set();released.wait(2);in_operation.clear()
    class Stream(Chunks):
        def __iter__(self):
            if boundary=='iter':block()
            return self
        def __next__(self):
            if boundary=='next':block()
            return super().__next__()
        def close(self):
            if in_operation.is_set():concurrent.append('close raced another SDK operation')
            if boundary=='close':block()
            super().close()
    raw=Stream(['late']);context=RunContext('synthetic-a','chat');store=DialogueStateStore(tmp_path/'state.db')
    def create(**kw):
        calls.append(kw)
        if boundary=='create':block()
        return raw
    try:
        with pytest.raises(RuntimeLimit),activate_run(context):
            bind_run_journal(store)
            for part in sdk_client(module.DeepSeekClient,create).chat_stream(MESSAGES,timeout=.03,max_retries=0):parts.append(part)
        assert parts==(['late'] if boundary=='close' else []) and raw.closed==0
        record=RunJournal(store).get('synthetic-a','chat',context.run_id)
        assert record['status']=='failed' and record['budget']['llm_streams_in_flight']==1
        assert record['budget']['llm_stream_scope']=='bound_sdk_stream_lifecycles'
        other=RunContext('synthetic-b')
        with pytest.raises(RuntimeLimit) as error,activate_run(other):sdk_client(module.DeepSeekClient,lambda **kw:response()).chat([])
        assert error.value.code=='LLM_CAPACITY' and other.budget.llm_transport_attempts==0
    finally:released.set()
    drained(context);assert raw.closed==1 and not concurrent and len(calls)==1
    assert RunJournal(store).get('synthetic-a','chat',context.run_id)==record
    healthy=RunContext('synthetic-c')
    with activate_run(healthy):assert sdk_client(module.DeepSeekClient,lambda **kw:response()).chat([]).content


@pytest.mark.parametrize('stop',['cancel','deadline'])
def test_stop_while_fetching_keeps_first_reason_and_discards_late_chunk(stop):
    released=Event();event=Event();clock=[0.0];timers=[];parts=[]
    context=RunContext('synthetic-a',cancel_event=event,budget=RunBudget(timeout_seconds=1,clock=lambda:clock[0]))
    class Stream(Chunks):
        def __next__(self):
            timer=Timer(.025,event.set if stop=='cancel' else lambda:clock.__setitem__(0,2.0))
            timers.append(timer);timer.start();released.wait(2)
            return super().__next__()
    raw=Stream(['late'])
    try:
        expected=JobCancelled if stop=='cancel' else RuntimeLimit
        with pytest.raises(expected) as error,activate_run(context):
            for part in sdk_client(module.DeepSeekClient,lambda **kw:raw).chat_stream(MESSAGES,timeout=.5):parts.append(part)
        if stop=='deadline':assert error.value.code=='RUN_DEADLINE'
        assert not parts and raw.closed==0 and context.budget.llm_streams_in_flight==1
    finally:
        released.set()
        for timer in timers:timer.cancel();timer.join()
    drained(context);assert raw.closed==1 and not parts


def test_consumer_close_is_finite_when_sdk_close_blocks(monkeypatch):
    released=Event();entered=Event();entries=[];context=RunContext('synthetic-a')
    monkeypatch.setattr(module,'get_metrics_collector',lambda:SimpleNamespace(record=lambda **kw:entries.append(kw)))
    class Stream(Chunks):
        def close(self):entered.set();released.wait(2);super().close()
    raw=Stream(['one','two'])
    try:
        with pytest.raises(RuntimeLimit) as error,activate_run(context):
            iterator=sdk_client(module.DeepSeekClient,lambda **kw:raw).chat_stream(MESSAGES,timeout=.03)
            assert next(iterator)=='one';begin=time.monotonic();iterator.close()
            assert time.monotonic()-begin<.2
        assert error.value.code=='LLM_WAIT_TIMEOUT' and entered.is_set()
        assert raw.closed==0 and entries[-1]['success'] is False
    finally:released.set()
    drained(context);assert raw.closed==1


def test_normal_eof_with_blocked_close_is_not_reported_success(monkeypatch):
    released=Event();entries=[];context=RunContext('synthetic-a')
    monkeypatch.setattr(module,'get_metrics_collector',lambda:SimpleNamespace(record=lambda **kw:entries.append(kw)))
    class Stream(Chunks):
        def close(self):released.wait(2);super().close()
    raw=Stream(['one'])
    try:
        with pytest.raises(RuntimeLimit),activate_run(context):list(sdk_client(module.DeepSeekClient,lambda **kw:raw).chat_stream(MESSAGES,timeout=.03))
        assert entries[-1]['success'] is False and entries[-1]['error']=='interrupted'
    finally:released.set()


def test_native_create_error_retries_without_extra_logical_admission(monkeypatch):
    calls=[];raw=Chunks(['one']);context=RunContext('synthetic-a')
    monkeypatch.setattr(module,'provider_pause',lambda *a,**kw:None)
    def create(**kw):
        calls.append(kw)
        if len(calls)==1:raise TimeoutError('controlled native stream timeout')
        return raw
    with activate_run(context):assert list(sdk_client(module.DeepSeekClient,create).chat_stream(MESSAGES,max_retries=1))==['one']
    assert context.budget.model_calls==1 and context.budget.llm_transport_attempts==len(calls)==2
    assert raw.closed==1


def test_ordinary_stream_failure_keeps_second_request_fallback():
    calls=[];context=RunContext('synthetic-a');raw=None
    class Stream(Chunks):
        def __next__(self):raise ValueError('controlled stream parse failure')
    raw=Stream([])
    def create(**kw):calls.append(kw);return raw if kw.get('stream') else response()
    with activate_run(context):assert list(sdk_client(module.DeepSeekClient,create).chat_stream(MESSAGES))==['synthetic answer']
    assert context.budget.model_calls==context.budget.llm_transport_attempts==len(calls)==2 and raw.closed==1


def test_stream_cannot_move_to_another_run():
    from agent.llm_stream import open_sdk_stream
    raw=Chunks(['private']);first=RunContext('synthetic-a')
    with activate_run(first):bound=open_sdk_stream(lambda timeout:raw,1)
    other=RunContext('synthetic-b')
    with activate_run(other),pytest.raises(RunScopeError):next(bound)
    bound.close();drained(first)
    assert raw.closed==1 and raw.next_calls==0 and other.budget.model_calls==0


def test_owner_completion_cleans_idle_stream_without_prefetch():
    raw=Chunks(['one','two']);context=RunContext('synthetic-a')
    with activate_run(context):
        iterator=sdk_client(module.DeepSeekClient,lambda **kw:raw).chat_stream(MESSAGES)
        assert next(iterator)=='one'
    drained(context);iterator.close()
    assert raw.closed==1 and raw.next_calls==1 and context.status=='done'


def test_unbound_stream_keeps_legacy_caller_thread():
    from threading import current_thread
    names=[];caller=current_thread().name
    class Stream(Chunks):
        def __next__(self):names.append(current_thread().name);return super().__next__()
        def close(self):names.append(current_thread().name);super().close()
    raw=Stream(['one'])
    assert list(sdk_client(module.DeepSeekClient,lambda **kw:raw).chat_stream(MESSAGES))==['one']
    assert set(names)=={caller} and raw.closed==1


@pytest.mark.parametrize('value',[0,2,True,-1,'private'])
def test_journal_stream_observation_has_strict_scope(value):
    import json
    from agent.run_journal import _budget
    stored=json.loads(_budget({'llm_streams_in_flight':value,'llm_stream_scope':'bound_sdk_stream_lifecycles'}))
    valid=type(value) is int and value>=0
    assert ('llm_streams_in_flight' in stored)==valid and ('llm_stream_scope' in stored)==valid
    assert 'private' not in str(stored)


def test_parallel_pull_is_rejected_without_second_sdk_next():
    from concurrent.futures import ThreadPoolExecutor
    from contextvars import copy_context
    from agent.llm_stream import open_sdk_stream
    entered=Event();released=Event();context=RunContext('synthetic-a')
    class Stream(Chunks):
        def __next__(self):entered.set();released.wait(2);return super().__next__()
    raw=Stream(['one'])
    with activate_run(context):
        bound=open_sdk_stream(lambda timeout:raw,1)
        with ThreadPoolExecutor(max_workers=1) as pool:
            future=pool.submit(copy_context().run,next,bound)
            try:
                assert entered.wait(1)
                with pytest.raises(RunScopeError):next(bound)
            finally:released.set()
            assert future.result(timeout=1).choices[0].delta.content=='one'
        bound.close()
    assert raw.next_calls==raw.closed==1
