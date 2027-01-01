"""Full enhanced turn, public provider parser and reopened history snapshots."""
from copy import deepcopy
import json
import threading
import urllib.parse

import pytest

from tests.test_experience_chat_entry_20261028 import chat
from memory.short_term import ShortTermMemory
from agent.trace import JobCancelled


class JsonBody:
    def __init__(self, value):
        self.value = value
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False
    def read(self, *args):
        return json.dumps(self.value).encode('utf-8')


class PublicPlaces:
    def __init__(self):
        self.requests = []
        self.route_failure = False
        self.points = {
            '西湖博物馆': ('a', '杭州', '120.15,30.24'),
            '断桥': ('b', '杭州', '120.16,30.26'),
            '灵隐寺': ('c', '杭州', '120.10,30.24'),
            '飞来峰': ('d', '杭州', '120.11,30.24'),
            '苏州博物馆': ('e', '苏州', '120.62,31.32'),
            '拙政园': ('f', '苏州', '120.63,31.32'),
        }
    def open(self, request, **kwargs):
        parsed = urllib.parse.urlsplit(request.full_url)
        query = {k:v[0] for k,v in urllib.parse.parse_qs(parsed.query).items()}
        self.requests.append((parsed.path, query))
        if parsed.path == '/v3/place/text':
            assert query['citylimit'] == 'true'
            item = self.points.get(query['keywords'])
            return JsonBody({'status':'1','pois': [] if item is None else [{
                'id':item[0], 'name':query['keywords'], 'cityname':item[1]+'市',
                'location':item[2], 'adcode':'330100' if item[1]=='杭州' else '320500'}]})
        if self.route_failure:
            return JsonBody({'status':'1','route':{'paths':[],'transits':[]},'data':{'paths':[]}})
        line = query['origin'] + ';' + query['destination']
        if parsed.path.endswith('transit/integrated'):
            return JsonBody({'status':'1','route':{'transits':[{'duration':'1200','distance':'3000','cost':'2',
                'segments':[{'bus':{'buslines':[{'name':'合成7路','type':'普通公交', 'distance':'3000',
                    'departure_stop':{'name':'甲站'},'arrival_stop':{'name':'乙站'},'polyline':line}]}}]}]}})
        if parsed.path.endswith('bicycling'):
            return JsonBody({'errcode':0,'data':{'paths':[]}})
        assert parsed.path.endswith(('walking','driving'))
        return JsonBody({'status':'1','route':{'paths':[{'distance':'2500','duration':'1800',
            'steps':[{'instruction':'沿提供商真实步道前往入口','polyline':line}]}]}})


@pytest.fixture
def itinerary_chat(chat, monkeypatch):
    # These legacy cases isolate map/provider behavior; intake has its own tests.
    monkeypatch.setenv('TRAVEL_INTAKE_AUTO', 'false')
    agent, old_provider = chat
    from agent.travel import journey
    provider = PublicPlaces()
    monkeypatch.setattr(journey, 'urlopen', provider.open)
    monkeypatch.setattr(journey, 'MIN_REQUEST_INTERVAL', 0)
    contexts = []
    class Generator:
        def generate_with_llm(self, message, context):
            contexts.append(context)
            if '第二天' in message:
                return '## 第2天：苏州\n- 地点：苏州博物馆 → 拙政园\n步行及公交候选由后续工具核验。'
            return ('## 第1天：杭州老城\n- 地点：西湖博物馆 → 断桥\n公共景点集中游览。\n'
                    '## 第2天：灵隐片区\n- 地点：灵隐寺 → 飞来峰\n避免折返。')
    agent.use_llm = True
    agent.response_generator = Generator()
    return agent, provider, contexts, old_provider


