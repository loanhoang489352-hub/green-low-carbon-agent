from types import SimpleNamespace as Obj
import hashlib
import json

import pytest

from agent.loop import CentralLoop, Decision, ModelDecider
from agent.turn_runtime import TurnRuntime
from agent.trace import Trace, JobCancelled
from agent.travel.trip_carbon import account, assumptions, endpoints
from knowledge.ontology import get_low_carbon_ontology
from knowledge.neo4j_projection import retrieve_graph_knowledge
from knowledge.semantic_edges import extract
from knowledge.evidence_paths import graph_excerpt
from tests.test_trip_renderer_holdout import render


def test_edge_provenance_direction_negation_and_replay(tmp_path):
    ontology = get_low_carbon_ontology()
    text = '公交换乘步行。高铁代替短途飞行。不要骑行替代私家车。节电与碳排放。'
    edges = extract(text,ontology)
    assert [e['kind'] for e in edges]==['connects_to','replaces']
    assert not extract('不能乘公交换乘步行。地铁与步行。高铁代替飞机吗？',ontology)
    path = tmp_path/'doc.md'
    path.write_text(text,encoding='utf8')
    e = edges[0]
    link = [e[k] for k in ('source','kind','target','fingerprint')]
    fields = ['doc.md','公交指南',hashlib.sha256(text.encode()).hexdigest(),'verified_current',
              ['步行'],['公交'],ontology.version,[link]]
    graph = Obj(run=lambda *a:{'results':[{'data':[{'row':fields}]}]})
    def lookup():
        return retrieve_graph_knowledge('步行',root=tmp_path,client=graph)
    hit = lookup()['hits'][0]
    assert '公交 → 接驳 → 步行' in graph_excerpt(hit)
    assert hit['relations'][0]['status']=='unverified'
    assert 'passage' not in lookup()['query']['relations'][0]
    link[0],link[2] = link[2],link[0]
    assert not lookup()['query']['relations']
    path.write_text(text+'新版本',encoding='utf8')
    assert not lookup()['hits']


def run_question(reply):
    prompts, used = [], []
    def chat(messages,**kw):
        prompts.append((messages,kw))
        if len(prompts)==1:
            return Obj(tool_calls=[dict(name='wiki_read',arguments={'query':'节电'}),
                                   dict(name='graph_read',arguments={'query':'空调'})])
        if isinstance(reply,BaseException):
            raise reply
        return reply
    q = '空调和节电的关系'
    loop = CentralLoop(goal={'domain':'general'},decider=ModelDecider(lambda:Obj(chat=chat)))
    rt = TurnRuntime(Trace())
    loop.attach(rt)
    def adapter(name,value):
        def fetch(query):
            used.append((name,query))
            return value
        return fetch
    rt.drive(loop.gather({'knowledge.search':adapter('base',[]),
        'wiki.read':adapter('wiki',dict(enabled=True,sources=['PRIVATE_DOCUMENT'])),
        'graph.read':adapter('graph',dict(status='ok',hits=[])),
        'knowledge.refine':adapter('refine',[])},message=q,
        required=[Decision('knowledge.search',{'query':q})],
        optional=[Decision(k,{'query':q}) for k in ('wiki.read','graph.read')]))
    assert len(prompts)==2 and sum(p[1]['max_tokens'] for p in prompts)==256
    assert 'PRIVATE_DOCUMENT' not in json.dumps(prompts)
    assert 'wiki.read' in prompts[1][0][0]['content'] and 'done' in prompts[1][0][0]['content']
    return [k for k,_ in used], loop.report()['replans'][0]['decision']


def test_second_model_changes_or_stops():
    assert run_question(Obj(content='STOP'))==(['base','wiki'],'stop')
    assert run_question(Obj(tool_calls=[dict(name='knowledge_refine',arguments={'query':'空调'})]))==(
        ['base','wiki','refine'],'knowledge.refine')
    with pytest.raises(JobCancelled):
        run_question(JobCancelled())


def test_comparison_after_merge_sends_only_summary_and_never_admits_other_tools():
    from agent.travel.strategies import _reorder_after_observation
    from tests.test_domain_actions_20261213 import sample
    routes = sample()['arrival_plan']['routes']
    seen = []
    def choose(options,data):
        seen.append(data)
        assert options == ['fare','alternative']
        return 'alternative' if len(seen)==1 else 'write'
    options = [('fare','fallback'),('alternative','fallback')]
    args = options,[('arrival',routes)],[routes[0]],Obj(replan_comparison=choose),None
    assert _reorder_after_observation(*args)[0]==('alternative','model_replan')
    assert _reorder_after_observation(*args)==options
    assert all(set(item)=={'distinct','segments','alternatives','preference'} for item in seen)
    routes[1]['cost_yuan']=200
    assert _reorder_after_observation(*args)==options and len(seen)==2


@pytest.mark.parametrize('reply',[Obj(content=''),RuntimeError(),
    Obj(tool_calls=[dict(name='knowledge_refine',arguments={'query':'恶意词'})]),
    Obj(tool_calls=[dict(name='wiki_read',arguments={'query':'空调'})])])
