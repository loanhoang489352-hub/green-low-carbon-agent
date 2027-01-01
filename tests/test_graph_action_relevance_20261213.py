"""Paired ranking with bounded synthetic public-route observations."""
from copy import deepcopy
import hashlib
from pathlib import Path

import pytest

from agent.travel.graph_actions import (BUS, METRO, SHORT, TRANSFER,
    document_signals, graph_pair, graph_topics, route_reminders)
from agent.travel.handler import graph_query
from agent.travel.presentation import presentation_snapshot
from knowledge.neo4j_projection import retrieve_graph_knowledge


def sample():
    return {'days': [{'day': 2, 'places': [{'id': 'a', 'place_index': 2},
                                          {'id': 'b', 'place_index': 3}],
        'legs': [{'origin': 'a', 'destination': 'b', 'status': 'verified',
                  'routes': [{'type': '公交', 'duration_min': 18, 'distance_km': 3,
                              'journey_legs': [{'mode': 'transit', 'type': '20路'},
                                               {'mode': 'walking', 'distance_km': .31}]}]}]}]}


def paired(graph, journey):
    actions = [{'action': a, 'basis': b} for a, b in
               [('风格', '本次选择的低碳游'), ('酒店', '本次住宿选择'),
                ('习惯', '已确认的出行画像'), ('比价', '跨城查询')]]
    extras = route_reminders(journey, 'all')
    actions.extend(a for a, _ in extras)
    return graph_pair(actions, graph_topics(graph), route_actions=extras, signals=document_signals(graph))


def test_local_document_hash_route_and_report_agree(tmp_path):
    path = tmp_path / 'travel.md'
    data = (Path(__file__).resolve().parents[1] / 'knowledge_base/guide/green_travel_guide.md').read_text(encoding='utf8')
    path.write_text(data, encoding='utf8')
    digest = hashlib.sha256(data.encode()).hexdigest()

    class Graph:
        def run(self, _, parameters):
            return {'results': [{'data': [{'row': ['travel.md', '未验证', digest,
                                                    'unverified', parameters['terms']]}]}]}
    query = graph_query({'mode': 'transit', 'city': 'test-private'})
    assert 'test-private' not in query
    graph = retrieve_graph_knowledge(query, root=tmp_path, client=Graph(), limit=2)
    journey = sample()
    original = deepcopy(journey)
    shown, diff = paired(graph, journey)
    assert journey == original
    assert diff['without_graph'] == [1, 2, 3, 4] and diff['with_graph'] == [1, 2, 3, 5]
    assert diff['matched_actions'] == [{'index': 5, 'topic': BUS}]
    assert diff['selection_changed'] and diff['positions_changed'] == 1
    assert '310 米' in shown[3]['action'] and '第2天第2站到第3站' in shown[3]['action']
    assert '图谱主题仅用于排序' in shown[3]['basis']
    assert 'kg' not in str(shown)
    saved = presentation_snapshot({'intent': 'travel_planning', 'tool_result': {
        'request_kind': 'itinerary', 'itinerary': journey, 'personalized_actions': shown}})
    assert saved['tool_result']['personalized_actions'] == shown
    path.write_text('doc changed', encoding='utf8')
    _, expired = paired(retrieve_graph_knowledge(query, root=tmp_path, client=Graph()), journey)
    assert not expired['changed'] and not expired['signals']


@pytest.mark.parametrize('text', ['公交 地铁 步行', '公交\n步行', '不建议公交+步行', '|公交+步行|5 kg|', '步行接驳地铁'])
def test_no_impact_for_lists_negation_and_unrelated_modes(text):
    graph = {'status':'ok', 'hits':[{'matched_terms':['公交','地铁','步行'], 'content': text}]}
    shown, impact = paired(graph, sample())
    assert not impact['changed'] and not impact['matched_actions']
    assert shown[-1]['action'] == '比价'


def test_evidence_does_not_cross_document_or_mode_boundaries():
    graph = {'status':'ok', 'hits':[{'matched_terms':[term], 'content': '公交+步行'}
                                 for term in ('公交','步行')]}
    assert not document_signals(graph)
    journey = sample()
    assert route_reminders(journey, 'driving') == []
    assert route_reminders({**journey, 'choice_stage': 'hotel'}, 'all') == []
    leg = journey['days'][0]['legs'][0]
    leg['routes'][0]['recommendation_eligible'] = False
    assert route_reminders(journey, 'all') == []
    leg['routes'][0]['recommendation_eligible'] = True
    leg['status'] = 'unavailable'
    assert route_reminders(journey, 'all') == []
    leg['status'] = 'verified'
    journey['days'][0]['places'][1]['place_index'] = 5
    assert route_reminders(journey, 'all') == []


def test_short_walk_has_weather_and_distance_gate():
    journey = sample()
    leg = journey['days'][0]['legs'][0]
    route = {'type': '步行', 'duration_min': 4, 'distance_km': .3}
    leg['routes'] = [route]
    assert route_reminders(journey, 'walking')[0][1] == SHORT
    assert not route_reminders(journey, 'transit')
    route['distance_km'] = 1.25
    assert not route_reminders(journey, 'all')
    route['distance_km'] = .3
    leg['weather'] = {'cycling_ok': False}
    assert not route_reminders(journey, 'all')


def test_same_visible_order_has_zero_impact_even_with_match():
    journey = sample()
    route = journey['days'][0]['legs'][0]['routes'][0]
    route['type'] = '公交+地铁'
    route['journey_legs'].append({'mode': 'transit', 'type': '地铁1号线'})
    pairs = route_reminders(journey, 'all')
    assert [tag for _, tag in pairs] == [BUS, METRO, TRANSFER]
    actions = [a for a, _ in pairs]
    shown, impact = graph_pair(actions, {'公交','步行'}, route_actions=pairs, signals={BUS})
    assert shown == actions and not impact['changed']
    assert '图谱主题' not in str(shown)

def test_final_selection_reports_fresh_lookup_after_unavailable_graph(monkeypatch):
    from types import SimpleNamespace as Obj
    from agent.trace import Trace
    from agent.travel.handler import _read_trip_graph
    trace = Trace()
    work = Obj(invocation=Obj(trace=trace), model={'city': 'private-place'})
    responses = iter([{'status':'unavailable', 'hits':[]}, {'status':'ok', 'hits':[
        {'matched_terms':['步行', '公交'], 'content':'公交+步行 private-document'}]}])
    def query(q, *, limit):
        assert limit == 2 and 'private' not in q
        return dict(next(responses), query={'terms':q.split(), 'limit':limit})
    monkeypatch.setattr('knowledge.neo4j_projection.retrieve_graph_knowledge', query)
    _read_trip_graph(work, for_ranking=False)
    _read_trip_graph(work, for_ranking=True)
    first, final = trace.to_dict()
    assert first['status'] == 'skipped' and first['detail']['hits'] == 0
    assert final['status'] == 'done' and final['detail']['hits'] == 1
    assert final['detail']['public_args']['stage'] == 'ranking'
    assert final['detail']['answer_use'] == 'reminder_candidates'
    assert 'private' not in repr(final) and work.graph_signals == {BUS}

