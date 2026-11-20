"""Synthetic public-provider tests for the real bounded itinerary builder.

`journey_provider` patches only journey.urlopen, so enhanced-chat fixtures can
reuse it without replacing global urllib or the ordinary route-provider fixture.
"""
from contextlib import contextmanager
from copy import deepcopy
import json
from threading import Event
import time
import urllib.parse

import pytest

from agent.trace import JobCancelled
from agent.travel import journey
from agent.travel.carbon import assess_route_carbon


TEXT = '## 第1天：湖滨\n- 地点：西湖 → 断桥\n\n## 第2天：老城\n- 地点：灵隐寺 → 河坊街'


class JourneyProvider:
    def __init__(self):
        self.requests = []
        self.ambiguous = set()
        self.unmatched = set()
        self.wrong_city = set()
        self.wrong_adcode = set()
        self.fail_paths = set()
        self.no_geometry = False
        self.on_request = None
        rows = [
            ('西湖', '杭州市', '330106', 120.148, 30.243),
            ('断桥', '杭州市', '330106', 120.149, 30.261),
            ('灵隐寺', '杭州市', '330106', 120.103, 30.240),
            ('河坊街', '杭州市', '330102', 120.170, 30.239),
            ('雷峰塔', '杭州市', '330102', 120.150, 30.231),
            ('杭州博物馆', '杭州市', '330102', 120.163, 30.240),
            ('苏州博物馆', '苏州市', '320508', 120.628, 31.326),
            ('拙政园', '苏州市', '320508', 120.633, 31.326),
            ('橘子洲', '长沙市', '430104', 112.960, 28.190),
            ('岳麓山', '长沙市', '430104', 112.930, 28.180),
        ]
        self.places = {name: {'id': 'synthetic-poi-' + str(index), 'name': name,
            'cityname': city, 'adcode': adcode, 'location': f'{lng},{lat}'}
            for index, (name, city, adcode, lng, lat) in enumerate(rows)}

    @contextmanager
    def open(self, request, **kwargs):
        url = getattr(request, 'full_url', str(request))
        parts = urllib.parse.urlsplit(url)
        query = urllib.parse.parse_qs(parts.query)
        self.requests.append({'path': parts.path, 'query': query, 'timeout': kwargs.get('timeout')})
        if self.on_request:
            self.on_request(parts.path, query)
        if parts.path in self.fail_paths:
            raise TimeoutError('synthetic provider timeout')
        if parts.path == '/v3/place/text':
            name = query['keywords'][0]
            point = deepcopy(self.places.get(name))
            if point and name in self.wrong_city:
                point['cityname'] = '北京市'; point['adcode'] = '110101'
            if point and name in self.wrong_adcode:
                point['adcode'] = '110101'
            pois = [] if not point or name in self.unmatched else [point]
            if pois and name in self.ambiguous:
                pois.append({**point, 'id': point['id'] + '-other', 'location': '120.19,30.27'})
            payload = {'status': '1', 'pois': pois}
        else:
            origin, destination = query['origin'][0], query['destination'][0]
            geometry = {} if self.no_geometry else {'polyline': origin + ';' + destination}
            if parts.path == '/v3/direction/transit/integrated':
                payload = {'status': '1', 'route': {'transits': [{
                    'duration': '1200', 'distance': '2000', 'cost': '3',
                    'segments': [{'bus': {'buslines': [{
                        'name': '合成公交1路', 'type': '公交', 'distance': '2000',
                        'departure_stop': {'name': '合成起点站'},
                        'arrival_stop': {'name': '合成终点站'}, **geometry,
                    }]}}],
                }]}}
            elif parts.path == '/v4/direction/bicycling':
                payload = {'errcode': 0, 'data': {'paths': [{
                    'distance': '1800', 'duration': '600',
                    'steps': [{'instruction': '沿合成公共自行车道骑行', **geometry}],
                }]}}
            elif parts.path in {'/v3/direction/walking', '/v3/direction/driving'}:
                payload = {'status': '1', 'route': {'paths': [{
                    'distance': '1500', 'duration': '1800',
                    'steps': [{'instruction': '沿合成道路前往下一景点', **geometry}],
                }]}}
            else:
                raise AssertionError('Unexpected fixed-provider path: ' + parts.path)
        body = json.dumps(payload, ensure_ascii=False).encode('utf-8')

        class Response:
            def read(self, amount=None):
                return body if amount is None else body[:amount]

        yield Response()