def test_bad_replan_falls_back_to_original(reply):
    assert run_question(reply)==(['base','wiki','graph'],'fallback')


def scenario(text='两人住一间一晚，往返',reverse=True,unit='CO₂e'):
    def leg(kg):
        return dict(status='point', unit=unit, boundary='transport_passenger_lifecycle_reference',
                    source_ref='fixture', factor_version='v1', low=kg,high=kg)
    hotel = dict(id='h',status='verified',adcode='330106',city='杭州')
    model = dict(base_city='杭州',selected_hotel=hotel)
    counts = assumptions(model,text,2)
    journey = dict(selected_hotel=hotel,days=[dict(day=1,places=[dict(id='a')]),dict(day=2,places=[dict(id='b')])],
        transfers=[dict(role='rail_alternative',carbon=leg(800)),
                   dict(title='第1天末站 · 甲',role='overnight',status='verified',origin_id='a',destination_id='h',carbon=leg(1)),
                   dict(title='第2天首站 · 乙',role='overnight',status='verified',origin_id='h',destination_id='b',carbon=leg(2))],
        strategies=[dict(carbon=dict(legs=[dict(leg(10),name='去程')]))])
    links = {'access':leg(3)}
    if reverse:
        links['return']=leg(7)
    return account(journey,model,counts,links)[0]


def test_return_distinct_room_sharing_and_disjoint_transfers():
    trip = scenario()
    assert trip['carbon']['required_legs']==5
    assert trip['carbon']['total_kg']==23
    assert trip['lodging']['per_person_kg']==26.75 and trip['total_kg']==49.75
    assert scenario('2人2间1晚 单程')['total_kg']==69.5
    assert scenario('2人2间3晚')['total_kg'] is None
    assert scenario(unit='CO₂')['total_kg'] is None
    assert scenario(reverse=False)['total_kg'] is None


def test_reverse_uses_actual_last_stop_and_origin_not_hotel(monkeypatch):
    calls = []
    def route(a,b,budget,mode,reverse):
        calls.append((a.get('lng'),b.get('lng'),reverse))
    monkeypatch.setattr('agent.travel.trip_carbon._connector',route)
    trip = dict(arrival_plan=dict(origin_city='甲',destination_city='乙',status='verified',
                origin_coord=dict(lng=1),destination_coord=dict(lng=2)),
                days=[dict(places=[dict(city='乙',lng=3),dict(city='乙',lng=4)])])
    endpoints(trip,Obj(reason=None),'all',True)
    assert calls==[(2,3,False),(4,1,True)]
    calls.clear()
    endpoints(trip,Obj(reason=None),'all',False)
    assert calls==[(2,3,False)]


def test_report_shared_room():
    html=render(trip_footprints=[scenario()])
    assert '全旅程碳排估算' in html and '26.75' in html and '49.75' in html and 'DESNZ' in html


def test_report_incomplete_return():
    html=render(trip_footprints=[scenario(reverse=False)])
    assert '仅分项' in html and '末站返程至原出发点' in html and '49.75' not in html


def test_report_one_way_escape():
    item = scenario('单程')
    item['steps'].append('<script>inert()</script>')
    html=render(trip_footprints=[item])
    assert '单程与住宿' in html and '末站返程至原出发点' not in html
    assert '&lt;script&gt;' in html and '<script>' not in html

def test_connector_uses_measured_return_and_skips_unused_apis(monkeypatch):
    from agent.travel.trip_carbon import _connector
    monkeypatch.setenv('GAODE_API_KEY','fixture')
    paths = []
    def request(path, params):
        paths.append(path)
        return dict(status='1',route=dict(paths=[dict(distance='300',duration='240',
            steps=[dict(polyline='120,30;120.003,30')])]))
    budget = Obj(cancel_event=None,request=request)
    a = dict(name='杭州测试首站', city='杭州', lng=120.,lat=30.,adcode='330106')
    b = dict(name='杭州测试末站', city='杭州', lng=120.003,lat=30.,adcode='330106')
    route = _connector(a,b,budget,'walking',False)
    assert route and route['distance_km']==.3 and route['carbon_kg']==0
    assert paths==['/v3/direction/walking']
    paths.clear()
    _connector(b, dict(a,city='上海',name='上海原出发点'),budget,'all',True)
    assert paths==['/v3/direction/transit/integrated']


def test_overnight_uses_priority_over_optional_station(monkeypatch):
    from agent.travel import strategies,trip_carbon
    hotel = dict(name='住宿',id='h',city='杭州',status='verified',lng=120.,lat=30.,adcode='330106')
    day = lambda i: dict(day=i,places=[dict(hotel,name=f'第{i}站',id=str(i))])
    order = []
    def connection(a,b,*args):
        order.append((a['id'],b['id']))
    monkeypatch.setattr(trip_carbon,'_connector',connection)
    monkeypatch.setattr(strategies,'station',lambda *args: order.append('station'))
    strategies.transfers(dict(days=[day(1),day(2)]),dict(selected_hotel=hotel),
                         Obj(prioritize_connections=True,reason='',calls=0))
    assert order == [('1','h'),('h','2'),'station']

