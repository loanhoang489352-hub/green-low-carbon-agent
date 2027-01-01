from copy import deepcopy
import pytest
from agent.core import EnhancedAgentResponse
from tests.test_chat_context_trace import agent
from tests.test_travel_energy_staged_lifecycle_20261218 import _routes
from server.routers.chat import plan_action_kwargs
from server.errors import APIError


def prepare(agent, monkeypatch, user='alice'):
    monkeypatch.setenv('TRAVEL_INTAKE_AUTO', 'false')
    base = _routes()[0]
    routes = [dict(base, type='公交+地铁', line=f'合成线路{i}', duration_min=n, score=s)
              for i, (n,s) in enumerate([(65,.6),(92,.4),(78,.5)])]
    routes.append(dict(base,type='自驾',duration_min=20,score=.99))
    def plan(uid,msg,cid,*args,**kw):
        return EnhancedAgentResponse(message='请选择',conversation_id=cid,intent='travel_planning',
            timestamp='2026-12-20',tool_result=dict(request_kind='route',travel_stage='choosing',
            origin='合成起点',destination='合成终点',routes=routes,recommended=deepcopy(routes[-1])))
    agent._handle_travel_planning=plan
    first=agent.chat_enhanced(user,'从西单到国贸怎么走',start_new=True)
    cid=first.conversation_id
    agent._handle_travel_planning=lambda *a,**k: pytest.fail('confirmation replanned')
    return cid,first.tool_result['routes'][1]['choice_id']


def test_chat_confirm_exact_and_replay(agent,monkeypatch):
    cid,key=prepare(agent,monkeypatch)
    def submit(key):
        action={'type':'travel_route_confirm','mode':'公交+地铁','choice_id':key}
        return agent.chat_enhanced('alice','确认按「公交+地铁」方案出发',cid, command_id='d'*32,
            **plan_action_kwargs(dict(conversation_id=cid,plan_action=action)))
    out=submit(key)
    assert out.tool_result and out.tool_result['travel_stage']=='confirmed',out.message
    assert out.tool_result['recommended']['duration_min']==92
    assert out.tool_result['confirmed_choice_id']==key
    assert out.personalization_info['travel_harness']['gates_passed']
    assert submit(key).message==out.message


@pytest.mark.parametrize('extra',[{}, {'choice_id':'0'*32}])
def test_no_guess_or_old_card(agent,monkeypatch,extra):
    cid,key=prepare(agent,monkeypatch)
    out=agent.chat_enhanced('alice','确认按「公交+地铁」方案出发',cid,
        plan_action=dict(type='travel_route_confirm',mode='公交+地铁',**extra))
    assert not out.tool_result
    assert '无法唯一' in out.message
    assert agent._dialogue_store.load_for_update('alice',cid)['travel_route_pending']


def test_reject_untrusted_choice():
    with pytest.raises(APIError):
        plan_action_kwargs(dict(conversation_id='a',plan_action=dict(type='travel_route_confirm',choice_id='../bad')))

from tests.test_agent_stage_tasks_loop11 import runtime
from tests.test_itinerary_time_bound_loop43 import new_turn_call


def test_stream_confirm_same_named_third_candidate(runtime,monkeypatch):
    import json
    cid,_=prepare(runtime.agent,monkeypatch,'synthetic-a')
    state=runtime.agent._dialogue_store.load_for_update('synthetic-a',cid)
    key=state['travel_route_pending']['tool_result']['routes'][2]['choice_id']
    _,host=new_turn_call(runtime,'/api/chat/stream-trace',dict(message='确认按「公交+地铁 · 方案3」方案出发',
        conversation_id=cid,command_id='b'*32,plan_action=dict(type='travel_route_confirm',mode='公交+地铁',choice_id=key)),monkeypatch)
    stream=host.wfile.getvalue().decode()
    assert 'event: error' not in stream
    out=json.loads(stream.split('event: done\ndata: ',1)[1].split('\n\n',1)[0])
    assert out['tool_result']['recommended']['duration_min']==78
    assert out['tool_result']['confirmed_choice_id']==key
    assert out['personalization']['travel_harness']['gates_passed']
    assert 'travel_route_pending' not in runtime.agent._dialogue_store.load_for_update('synthetic-a',cid)


def test_natural_confirmation(agent,monkeypatch):
    cid,_=prepare(agent,monkeypatch)
    out=agent.chat_enhanced('alice','就选自驾',cid)
    assert out.tool_result['confirmed_route']=='自驾'

from tests.test_memory_session_link_20261219 import app


def test_persistent_stream_confirmation(agent,app,monkeypatch):
    from server import stream_runs
    import sqlite3,threading
    uid='synthetic-user'
    cid,key=prepare(agent,monkeypatch,uid)
    from server import conversation_archive
    with sqlite3.connect(conversation_archive.archive_path()) as conn:
        conn.execute('insert into conversation_meta values(?,?)',(cid,uid))
    app.start(dict(message='确认按「公交+地铁 · 方案2」方案出发',conversation_id=cid,
        command_id='f'*32,plan_action=dict(type='travel_route_confirm',mode='公交+地铁',choice_id=key)))
    sid=app.out[-1]['stream_id']
    stream_runs.execute_run(sid,uid,app.started[-1],agent,threading.Event(),store=app.store)
    row=app.store.get_run(sid)
    assert row['status']=='done'
    assert row['result']['tool_result']['confirmed_choice_id']==key
    assert row['result']['tool_result']['recommended']['duration_min']==92
