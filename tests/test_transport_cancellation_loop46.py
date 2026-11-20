"""Cancellation classification shared by the working tree and legacy release."""
import asyncio
import io
import json
import os
from pathlib import Path
from threading import Event
from threading import Thread
from types import SimpleNamespace

import pytest

from server.chat_jobs import ChatJobStore
from server.errors import APIError
from agent.trace import JobCancelled
from tests.test_chat_polling import routes,Handler,call


@pytest.fixture(autouse=True)
def source_scope():
    import server.chat_jobs
    import server.routers.chat
    expected=Path(os.environ.get('LOOP46_EXPECTED_ROOT',Path(__file__).resolve().parents[1])).resolve()
    assert Path(server.chat_jobs.__file__).resolve()==expected/'src/server/chat_jobs.py'
    assert Path(server.routers.chat.__file__).resolve()==expected/'src/server/routers/chat.py'


def cancellation(kind):
    return (asyncio.CancelledError if kind=='native' else JobCancelled)('synthetic-private-cancellation')


def test_native_cancelled_job_is_cancelled_and_audited_499():
    store=ChatJobStore(max_running=1);done=Event();audits=[]
    def work(emit):raise asyncio.CancelledError('synthetic-private-cancellation')
    def audit(job,status):audits.append(status);done.set()
    try:
        job=store.start('synthetic-a',work,audit=audit)
        assert done.wait(3)
        result=store.poll('synthetic-a',job)
        assert result['status']=='cancelled' and result['result'] is None
        assert result['error'] is None and audits==[499]
    finally:store.shutdown(wait=True)


def test_native_cancelled_json_is_a_structured_conflict(routes):
    registry,store,_=routes
    def turn(*args,**kwargs):raise asyncio.CancelledError('synthetic-private-cancellation')
    handler=Handler(user='synthetic-a',agent=SimpleNamespace(chat_enhanced=turn))
    try:call(registry,handler,'POST','/api/chat/enhanced',{'message':'synthetic','start_new':True})
    except BaseException as error:
        assert isinstance(error,APIError),'native cancellation escaped the HTTP boundary'
        assert error.status==409 and error.extra.get('reason_code')=='COMMAND_CANCELLED'
        assert 'synthetic-private' not in str(error)
    else:raise AssertionError('cancelled JSON returned a successful response')


@pytest.mark.parametrize('kind',['native','existing'])
def test_cancellation_does_not_release_capacity_during_actual_worker_cleanup(kind):
    store=ChatJobStore(max_running=1);cleaning=Event();release=Event();done=Event();audits=[]
    def work(emit):
        try:raise cancellation(kind)
        finally:cleaning.set();assert release.wait(5)
    def audit(job,status):audits.append(status);done.set()
    try:
        job=store.start('synthetic-a',work,audit=audit);assert cleaning.wait(3)
        assert store.poll('synthetic-a',job)['status']=='running'
        with pytest.raises(APIError) as same:store.start('synthetic-a',lambda emit:{})
        assert same.value.status==409
        with pytest.raises(APIError) as other:store.start('synthetic-b',lambda emit:{})
        assert other.value.status==429
        release.set();assert done.wait(3)
        result=store.poll('synthetic-a',job)
        assert result['status']=='cancelled' and result['result'] is None and audits==[499]
        next_done=Event()
        next_job=store.start('synthetic-a',lambda emit:{'message':'synthetic-next'},audit=lambda *args:next_done.set())
        assert next_done.wait(3) and store.poll('synthetic-a',next_job)['status']=='done'
    finally:release.set();store.shutdown(wait=True)