def test_city_only_trip_has_public_map_real_legs_carbon_and_reopened_snapshot(itinerary_chat):
    agent, provider, contexts, old = itinerary_chat
    result = agent.chat_enhanced('synthetic-a','杭州两日游',start_new=True,user_city='重庆',
                                 user_location={'city':'北京','source':'ip'})
    model = result.tool_result['itinerary']
    assert model['coverage']['places_verified'] == 4
    assert model['coverage']['legs_verified'] == 2
    assert 'departure' in model['missing_fields'] and 'hotel' in model['missing_fields']
    assert all(d['city'] == '杭州' and all(p['city']=='杭州市' for p in d['places']) for d in model['days'])
    for day in model['days']:
        routes = day['legs'][0]['routes']
        bus = next(r for r in routes if r['type']=='公交+地铁')
        assert bus['steps'] and bus['polyline'] and bus['distance_km'] == 3
        assert bus['carbon_status']=='estimated_scenario'
        scope = bus['carbon_reference_scope']
        if scope.get('historical_reference'):
            assert scope['geography_transfer'] is True
        assert bus['carbon_formula'] and bus['carbon_factor_source']
    reloaded = ShortTermMemory(agent.short_term_memory.db_path)
    assistant = reloaded.get_conversation_history(result.conversation_id)[-1]
    view = assistant['metadata']['presentation']
    assert view['schema_version']==1 and view['tool_result']['itinerary']['days'][0]['places']
    saved_route = view['tool_result']['itinerary']['days'][0]['legs'][0]['routes'][0]
    assert saved_route['polyline'] == model['days'][0]['legs'][0]['routes'][0]['polyline']
    assert '原始提供商' not in json.dumps(view,ensure_ascii=False)
    assert not old.requests, 'Purpose-city itinerary must not request user GPS/geocoding'
    assert contexts[0].retrieved_knowledge[0]['evidence_status']=='verified_historical'


def test_day_edit_preserves_task_and_first_day_map_without_requery(itinerary_chat):
    agent, provider, _, _ = itinerary_chat
    first = agent.chat_enhanced('synthetic-a','杭州两日游',start_new=True)
    old_state = agent._dialogue_store.load('synthetic-a',first.conversation_id)['task_envelopes']['travel']
    old_day = deepcopy(first.tool_result['itinerary']['days'][0])
    provider.requests.clear()
    result = agent.chat_enhanced('synthetic-a','第二天改去苏州',first.conversation_id)
    state = agent._dialogue_store.load('synthetic-a',first.conversation_id)['task_envelopes']['travel']
    assert state['task_id']==old_state['task_id'] and state['goal']=='杭州两日游'
    assert result.tool_result['itinerary']['days'][0] == old_day
    assert result.tool_result['itinerary']['days'][1]['city'] == '苏州'
    names = [q['keywords'] for path,q in provider.requests if path=='/v3/place/text']
    assert '西湖博物馆' not in names and '断桥' not in names
    assert set(names)=={'苏州博物馆','拙政园'}
    assert state['itinerary']['journey']['task_version'] == state['version']


def test_provider_route_failure_preserves_real_public_points(itinerary_chat):
    agent, provider, _, _ = itinerary_chat
    provider.route_failure = True
    result = agent.chat_enhanced('synthetic-a','杭州两日游',start_new=True)
    model=result.tool_result['itinerary']
    assert model['coverage']['places_verified']==4 and model['coverage']['legs_verified']==0
    assert model['coverage']['partial'] is True
    assert all(not leg['routes'] for day in model['days'] for leg in day['legs'])
    assert '暂不生成行程碳总量' in result.message


def test_public_named_route_history_retains_geometry(chat):
    agent, _ = chat
    result=agent.chat_enhanced('synthetic-a','从长沙南站到橘子洲怎么走',start_new=True)
    latest=ShortTermMemory(agent.short_term_memory.db_path).get_conversation_history(result.conversation_id)[-1]
    assert latest['metadata']['presentation']['tool_result']['routes'][0]['polyline']


def test_cancelled_map_work_never_commits_synthetic_turn(itinerary_chat):
    agent, provider, _, _ = itinerary_chat
    event=threading.Event(); event.set()
    with pytest.raises(JobCancelled):
        agent.chat_enhanced('synthetic-a','杭州两日游',start_new=True,cancel_event=event)
    assert not provider.requests