@pytest.fixture
def journey_provider(monkeypatch):
    provider = JourneyProvider()
    monkeypatch.setenv('GAODE_API_KEY', 'synthetic-journey-key')
    monkeypatch.setattr(journey, 'urlopen', provider.open)
    monkeypatch.setattr(journey, 'MIN_REQUEST_INTERVAL', 0)
    return provider


def model(**changes):
    return {'task_id': 'synthetic-task-a', 'task_version': 1, 'duration_days': 2,
            'base_city': '杭州', 'origin': None, 'day_stops': {},
            'day_suggestions': {}, **changes}


def test_public_city_trip_without_departure_has_pois_real_adjacent_routes_and_carbon_evidence(journey_provider):
    result = journey.build_journey(model(), TEXT)
    assert result['schema_version'] == 1 and len(result['days']) == 2
    assert result['missing_fields'] == ['departure', 'hotel']
    assert result['coverage']['places_verified'] == 4 and result['coverage']['legs_verified'] == 2
    for day in result['days']:
        assert day['city'] == '杭州' and len(day['places']) == 2 and len(day['legs']) == 1
        for point in day['places']:
            assert point['city'] == '杭州市' and point['coordinate_system'] == 'gcj02'
            assert point['status'] == 'verified' and point['provenance'] == 'assistant_proposal'
        leg = day['legs'][0]
        assert leg['status'] == 'verified' and leg['recommended']['type'] in {'公交+地铁', '骑行', '步行'}
        transit = next(route for route in leg['routes'] if route['type'] == '公交+地铁')
        assert transit['polyline'] and any('合成起点站' in step for step in transit['steps'])
        expected = assess_route_carbon('公交+地铁', 2.0, '杭州市',
            segments=[{'mode': 'bus', 'distance_km': 2.0}])
        assert transit['carbon_reference_scope'] == expected['carbon_reference_scope']
        assert transit['carbon_factor_source'] == expected['carbon_factor_source']
        assert transit['carbon_formula'] and transit['carbon_assumptions']
    assert all(request['query']['city'] == ['杭州'] and request['query']['citylimit'] == ['true']
               for request in journey_provider.requests if request['path'] == '/v3/place/text')
    assert not any('geocode' in request['path'] for request in journey_provider.requests)
    assert result['coverage']['http_calls'] <= journey.MAX_HTTP


@pytest.mark.parametrize('problem', ['ambiguous', 'wrong_city', 'wrong_adcode', 'unmatched'])
def test_wrong_city_or_ambiguous_poi_never_gets_coordinates_or_routes(journey_provider, problem):
    getattr(journey_provider, problem).add('西湖')
    result = journey.build_journey(model(duration_days=1), TEXT)
    day = result['days'][0]
    assert [point['name'] for point in day['places']] == ['断桥']
    assert day['unresolved_places'][0]['name'] == '西湖' and not day['legs']
    assert result['coverage']['partial'] is True
    assert not any('/direction/' in request['path'] for request in journey_provider.requests)


def test_unmatched_middle_place_does_not_create_a_nonadjacent_shortcut(journey_provider):
    result = journey.build_journey(model(duration_days=1),
        '## 第1天\n- 地点：西湖 → 不存在景点 → 断桥')
    assert len(result['days'][0]['places']) == 2
    assert result['days'][0]['legs'] == []
    assert result['coverage']['legs_requested'] == 2 and result['coverage']['legs_verified'] == 0


def test_route_failure_retains_verified_points_without_fabricated_geometry(journey_provider):
    journey_provider.fail_paths = {'/v3/direction/transit/integrated', '/v4/direction/bicycling',
        '/v3/direction/walking', '/v3/direction/driving'}
    result = journey.build_journey(model(duration_days=1), TEXT)
    assert len(result['days'][0]['places']) == 2
    assert result['days'][0]['legs'][0]['routes'] == []
    assert result['days'][0]['legs'][0]['status'] == 'unavailable'
    assert result['coverage']['partial'] is True