@pytest.mark.parametrize('kind',['native','existing'])
@pytest.mark.parametrize('path',['/api/chat','/api/chat/enhanced'])
def test_json_cancellation_clears_identity_and_inline_slot(kind,path,routes):
    from llm.client import _current_user_ctx
    registry,store,_=routes
    def turn(*args,**kwargs):raise cancellation(kind)
    agent=SimpleNamespace(chat=turn,chat_enhanced=turn)
    with pytest.raises(APIError) as error:
        call(registry,Handler(user='synthetic-a',agent=agent),'POST',path,{'message':'synthetic','start_new':True})
    assert error.value.status==409 and error.value.extra['reason_code']=='COMMAND_CANCELLED'
    assert 'synthetic-private' not in json.dumps(error.value.to_dict())
    assert _current_user_ctx.get() is None
    with store.inline_turn('synthetic-a'):pass


class StreamHandler(Handler):
    def __init__(self,**kwargs):
        super().__init__(**kwargs);self.wfile=io.BytesIO();self.statuses=[];self.sent_headers=[]
    def send_response(self,status):self.statuses.append(status)
    def send_header(self,key,value):self.sent_headers.append((key,value))
    def end_headers(self):pass


@pytest.mark.parametrize('kind',['native','existing'])
@pytest.mark.parametrize('path',['/api/chat/stream','/api/chat/stream-trace'])
def test_sse_cancellation_is_one_cancelled_event_without_error_or_done(kind,path,routes):
    from llm.client import _current_user_ctx
    registry,store,_=routes
    executed=[]
    def turn(*args,**kwargs):
        executed.append(1)
        raise cancellation(kind)
    handler=StreamHandler(user='synthetic-a',agent=SimpleNamespace(chat_enhanced=turn))
    handler._stream_agent=SimpleNamespace(chat_stream=turn)
    if path == '/api/chat/stream':
        with pytest.raises(APIError) as error:
            call(registry,handler,'POST',path,{'message':'synthetic','start_new':True})
        assert error.value.status==503 and error.value.extra['reason_code']=='EXECUTION_PROTOCOL_NOT_READY'
        assert handler.statuses==[] and handler.sent_headers==[] and handler.wfile.getvalue()==b'' and executed==[]
        assert _current_user_ctx.get() is None
        with store.inline_turn('synthetic-a'):pass
        return
    call(registry,handler,'POST',path,{'message':'synthetic','start_new':True})
    wire=handler.wfile.getvalue().decode('utf-8')
    assert handler.statuses==[200] and wire.count('event: cancelled\ndata: {}\n\n')==1
    assert not any('event: '+name in wire for name in ('error','done'))
    assert wire.count('event: end\ndata: {}\n\n')==(1 if path.endswith('stream-trace') else 0)
    assert 'synthetic-private' not in wire and _current_user_ctx.get() is None
    with store.inline_turn('synthetic-a'):pass


@pytest.mark.parametrize('kind',['ordinary','false_name','keyboard','system'])
def test_non_cancellation_errors_keep_failed_classification_and_original_escape(kind):
    errors={'ordinary':ValueError('synthetic-private-value'),
            'false_name':type('CancelledError',(Exception,),{})('synthetic-private-value'),
            'keyboard':KeyboardInterrupt('synthetic-private-value'),'system':SystemExit('synthetic-private-value')}
    error=errors[kind];escaped=[];threads=[];finished=Event();audits=[]
    class CapturingPool:
        def submit(self,fn):
            def worker():
                try:fn()
                except BaseException as caught:escaped.append(caught)
                finally:finished.set()
            thread=Thread(target=worker);threads.append(thread);thread.start()
        def shutdown(self,wait=True):
            if wait:
                for thread in threads:thread.join(5);assert not thread.is_alive()
    store=ChatJobStore(max_running=1);store._executor.shutdown(wait=True);store._executor=CapturingPool()
    def work(emit):raise error
    try:
        job=store.start('synthetic-a',work,audit=lambda job,status:audits.append(status));assert finished.wait(3)
        result=store.poll('synthetic-a',job)
        assert result['status']=='failed' and result['error']['code']=='INTERNAL' and result['result'] is None
        assert audits==[500] and 'synthetic-private' not in json.dumps(result['error'])
        assert escaped==([error] if kind in ('keyboard','system') else [])
    finally:store.shutdown(wait=True)
