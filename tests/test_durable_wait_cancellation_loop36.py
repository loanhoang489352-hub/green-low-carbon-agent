"""Real durable intents while waiting; no provider/network, every blocker released."""
from contextlib import closing
from pathlib import Path
import socket
import sqlite3
from threading import Event, Thread
import time
from types import SimpleNamespace
from urllib.parse import unquote,urlsplit
from urllib.request import url2pathname

import pytest

from agent.provider_runtime import provider_pause
from agent.run_context import RunContext,activate_run,bind_run_journal
from agent.run_cancellation import request_run_cancel
from agent.run_journal import RunJournal
from agent.routing.demand import DialogueStateStore
from agent.tool_runtime import BoundedToolRuntime,RunBudget,RuntimeLimit
from agent.trace import JobCancelled
from tests.test_agent_stage_tasks_loop11 import runtime

_SOCKET_CONNECT=socket.socket.connect


@pytest.fixture(scope='module')
def lease_directory(tmp_path_factory):return tmp_path_factory.mktemp('loop36-owner-leases')


@pytest.fixture(autouse=True)
def isolated(tmp_path,monkeypatch,lease_directory):
    original=sqlite3.connect
    def connect(database,*args,**kwargs):
        value=str(database)
        if value.startswith('file:'):value=url2pathname(unquote(urlsplit(value).path))
        assert Path(value).resolve().is_relative_to(tmp_path.resolve()),'database escaped synthetic directory'
        return original(database,*args,**kwargs)
    monkeypatch.setattr(sqlite3,'connect',connect)
    def deny(*args,**kwargs):pytest.fail('unexpected network transport')
    monkeypatch.setattr(socket,'create_connection',deny);monkeypatch.setattr(socket.socket,'connect',deny)
    from agent import run_ownership
    monkeypatch.setattr(run_ownership,'_directory',lambda:lease_directory)
    from agent.cache import query_cache
    monkeypatch.setattr(query_cache,'_cache_instance',None);monkeypatch.setattr(query_cache,'DATA_DIR',tmp_path)


@pytest.fixture
def pool():
    value=BoundedToolRuntime(max_workers=1)
    try:yield value
    finally:value.shutdown(wait=True)


def execution(tmp_path,call,*,budget=None):
    store=DialogueStateStore(tmp_path/'task.db');context=RunContext('synthetic-a','chat-a',budget=budget or RunBudget())
    bound,finished=Event(),Event();errors=[];results=[]
    def run():
        try:
            with activate_run(context):
                bind_run_journal(store);bound.set();results.append(call(context))
        except BaseException as error:errors.append(error)
        finally:finished.set()
    thread=Thread(target=run,daemon=True);thread.start()
    assert bound.wait(2),'Run never bound'
    return SimpleNamespace(store=store,context=context,finished=finished,thread=thread,errors=errors,results=results)


def cancel(value):
    return request_run_cancel(value.store.path,'synthetic-a','chat-a',value.context.run_id)


def test_durable_intent_stops_tool_wait_before_worker_exits(tmp_path,pool):
    started,release,worker_finished=Event(),Event(),Event()
    def tool():
        started.set()
        try:assert release.wait(3);return 'private late result'
        finally:worker_finished.set()
    value=execution(tmp_path,lambda context:pool.execute(tool,2))
    try:
        assert started.wait(2);receipt=cancel(value)
        assert receipt['request_status']=='requested' and receipt['underlying_calls_stopped'] is None
        assert value.finished.wait(.6),'caller still waiting for blocked tool after durable cancellation'
        assert not worker_finished.is_set() and not value.results
        assert len(value.errors)==1 and isinstance(value.errors[0],JobCancelled)
        assert RunJournal(value.store).get('synthetic-a','chat-a',value.context.run_id)['status']=='cancelled'
        with pytest.raises(RuntimeLimit) as capacity:pool.execute(lambda:pytest.fail('occupied slot reused'),.2)
        assert capacity.value.code=='TOOL_CAPACITY'
    finally:release.set();value.thread.join(3);assert worker_finished.wait(2)
    # Probe only after real completion; capacity failures never execute the call.
    end=time.monotonic()+2
    while True:
        try:
            with activate_run(RunContext('synthetic-b','chat-b')):assert pool.execute(lambda:'new run',.2)=='new run'
            break
        except RuntimeLimit as error:
            assert error.code=='TOOL_CAPACITY' and time.monotonic()<end;Event().wait(.005)