def test_missing_provider_polyline_is_not_replaced_by_a_straight_line(journey_provider):
    journey_provider.no_geometry = True
    result = journey.build_journey(model(duration_days=1), TEXT)
    assert len(result['days'][0]['places']) == 2
    assert result['days'][0]['legs'][0]['routes'] == []


def test_plain_prose_and_private_place_names_are_not_sent_to_provider(journey_provider):
    result = journey.build_journey(model(duration_days=1),
        '## 第1天\n早上从我的酒店出发，在附近走走。建议绿色出行，不要太累。')
    assert result['days'][0]['places'] == [] and not journey_provider.requests
    result = journey.build_journey(model(duration_days=1), '## 第1天\n地点：我家 → 公司 → 酒店')
    assert not journey_provider.requests and not result['days'][0]['places']


def test_bounded_emphasized_public_place_fallback(journey_provider):
    result = journey.build_journey(model(duration_days=1), '## 第1天\n游览**西湖**，再去**断桥**。')
    assert [point['name'] for point in result['days'][0]['places']] == ['西湖', '断桥']


def test_request_limit_preserves_resolved_points_and_marks_remaining_not_loaded(journey_provider, monkeypatch):
    monkeypatch.setattr(journey, 'MAX_HTTP', 2)
    result = journey.build_journey(model(), TEXT)
    assert len(journey_provider.requests) == 2
    assert len(result['days'][0]['places']) == 2 and not result['days'][1]['places']
    assert result['coverage']['budget_limited'] and result['coverage']['budget_reason'] == 'request_limit'
    assert result['days'][1]['unresolved_places'][0]['status'] == 'not_loaded'


def test_deadline_mid_day_returns_prior_pois_instead_of_raising_the_batch(journey_provider, monkeypatch):
    class ShortBudget(journey._Budget):
        def request(self, path, parameters):
            result = super().request(path, parameters)
            self.deadline = time.monotonic() - 1
            return result
    monkeypatch.setattr(journey, '_Budget', ShortBudget)
    result = journey.build_journey(model(), TEXT)
    assert result['coverage']['budget_limited'] and result['coverage']['partial']
    assert result['coverage']['places_verified'] >= 1
    assert len(result['days']) == 2


def test_place_and_adjacent_leg_caps_are_explicit(journey_provider):
    names = list(journey_provider.places)
    # Single-day public city candidates include cross-city names, which remain unresolved.
    result = journey.build_journey(model(duration_days=1), '## 第1天\n地点：' + ' → '.join(names))
    assert sum(request['path'] == '/v3/place/text' for request in journey_provider.requests) == 3
    assert result['days'][0]['unloaded_place_count'] == len(names) - 3
    assert len(result['days'][0]['legs']) <= 4
    assert result['coverage']['legs_verified'] <= 4 and result['coverage']['budget_limited']
    journey_provider.requests.clear()
    text = '\n'.join('## 第%d天\n地点：西湖 → 断桥 → 灵隐寺' % day for day in range(1,4))
    result = journey.build_journey(model(duration_days=3), text)
    assert sum(request['path'] == '/v3/place/text' for request in journey_provider.requests) <= 8
    assert sum(len(day['legs']) for day in result['days']) <= 4
    assert len(journey_provider.requests) <= journey.MAX_HTTP


def test_same_task_reuses_identical_place_order_despite_heading_changes(journey_provider):
    first = journey.build_journey(model(), TEXT)
    before = len(journey_provider.requests)
    changed_heading = TEXT.replace('第1天：湖滨', '第1天｜杭州：已更新')
    second = journey.build_journey(model(task_version=2), changed_heading, previous=first)
    assert len(journey_provider.requests) == before
    assert second['coverage']['reused_days'] == 2
    assert second['days'] == first['days']


