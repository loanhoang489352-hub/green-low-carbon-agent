"""Synthetic reproductions of the observed route/location/topic incident."""
from dataclasses import replace
import json
from types import SimpleNamespace
from contextlib import closing
from copy import deepcopy
from pathlib import Path
import socket,sqlite3,time
from urllib.parse import unquote,urlsplit
from urllib.request import url2pathname
from threading import Thread

_SOCKET_CONNECT=socket.socket.connect
_CREATE_CONNECTION=socket.create_connection

import pytest

from agent.intent import IntentRecognizer
from agent.routing.demand import Demand,advance_state
from agent.routing.router import Router
from agent.routing.patterns import is_green_knowledge_query
from agent.travel.request import parse_travel_request
from tests.test_experience_chat_entry_20261028 import chat


@pytest.fixture(autouse=True)
def isolated(tmp_path,monkeypatch):
    original=sqlite3.connect
    def connect(database,*args,**kwargs):
        value=str(database)
        if value.startswith('file:'):value=url2pathname(unquote(urlsplit(value).path))
        assert Path(value).resolve().is_relative_to(tmp_path.resolve()),'test database escaped isolation'
        return original(database,*args,**kwargs)
    monkeypatch.setattr(sqlite3,'connect',connect)
    def deny(*a,**kw):pytest.fail('unexpected network')
    monkeypatch.setattr(socket,'create_connection',deny);monkeypatch.setattr(socket.socket,'connect',deny)
    from agent.cache import query_cache
    from memory import codex_memory, cognitive_memory
    monkeypatch.setattr(cognitive_memory, '_DEFAULT_HUB', None)
    # A service cached from another test would fail the SQLite guard, and
    # correctly hide all history. Keep withdrawals enabled in the isolated DB.
    monkeypatch.setattr(codex_memory, '_DEFAULT_CODEX_MEMORY', None)
    monkeypatch.setattr(query_cache,'DATA_DIR',tmp_path);monkeypatch.setattr(query_cache,'_cache_instance',None)


@pytest.fixture
def entry(chat,monkeypatch):
    from agent.tools.extended import TravelPlanningTool
    agent,_=chat;calls=[]
    agent.rag_enabled=False;agent.rag_engine=None
    def route(self,origin,destination,api_key,**kwargs):
        calls.append({'origin':origin,'destination':destination,**deepcopy(kwargs)})
        return {'origin':origin,'destination':destination,'origin_coord':{'lng':116.37,'lat':39.91},
            'destination_coord':{'lng':116.46,'lat':39.91},
            'routes':[{'type':'地铁','line':'合成地铁','distance_km':8.,'duration_min':24.,'cost_yuan':None,
                'carbon_kg':None,'geometry_segments':['116.37,39.91;116.38,39.91'],'steps':['合成走法']} ]}
    monkeypatch.setattr(TravelPlanningTool,'_gaode_route',route)
    monkeypatch.setattr(TravelPlanningTool,'_fetch_weather_at',lambda *a:{'description':'合成晴天','temp_c':20})
    return SimpleNamespace(agent=agent,calls=calls)


def gps():
    return {'city':'北京','source':'browser','lat':39.91,'lng':116.37,'coordinate_system':'gcj02',
            'accuracy_m':100,'acquired_at':time.time()*1000}


class WrongOldRouteModel:
    def __init__(self):self.calls=[]
    def chat(self,*args,**kwargs):
        self.calls.append((args,kwargs))
        return SimpleNamespace(content=json.dumps({'domain':'travel','act':'clarify','relation':'continue',
            'question':'请补充旧路线出发地。'}),error=None)


def test_destination_only_direct_request_has_a_destination():
    value=parse_travel_request('我要去国家图书馆')
    assert value.kind=='route' and value.destination=='国家图书馆' and value.origin is None


def test_missing_origin_has_one_execution_default_without_mutating_parsed_input():
    import agent.travel.request as module
    value=parse_travel_request('去国家图书馆怎么走')
    effective=module.route_with_default_origin(value)
    assert effective.origin=='当前位置' and effective.origin_kind=='current'
    assert value.origin is None and effective.destination=='国家图书馆'