def test_durable_intent_stops_retry_pause_before_original_interval(tmp_path,monkeypatch):
    entered=Event()
    from agent import provider_runtime
    original=provider_runtime.provider_pause
    # Entry barrier only; the real event wait and real persistent checkpoint run.
    def pause(context):entered.set();return original(2)
    value=execution(tmp_path,pause)
    try:
        assert entered.wait(2);cancel(value)
        assert value.finished.wait(.6),'retry pause did not observe durable cancellation'
        assert len(value.errors)==1 and isinstance(value.errors[0],JobCancelled) and not value.results
    finally:value.thread.join(3)


def test_intent_before_tool_admission_does_not_start_or_consume_slot(tmp_path,pool):
    context=RunContext('synthetic-a','chat-a');store=DialogueStateStore(tmp_path/'task.db');calls=[]
    with pytest.raises(JobCancelled),activate_run(context):
        bind_run_journal(store)
        request_run_cancel(store.path,'synthetic-a','chat-a',context.run_id)
        pool.execute(lambda:calls.append(1),.2)
    assert not calls and pool.execute(lambda:'slot available',.2)=='slot available'


@pytest.mark.parametrize('kind',['deadline','local_cancel','bad_intent'])
def test_waiter_observes_other_stops_without_freeing_blocked_slot(tmp_path,pool,kind):
    started,release=Event(),Event();clock=[0.0]
    budget=RunBudget(timeout_seconds=1,clock=lambda:clock[0])
    def tool():started.set();assert release.wait(3);return 'late'
    value=execution(tmp_path,lambda context:pool.execute(tool,2),budget=budget)
    try:
        assert started.wait(2)
        if kind=='deadline':clock[0]=2
        elif kind=='local_cancel':value.context.cancel_event.set()
        else:
            with closing(sqlite3.connect(value.store.path)) as conn:
                conn.execute('INSERT INTO agent_run_cancellations(run_id,user_id,conversation_id) VALUES(?,?,?)',
                             (value.context.run_id,'private-synthetic-owner','chat-a'));conn.commit()
        assert value.finished.wait(.6) and not value.results and len(value.errors)==1
        error=value.errors[0]
        if kind=='deadline':assert isinstance(error,RuntimeLimit) and error.code=='RUN_DEADLINE'
        elif kind=='local_cancel':assert isinstance(error,JobCancelled)
        else:
            from agent.run_journal import RunJournalUnavailable
            assert isinstance(error,RunJournalUnavailable) and 'private-synthetic' not in str(error)
        with pytest.raises(RuntimeLimit) as capacity:pool.execute(lambda:pytest.fail('occupied slot reused'),.2)
        assert capacity.value.code=='TOOL_CAPACITY'
    finally:release.set();value.thread.join(3)


@pytest.mark.parametrize('outcome',['value','exception','timeout'])
def test_persisted_stop_at_result_boundary_wins_over_late_outcome(tmp_path,pool,outcome):
    store=DialogueStateStore(tmp_path/'task.db');context=RunContext('synthetic-a','chat-a');calls=[]
    def tool():
        calls.append(1);request_run_cancel(store.path,'synthetic-a','chat-a',context.run_id)
        if outcome=='exception':raise ValueError('private tool failure')
        if outcome=='timeout':raise TimeoutError('private native timeout')
        return 'private late result'
    with pytest.raises(JobCancelled),activate_run(context):
        bind_run_journal(store);pool.execute(tool,.5)
    assert calls==[1] and context.status=='cancelled'


@pytest.mark.parametrize('bound',[False,True])
def test_native_timeout_keeps_original_category_and_never_retries(pool,bound):
    calls=[]
    def tool():calls.append(1);raise TimeoutError('synthetic native timeout')
    def invoke():
        with pytest.raises(RuntimeLimit) as error:pool.execute(tool,.5)
        assert error.value.code=='TOOL_TIMEOUT' and error.value.may_still_run
    if bound:
        with activate_run(RunContext('synthetic-a')):invoke()
    else:invoke()
    assert calls==[1]


def test_bound_timeout_keeps_real_worker_capacity(pool):
    started,release=Event(),Event()
    def tool():started.set();assert release.wait(2);return 'late'
    try:
        with activate_run(RunContext('synthetic-a')):
            with pytest.raises(RuntimeLimit) as error:pool.execute(tool,.02)
            assert error.value.code=='TOOL_TIMEOUT' and error.value.may_still_run and started.is_set()
        with pytest.raises(RuntimeLimit) as capacity:pool.execute(lambda:pytest.fail('occupied slot reused'),.1)
        assert capacity.value.code=='TOOL_CAPACITY'
    finally:release.set()