@pytest.mark.parametrize('change', ['task', 'city', 'order', 'stale', 'future_version'])
def test_changed_identity_city_order_or_stale_evidence_is_not_reused(journey_provider, change):
    first = journey.build_journey(model(duration_days=1), TEXT)
    before = len(journey_provider.requests)
    current = model(duration_days=1, task_version=2)
    text = TEXT
    if change == 'task': current['task_id'] = 'synthetic-other-task'
    elif change == 'city': current['base_city'] = '北京'
    elif change == 'order': text = TEXT.replace('西湖 → 断桥', '断桥 → 西湖')
    elif change == 'stale': first['days'][0]['observed_at'] = time.time() - journey.REUSE_SECONDS - 1
    else: first['task_version'] = 999
    result = journey.build_journey(current, text, previous=first)
    assert len(journey_provider.requests) > before and result['coverage']['reused_days'] == 0


def test_partial_day_is_retried_without_reusing_an_unmatched_place(journey_provider):
    journey_provider.unmatched.add('断桥')
    first = journey.build_journey(model(duration_days=1), TEXT)
    journey_provider.unmatched.clear()
    second = journey.build_journey(model(duration_days=1, task_version=2), TEXT, previous=first)
    assert second['coverage']['places_verified'] == 2 and second['coverage']['reused_days'] == 0
    original_partial = journey.build_journey(model(duration_days=1), TEXT)
    original_partial['days'][0]['unresolved_places'] = [{'name':'另一个待确认地点','status':'ambiguous'}]
    unchanged = journey.build_journey(model(duration_days=1,task_version=2,invalidated_days=[2]),
                                      TEXT,previous=original_partial)
    assert unchanged['days'][0] == original_partial['days'][0]


def test_cancellation_before_any_request_and_after_provider_call_propagates(journey_provider):
    event = Event(); event.set()
    with pytest.raises(JobCancelled):
        journey.build_journey(model(), TEXT, cancel_event=event)
    assert not journey_provider.requests
    event.clear()
    journey_provider.on_request = lambda path, query: event.set()
    with pytest.raises(JobCancelled):
        journey.build_journey(model(), TEXT, cancel_event=event)
    assert len(journey_provider.requests) == 1


def test_model_and_previous_are_not_mutated(journey_provider):
    current = model()
    before = deepcopy(current)
    first = journey.build_journey(current, TEXT)
    previous = deepcopy(first)
    journey.build_journey(model(task_version=2), TEXT, previous=first)
    assert current == before and first == previous


def test_provider_all_fields_are_requested_and_missing_adcode_is_rejected(journey_provider):
    journey_provider.places['西湖'].pop('adcode')
    result = journey.build_journey(model(duration_days=1), TEXT)
    queries = [x['query'] for x in journey_provider.requests if x['path']=='/v3/place/text']
    assert queries and all(q['extensions']==['all'] and q['citylimit']==['true'] for q in queries)
    assert not any(p['name']=='西湖' for p in result['days'][0]['places'])


def test_scenic_parent_prefix_matches_but_parking_is_not_the_attraction(journey_provider):
    journey_provider.places['断桥']['name'] = '西湖风景名胜区-断桥'
    result = journey.build_journey(model(duration_days=1), TEXT)
    assert result['coverage']['places_verified']==2 and result['coverage']['legs_verified']==1
    journey_provider.places['断桥']['name'] = '西湖风景名胜区-断桥停车场'
    result = journey.build_journey(model(duration_days=1), TEXT)
    assert result['coverage']['places_verified']==1 and result['coverage']['legs_verified']==0


def test_assistant_candidate_preview_keeps_alternatives_without_claiming_user_choice(journey_provider):
    journey_provider.ambiguous.add('西湖')
    strict = journey.build_journey(model(duration_days=1), TEXT)
    assert strict['coverage']['places_verified']==1
    preview = journey.build_journey(model(duration_days=1,allow_proposed_candidates=True), TEXT)
    chosen = preview['days'][0]['places'][0]
    assert preview['coverage']['places_verified']==2 and preview['coverage']['legs_verified']==1
    assert chosen['selection_status']=='assistant_proposed_candidate'
    assert chosen['candidate_alternatives'] and '尚未由你确认' in chosen['selection_note']
    explicit = journey.build_journey(model(duration_days=1,allow_proposed_candidates=True,
                                          user_constraint_text='必须去西湖'), TEXT)
    assert explicit['coverage']['places_verified']==1