def test_location_question_does_not_call_demand_model_or_resume_old_route():
    model=WrongOldRouteModel();router=Router(IntentRecognizer(),model=model)
    value=router.understand('我现在在哪里',{'active_domain':'travel','recent':[{'role':'assistant','content':'请补充出发地。'}]})
    assert value.intent=='location_query' and value.domain=='general' and not model.calls


def test_local_policy_question_is_knowledge_not_old_route():
    assert is_green_knowledge_query('本地的最新环保政策')
    model=WrongOldRouteModel();router=Router(IntentRecognizer(),model=model)
    value=router.understand('本地的最新环保政策',{'active_domain':'travel'})
    assert value.domain=='general' and value.intent=='knowledge_query' and not model.calls


def test_policy_affirmation_belongs_to_latest_offer_and_keeps_old_task_paused():
    state={'active_domain':'travel','expected_slot':'origin','task_envelopes':{
        'travel':{'status':'active','task_id':'synthetic-task','version':1,'domain':'travel','goal':'从西单到国贸怎么走'}}}
    state=advance_state(state,Demand(domain='general',act='explain',intent='knowledge_query',
        relation='interrupt',message='本地的最新环保政策'),'本地的最新环保政策')
    state['recent'].append({'role':'assistant','content':'现有政策时效未核验。需要我说明如何查询官方报名流程吗？'})
    model=WrongOldRouteModel();value=Router(IntentRecognizer(),model=model).understand('需要',state)
    assert value.domain=='general' and value.intent=='knowledge_query' and not model.calls
    assert not state['active_domain'] and state['expected_slot'] is None
    assert state['task_envelopes']['travel']['status']=='paused'


@pytest.mark.parametrize('text,destination',[
    ('我想去国家图书馆','国家图书馆'),('我准备去国家图书馆','国家图书馆'),
    ('去国家图书馆','国家图书馆'),('我要去国家图书馆，坐公交','国家图书馆'),
    ('明天去国家图书馆怎么走','国家图书馆'),('从西单到国贸怎么走','国贸')])
def test_direct_endpoint_variants(text,destination):
    request=parse_travel_request(text)
    assert request.kind=='route' and request.destination==destination
    if text.startswith('我要'):assert request.origin is None


@pytest.mark.parametrize('text',['我现在在哪里','我当前位置在哪里','我在哪','我的位置','where am i'])
def test_location_synonyms_never_enter_old_route(text):
    model=WrongOldRouteModel();value=Router(IntentRecognizer(),model=model).understand(text,{'active_domain':'travel'})
    assert value.intent=='location_query' and not model.calls


@pytest.mark.parametrize('text',['本地的最新环保政策','北京绿色出行补贴有哪些','想了解碳普惠政策',
    '介绍绿色出行的好处','公交和自驾哪个更环保，为什么'])
def test_knowledge_variants_do_not_plan(text):
    model=WrongOldRouteModel();value=Router(IntentRecognizer(),model=model).understand(text,{'active_domain':'travel'})
    assert value.intent=='knowledge_query' and value.domain=='general' and not model.calls


@pytest.mark.parametrize('text',['我要去国家图书馆','去国家图书馆怎么走'])
def test_real_entry_uses_this_turn_gps_without_asking_for_origin(entry,text):
    result=entry.agent.chat_enhanced('synthetic-a',text,start_new=True,user_location=gps())
    assert result.tool_result['routes'] and result.tool_result['origin']=='当前位置'
    assert len(entry.calls)==1 and entry.calls[0]['origin']=='当前位置'
    assert '请补充' not in result.message and '需要知道 **出发地**' not in result.message
    task=entry.agent._dialogue_store.load('synthetic-a',result.conversation_id)['task_envelopes']['travel']
    assert task['request_state']['destination']=='国家图书馆' and not task['request_state']['origin']
    assert 'lat' not in json.dumps(task) and 'lng' not in json.dumps(task)


@pytest.mark.parametrize('change',[{}, {'source':'ip'},{'coordinate_system':'wgs84','source':'unknown'},
    {'acquired_at':0},{'accuracy_m':2000},{'lat':999}])
def test_missing_or_unusable_location_never_queries_route_provider(entry,change):
    location={} if not change else {**gps(),**change}
    result=entry.agent.chat_enhanced('synthetic-a','我要去国家图书馆',start_new=True,user_location=location)
    assert not entry.calls and not result.tool_result['routes']
    assert result.tool_result['provider_code']=='PRECISE_LOCATION_REQUIRED'
    assert '定位' in result.message