@pytest.mark.parametrize('outcome',['value','exception'])
def test_completion_racing_with_poll_timeout_preserves_real_outcome(pool,monkeypatch,outcome):
    from concurrent.futures import TimeoutError as FutureTimeout
    class CompletedBetweenWaitAndCheck:
        reads=0
        def add_done_callback(self,callback):callback(self)
        def done(self):return True
        def result(self,timeout=None):
            self.reads+=1
            if self.reads==1:raise FutureTimeout()  # Waiter timed out, completion became visible immediately afterward.
            if outcome=='exception':raise ValueError('controlled native exception')
            return 'completed value'
    future=CompletedBetweenWaitAndCheck();submissions=[]
    def submit(*args):submissions.append(1);return future
    monkeypatch.setattr(pool._pool,'submit',submit)
    with activate_run(RunContext('synthetic-a')):
        if outcome=='exception':
            with pytest.raises(ValueError,match='controlled native exception'):pool.execute(lambda:None,1)
        else:assert pool.execute(lambda:None,1)=='completed value'
    assert submissions==[1] and future.reads==2


@pytest.mark.parametrize('duration',[0,.12])
def test_journal_pause_preserves_total_interval_under_virtual_clock(tmp_path,duration):
    from tests.test_travel_http_budget_loop14 import virtual
    context,clock,event=virtual(1);store=DialogueStateStore(tmp_path/'task.db')
    with activate_run(context):
        bind_run_journal(store);provider_pause(duration)
    assert clock[0]==pytest.approx(duration) and sum(event.waits)==pytest.approx(duration)
    assert all(0<value<=.05 for value in event.waits)


def test_journal_pause_observes_parent_deadline_without_next_retry(tmp_path):
    from tests.test_travel_http_budget_loop14 import virtual
    context,clock,event=virtual(.12);store=DialogueStateStore(tmp_path/'task.db')
    with pytest.raises(RuntimeLimit) as error,activate_run(context):
        bind_run_journal(store);provider_pause(2);pytest.fail('would start next retry')
    assert error.value.code=='RUN_DEADLINE' and sum(event.waits)==pytest.approx(.12)


def test_journal_pause_keeps_explicit_external_event(tmp_path):
    from tests.test_travel_http_budget_loop14 import virtual,VirtualEvent
    context,clock,own=virtual(1);external=VirtualEvent(clock,cancel_on_wait=True)
    with pytest.raises(JobCancelled),activate_run(context):
        bind_run_journal(DialogueStateStore(tmp_path/'task.db'));provider_pause(1,cancel_event=external)
    assert external.is_set() and own.is_set() and sum(external.waits)==.05


def test_legacy_pause_without_journal_preserves_one_wait():
    from tests.test_travel_http_budget_loop14 import virtual
    context,clock,event=virtual(1)
    with activate_run(context):provider_pause(.2)
    assert event.waits==[.2] and clock[0]==.2


def test_journal_pause_without_wait_method_uses_bounded_sleep(tmp_path,monkeypatch):
    from agent import provider_runtime
    clock=[0.0];waits=[]
    class Signal:
        stopped=False
        def is_set(self):return self.stopped
        def set(self):self.stopped=True
    def sleep(seconds):waits.append(seconds);clock[0]+=seconds
    monkeypatch.setattr(provider_runtime.time,'sleep',sleep)
    context=RunContext('synthetic-a','chat-a',cancel_event=Signal(),budget=RunBudget(clock=lambda:clock[0]))
    with activate_run(context):bind_run_journal(DialogueStateStore(tmp_path/'task.db'));provider_pause(.12)
    assert sum(waits)==.12 and all(0<value<=.05 for value in waits)


def test_real_city_entry_cancel_during_blocked_place_lookup_stops_waiter(runtime,monkeypatch,pool):
    from agent import tool_runtime
    from agent.run_context import current_run
    from agent.commands import read_command_status
    from agent.travel import journey
    monkeypatch.setattr(tool_runtime,'_tool_runtime',pool)
    original=journey.urlopen;started,release,ended,finished=Event(),Event(),Event(),Event();seen={};errors=[]
    def open(*args,**kwargs):
        context=current_run();seen.update(run_id=context.run_id,conversation_id=context.conversation_id)
        started.set()
        try:assert release.wait(3);return original(*args,**kwargs)
        finally:ended.set()
    monkeypatch.setattr(journey,'urlopen',open)
    def run():
        try:runtime.agent.chat_enhanced('synthetic-a','明天从杭州东站出发去杭州旅游1天，当天往返',command_id='c'*32)
        except BaseException as error:errors.append(error)
        finally:finished.set()
    worker=Thread(target=run,daemon=True);worker.start()
    try:
        assert started.wait(3)
        request_run_cancel(runtime.agent._dialogue_store.path,'synthetic-a',seen['conversation_id'],seen['run_id'])
        assert finished.wait(.6),'city caller still waited for place transport after cancellation'
        assert not ended.is_set() and len(errors)==1 and isinstance(errors[0],JobCancelled)
        journal=RunJournal(runtime.agent._dialogue_store)
        before=journal.get('synthetic-a',seen['conversation_id'],seen['run_id'])
        assert before['status']=='cancelled' and journal.observations('synthetic-a',seen['conversation_id'],seen['run_id'])==[]
        assert journal.public_plan('synthetic-a',seen['conversation_id'],seen['run_id']) is None
        assert read_command_status('synthetic-a','c'*32)['status']=='cancelled'
        assert not runtime.agent.short_term_memory.get_conversation_history(seen['conversation_id'])
    finally:release.set();worker.join(3);pool.shutdown(wait=True)
    assert ended.is_set() and len(runtime.model.calls)==len(runtime.provider.requests)==1
    assert journal.get('synthetic-a',seen['conversation_id'],seen['run_id'])==before
    assert journal.observations('synthetic-a',seen['conversation_id'],seen['run_id'])==[]


