"""Public synthetic regressions for whole-trip replacement and evidence geometry."""
from copy import deepcopy
import pytest

from agent.routing.demand import Demand, advance_state
from agent.routing.task_context import bind_task_owners
from agent.travel.state import extract_patch
from tests.test_experience_chat_entry_20261028 import chat
from tests.test_itinerary_map_entry_20261029 import itinerary_chat


def trip():
    text = '从上海站出发，杭州两日游'
    state = advance_state({}, Demand(domain='travel', act='plan', intent='travel_planning',
        relation='new', message=text), text)
    state = bind_task_owners(state, 'synthetic-a', 'synthetic-chat')
    model = state['task_envelopes']['travel']['itinerary']
    model.update(day_stops={'2': {'stops': ['断桥'], 'source': 'user_update'}},
        day_suggestions={'1': {'text': '旧城市建议', 'source': 'assistant_proposal'}},
        journey={'days': [{'city': '杭州', 'places': []}]})
    return state


@pytest.mark.parametrize('text', ['我不打算去杭州了打算去苏州', '不去杭州了，改去苏州',
    '目的地改为苏州', '改去苏州'])
def test_whole_city_change_invalidates_all_old_evidence(text):
    state = trip()
    old = deepcopy(state['task_envelopes']['travel'])
    state = advance_state(state, Demand(domain='travel', act='update', intent='travel_planning',
        relation='continue', message=text), text)
    task = state['task_envelopes']['travel']
    assert task['task_id'] == old['task_id']
    assert task['request_state']['city'] == task['itinerary']['base_city'] == '苏州'
    assert task['request_state']['origin'] == old['request_state']['origin']
    assert task['itinerary']['duration_days'] == 2
    assert task['itinerary']['day_stops'] == {}
    assert task['itinerary']['day_suggestions'] == {}
    assert not task['itinerary'].get('journey')
    assert task['itinerary']['invalidated_days'] == [1, 2]


@pytest.mark.parametrize('text', ['如果不去杭州了改去苏州呢', '朋友不打算去杭州了打算去苏州',
    '“不去杭州了，改去苏州”', '不去杭州了', '不去杭州了，可能去苏州',
    '改去苏州可以吗', '第二天改去苏州', '不去杭州了改去一个别的城市'])
def test_tentative_or_day_scoped_change_does_not_replace_city(text):
    assert 'city' not in extract_patch(text, {'kind': 'itinerary'})


def test_same_city_edit_does_not_erase_evidence():
    state = trip()
    before = deepcopy(state['task_envelopes']['travel']['itinerary'])
    state = advance_state(state, Demand(domain='travel', act='update', intent='travel_planning',
        relation='continue', message='目的地改为杭州'), '目的地改为杭州')
    assert state['task_envelopes']['travel']['itinerary']['journey'] == before['journey']


def test_transit_preserves_walk_and_separate_ride_geometry(monkeypatch):
    from agent.tools.extended import TravelPlanningTool
    from tests.test_travel_truthfulness import provider, Response
    import urllib.request
    walk = '116.30,39.90;116.31,39.90'
    ride = '116.32,39.90;116.33,39.90'
    alternative = '117.00,40.00;118.00,41.00'
    def routes(request, *args, **kwargs):
        url = request.full_url if hasattr(request, 'full_url') else str(request)
        if 'transit/integrated' in url:
            return Response({'status': '1', 'route': {'transits': [{'duration': '1200', 'distance': '3000', 'cost': '2',
                'segments': [{'walking': {'steps': [{'distance': '200', 'instruction': '走到车站', 'polyline': walk}]},
                    'bus': {'buslines': [{'name': '7路', 'type': '普通公交', 'distance': '2800', 'polyline': ride},
                                        {'name': '8路', 'type': '普通公交', 'distance': '2800', 'polyline': alternative}]}}]}]}})
        return provider(request, *args, **kwargs)
    monkeypatch.setenv('GAODE_API_KEY', 'synthetic-key')
    monkeypatch.setattr(urllib.request, 'urlopen', routes)
    result = TravelPlanningTool().execute(origin='西单', destination='国贸', city='北京', mode='transit')
    assert result.success, result.error
    route = result.data['routes'][0]
    assert route['geometry_segments'] == [walk, ride]
    assert alternative not in route['polyline']
    assert '走到车站' in route['steps'][0]
    assert len([s for s in route['steps'] if s.startswith('乘坐')]) == 1
    from agent.travel.presentation import presentation_snapshot
    snapshot = presentation_snapshot({'intent': 'travel_planning', 'tool_result': result.data})
    assert snapshot['tool_result']['routes'][0]['geometry_segments'] == [walk, ride]


def test_whole_city_change_reaches_tools_wiki_and_live_trace(itinerary_chat, monkeypatch):
    agent, provider, contexts, _ = itinerary_chat
    from user_profile import wiki_context
    wiki = {'enabled': True, 'revision': 'fixture-r1', 'sources': [{'page_id': 'travel', 'title': '出行偏好', 'kind': 'user_note'}],
            'context': '{"note":"偏爱博物馆"}', 'fingerprint': 'synthetic-fingerprint'}
    monkeypatch.setattr(wiki_context, 'prepare_wiki_context', lambda *a, **k: deepcopy(wiki))
    class Generator:
        def generate_with_llm(self, message, context):
            contexts.append(context)
            return '## 第1天\n- 地点：苏州博物馆 → 拙政园' if '苏州' in message else '## 第1天\n- 地点：西湖博物馆 → 断桥'
    agent.response_generator = Generator()
    first = agent.chat_enhanced('synthetic-a', '杭州一日游', start_new=True)
    provider.requests.clear()
    from agent.trace import Trace
    events = []
    result = agent.chat_enhanced('synthetic-a', '我不打算去杭州了打算去苏州', first.conversation_id,
        trace=Trace(on_step=lambda entry: events.append(deepcopy(entry))))
    assert {d['city'] for d in result.tool_result['itinerary']['days']} == {'苏州'}
    place_queries = [query for path, query in provider.requests if path.endswith('place/text')]
    assert place_queries and all(query['city'] == '苏州' for query in place_queries)
    assert contexts[-1].wiki_context['fingerprint'] == 'synthetic-fingerprint'
    spans = [e for e in events if e.get('step') in ('llm', 'tool') and e.get('timing_kind') == 'span']
    assert any(e['label'] == '生成符合任务约束的日程候选' and e['status'] == 'running' for e in spans)
    assert any(e['label'] == '核验公共地点并比较分段交通' and e['status'] == 'done' for e in spans)