def test_explicit_origin_and_home_are_never_overwritten_by_gps(entry):
    first=entry.agent.chat_enhanced('synthetic-a','从西单到国贸怎么走',start_new=True,user_location=gps())
    assert first.tool_result['origin']=='西单' and entry.calls[-1]['origin']=='西单'
    before=len(entry.calls)
    home=entry.agent.chat_enhanced('synthetic-a','从家到国贸怎么走',start_new=True,user_location=gps())
    assert len(entry.calls)==before and '家' in home.message and not home.tool_result['routes']


def test_destination_and_mode_edits_keep_explicit_origin_and_new_session_does_not(entry):
    first=entry.agent.chat_enhanced('synthetic-a','从西单到国贸怎么走',start_new=True,user_location=gps())
    changed=entry.agent.chat_enhanced('synthetic-a','改去国家图书馆',first.conversation_id,user_location=gps())
    assert changed.tool_result['origin']=='西单' and changed.tool_result['destination']=='国家图书馆'
    mode=entry.agent.chat_enhanced('synthetic-a','只坐公交',first.conversation_id,user_location=gps())
    assert mode.tool_result['origin']=='西单' and mode.tool_result['destination']=='国家图书馆'
    fresh=entry.agent.chat_enhanced('synthetic-a','我要去国家图书馆',start_new=True,user_location=gps())
    assert fresh.conversation_id!=first.conversation_id and fresh.tool_result['origin']=='当前位置'


def test_real_location_then_route_then_policy_confirmation_and_resume(entry,monkeypatch):
    agent=entry.agent;geo=gps()
    located=agent.chat_enhanced('synthetic-a','我现在在哪里',start_new=True,user_location=geo)
    assert located.intent=='location_query' and '浏览器' in located.message and not entry.calls
    route=agent.chat_enhanced('synthetic-a','我要去国家图书馆',located.conversation_id,user_location=geo)
    assert route.tool_result['routes'] and len(entry.calls)==1
    captured=[]
    def answer(message,context,intent,*args,**kwargs):
        captured.append((message,context,intent))
        return {'message':'当前政策时效未核验。需要我说明如何查询官方报名流程吗？' if message!='需要'
            else '先在官方平台核对项目名称、服务地区及当前报名条件；尚未核验最新入口。','suggestions':[]}
    monkeypatch.setattr(agent,'_generate_personalized_response',answer)
    policy=agent.chat_enhanced('synthetic-a','本地的最新环保政策',route.conversation_id,user_location=geo)
    follow=agent.chat_enhanced('synthetic-a','需要',route.conversation_id,user_location=geo)
    assert policy.intent==follow.intent=='knowledge_query' and len(entry.calls)==1
    assert captured[-1][0]=='需要' and captured[-1][1].task_context is None
    assert '知识回答' in captured[-1][1].application_instructions and '官方证据' in captured[-1][1].application_instructions
    from llm import build_chat_prompt
    prompt=build_chat_prompt(user_message='需要',conversation_history=captured[-1][1].conversation_history,
        user_profile={},application_instructions=captured[-1][1].application_instructions)
    assert any(item['role']=='system' and '不要编造注册入口' in item['content'] for item in prompt)
    assert any('报名流程' in item['content'] for item in captured[-1][1].conversation_history)
    assert '路线' not in follow.message and '出发地' not in follow.message
    state=agent._dialogue_store.load('synthetic-a',route.conversation_id)
    assert state['active_domain']=='' and state['task_envelopes']['travel']['status']=='paused'
    resumed=agent.chat_enhanced('synthetic-a','继续出行',route.conversation_id,user_location=geo)
    assert resumed.tool_result['destination']=='国家图书馆' and len(entry.calls)==2


def test_short_confirmation_without_concrete_offer_only_clarifies_current_knowledge():
    state={'active_domain':'travel','last_decision':{'domain':'general','act':'explain','intent':'knowledge_query'},
           'recent':[{'role':'assistant','content':'政策资料尚未核验。'}]}
    model=WrongOldRouteModel();value=Router(IntentRecognizer(),model=model).understand('需要',state)
    assert value.domain=='general' and value.act=='clarify' and not model.calls