@pytest.fixture
def llm_pool(monkeypatch):
    import agent.llm_wait as waits
    value=waits.BoundedLLMRuntime(max_workers=1)
    monkeypatch.setattr(waits,'_runtime',value);monkeypatch.setenv('LLM_MOCK','false')
    try:yield value
    finally:value.shutdown(wait=True)


@pytest.mark.parametrize('stream',[False,True])
def test_existing_configured_model_waits_already_read_durable_intent(tmp_path,llm_pool,stream):
    import llm.client as module
    from tests.test_llm_transport_loop15 import sdk_client,response,Chunks,MESSAGES
    started,release=Event(),Event();calls=[];chunks=Chunks(['private late chunk'])
    def create(**kwargs):
        calls.append(kwargs);started.set();assert release.wait(3)
        return chunks if stream else response('private late answer')
    client=sdk_client(module.DeepSeekClient,create)
    def invoke(context):return list(client.chat_stream(MESSAGES,timeout=2,max_retries=0)) if stream else client.chat(MESSAGES,timeout=2,max_retries=0)
    value=execution(tmp_path,invoke)
    try:
        assert started.wait(2);cancel(value)
        assert value.finished.wait(.6) and not value.results
        assert len(value.errors)==1 and isinstance(value.errors[0],JobCancelled)
        assert value.context.budget.llm_streams_in_flight+value.context.budget.llm_in_flight==1
    finally:release.set();value.thread.join(3);llm_pool.shutdown(wait=True)
    assert len(calls)==1 and value.context.budget.llm_streams_in_flight+value.context.budget.llm_in_flight==0


def test_existing_configured_async_wait_reads_durable_intent(tmp_path,monkeypatch,llm_pool):
    import asyncio,httpx
    import llm.client as module
    from tests.test_llm_transport_loop15 import sdk_client,MESSAGES
    from tests.test_async_wait_loop19 import answer
    # Only asyncio's own Windows wakeup socketpair may connect; HTTP is synthetic.
    socketpair=socket.socketpair;creating=[False]
    def pair(*args,**kwargs):
        creating[0]=True
        try:return socketpair(*args,**kwargs)
        finally:creating[0]=False
    def connect(sock,address):
        assert creating[0] and address[0] in ('127.0.0.1','::1') and address[1]!=8001
        return _SOCKET_CONNECT(sock,address)
    monkeypatch.setattr(socket,'socketpair',pair);monkeypatch.setattr(socket.socket,'connect',connect)
    async def run():
        entered,release=asyncio.Event(),asyncio.Event();calls=[]
        class Client:
            def __init__(self,**kwargs):pass
            async def __aenter__(self):return self
            async def __aexit__(self,*args):pass
            async def post(self,*args,**kwargs):
                calls.append(1);entered.set();await release.wait();return answer()
        monkeypatch.setattr(httpx,'AsyncClient',Client)
        context=RunContext('synthetic-a','chat-a');store=DialogueStateStore(tmp_path/'task.db')
        async def invoke():
            with activate_run(context):
                bind_run_journal(store);return await sdk_client(module.OpenAIClient,lambda **kw:None).achat(MESSAGES)
        task=asyncio.create_task(invoke())
        try:
            await asyncio.wait_for(entered.wait(),2)
            request_run_cancel(store.path,'synthetic-a','chat-a',context.run_id)
            with pytest.raises(JobCancelled):await asyncio.wait_for(task,.6)
            assert context.status=='cancelled' and calls==[1]
        finally:
            release.set()
            if not task.done():task.cancel()
            await asyncio.gather(task,return_exceptions=True);await asyncio.sleep(0)
        assert context.budget.llm_async_in_flight==0
    asyncio.run(run())