def test_default_origin_resolves_each_turn_location_without_persisting_old_coordinates(entry):
    first=entry.agent.chat_enhanced('synthetic-a','我要去国家图书馆',start_new=True,user_location=gps())
    later={**gps(),'lat':39.92,'lng':116.38}
    second=entry.agent.chat_enhanced('synthetic-a','改去国贸',first.conversation_id,user_location=later)
    assert second.tool_result['origin']=='当前位置' and second.tool_result['destination']=='国贸'
    assert entry.calls[-1]['user_location']['lat']==39.92 and entry.calls[-1]['user_location']['lng']==116.38
    task=entry.agent._dialogue_store.load('synthetic-a',first.conversation_id)['task_envelopes']['travel']
    assert not task['request_state']['origin'] and '39.92' not in json.dumps(task)


def test_original_http_polling_real_session_carries_gps_to_destination_only_route(entry,tmp_path,monkeypatch):
    from http.client import HTTPConnection
    from http.server import ThreadingHTTPServer
    from auth import account_manager
    from server import app,chat_jobs
    from server.router import RouterRegistry
    from server.routers.chat import register_chat_routes
    import llm.user_keys
    monkeypatch.setattr(account_manager,'DB_PATH',str(tmp_path/'accounts.db'))
    monkeypatch.setattr(account_manager.AccountManager,'_initialized',False)
    monkeypatch.setattr(llm.user_keys,'ACCOUNTS_DB',tmp_path/'accounts.db')
    monkeypatch.setenv('REGISTRATION_OPEN','true');monkeypatch.delenv('INVITE_CODE',raising=False)
    manager=account_manager.AccountManager();registered=manager.register('synthetic_route_a','synthetic-pass-123')
    assert registered['success'] and manager.link_user_profile(registered['account_id'],'synthetic-a')
    token=manager.login('synthetic_route_a','synthetic-pass-123')['session_id']
    registry=RouterRegistry();register_chat_routes(registry);monkeypatch.setattr(app,'get_registry',lambda:registry)
    for key,value in {'AUTH_ENABLED':'true','PUBLIC_GATEWAY':'true','PUBLIC_CHAT_TRANSPORT':'polling','RATE_LIMIT_ENABLED':'false'}.items():monkeypatch.setenv(key,value)
    jobs=chat_jobs.ChatJobStore(max_running=1);monkeypatch.setattr(chat_jobs,'get_chat_job_store',lambda:jobs)
    class Handler(app.create_handler()):
        _auth_account_mgr=manager
        @property
        def agent(self):return entry.agent
        def log_message(self,*args):pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    def local(sock,address):
        assert address==('127.0.0.1',server.server_port),'network escaped temporary test port'
        return _SOCKET_CONNECT(sock,address)
    monkeypatch.setattr(socket.socket,'connect',local);monkeypatch.setattr(socket,'create_connection',_CREATE_CONNECTION)
    thread=Thread(target=server.serve_forever,daemon=True);thread.start()
    def request(path,body=None,auth=token):
        conn=HTTPConnection('127.0.0.1',server.server_port,timeout=5)
        try:
            headers={'Content-Type':'application/json'}
            if auth:headers['Authorization']='Bearer '+auth
            conn.request('POST' if body is not None else 'GET',path,body=json.dumps(body) if body is not None else None,headers=headers)
            response=conn.getresponse();return response.status,json.loads(response.read())
        finally:conn.close()
    try:
        body={'message':'我要去国家图书馆','start_new':True,'location':gps()}
        assert request('/api/chat/jobs',body,auth=None)[0]==401
        code,value=request('/api/chat/jobs',body);assert code==202
        path='/api/chat/jobs/'+value['job_id'];deadline=time.monotonic()+6
        while True:
            code,value=request(path);assert code==200
            if value['status'] not in ('running','queued'):break
            assert time.monotonic()<deadline;time.sleep(.01)
        assert value['status']=='done',value
        assert value['result']['tool_result']['origin']=='当前位置'
        assert value['result']['tool_result']['destination']=='国家图书馆'
        assert len(entry.calls)==1 and entry.calls[0]['user_location']['source']=='browser'
    finally:server.shutdown();server.server_close();thread.join(3);jobs.shutdown(wait=True)
