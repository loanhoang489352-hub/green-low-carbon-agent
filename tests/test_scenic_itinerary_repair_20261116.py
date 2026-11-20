"""Scenic target, real chat/state and provider parsers; synthetic transport only."""
from copy import deepcopy
import json
import time
from types import SimpleNamespace
from threading import Event

import pytest

from agent.travel import journey
from agent.travel.request import parse_travel_request, TravelRequest
from agent.travel.state import extract_patch, merge_request_state, request_state_for_task
from agent.travel.itinerary import seed_itinerary
from agent.travel.scenic import resolve_destination, ArrivalPlanningTool
from agent.travel.proposal import parse_proposal, ProposalError
from tests.test_agent_stage_tasks_loop11 import runtime, task
from tests.test_itinerary_map_entry_20261029 import JsonBody


def poi(name='九寨沟风景名胜区', identity='synthetic-scenic'):
    return {'id': identity, 'name': name, 'cityname': '阿坝藏族羌族自治州',
            'adcode': '513225', 'location': '103.9,33.2', 'type': '风景名胜'}


@pytest.fixture
def scenic(runtime, monkeypatch):
    old = runtime.provider.open
    cases = {'九寨沟': [poi()], '九寨沟景区': [poi()], '故宫博物院': [
        {'id': 'synthetic-palace', 'name': '故宫博物院', 'cityname': '北京市',
         'adcode': '110101', 'location': '116.4,39.9', 'type': '风景名胜'}]}
    requests = []
    def opened(request, **kw):
        from urllib.parse import urlsplit, parse_qs
        u = urlsplit(request.full_url); q = parse_qs(u.query)
        if u.path == '/v3/place/text' and q.get('keywords', [''])[0] in cases:
            requests.append(q)
            return JsonBody({'status': '1', 'pois': deepcopy(cases[q['keywords'][0]])})
        return old(request, **kw)
    monkeypatch.setattr(journey, 'urlopen', opened)
    runtime.scenic_cases, runtime.scenic_requests = cases, requests
    return runtime


@pytest.mark.parametrize('text,target,city', [
    ('我要去九寨沟一日游', '九寨沟', None), ('九寨沟景区一日游', '九寨沟景区', None),
    ('去故宫博物院一日游', '故宫博物院', None), ('杭州两日游', '杭州', '杭州'),
    ('从北京去九寨沟一日游', '九寨沟', None),
])
def test_target_independent_of_city(text, target, city):
    r = parse_travel_request(text)
    assert (r.kind, r.destination, r.city) == ('itinerary', target, city)


@pytest.mark.parametrize('text', ['目的地是九寨沟景区', '改去故宫博物院'])
def test_explicit_place_replacement_keeps_origin_days_and_invalidates(text):
    model = seed_itinerary('从北京去杭州两日游')
    model.update(journey={'old': True}, proposal={'old': True}, scenic_destination={'old': True})
    t = {'goal': '从北京去杭州两日游', 'itinerary': model}
    merge_request_state(t, text, continuing=True)
    assert t['request_state']['origin'] == '北京' and t['request_state']['days'] == 2
    assert t['request_state']['destination'] in ('九寨沟景区', '故宫博物院')
    assert t['request_state']['city'] is None
    assert not any(k in model for k in ('journey', 'proposal', 'scenic_destination'))


@pytest.mark.parametrize('text', ['朋友目的地是九寨沟景区', '如果改去九寨沟景区', '不要改去九寨沟景区', '目的地是九寨沟景区可以吗？'])
def test_hypothetical_negated_or_tentative_cannot_replace(text):
    assert 'destination' not in extract_patch(text, {'kind': 'itinerary'})


def test_own_legacy_empty_slot_read_repair_never_scans_other_sessions():
    t = {'goal': '我要去九寨沟一日游', 'updates': ['目的地是九寨沟景区'],
         'request_state': {'schema_version': 1, 'kind': 'itinerary', 'city': None, 'destination': None, 'days': 1}}
    before = deepcopy(t)
    assert request_state_for_task(t)['destination'] == '九寨沟景区'
    assert t == before


def test_two_turn_destination_survives_and_no_model_needed(scenic):
    a = scenic.agent.chat_enhanced('synthetic-a', '我要去九寨沟一日游', start_new=True)
    b = scenic.agent.chat_enhanced('synthetic-a', '目的地是九寨沟景区', conversation_id=a.conversation_id)
    t = task(scenic, b.conversation_id)
    assert t['request_state']['destination'] == '九寨沟景区'
    assert t['itinerary']['destination_place'] == '九寨沟景区'
    assert t['itinerary']['duration_days'] == 1
    assert b.tool_result['itinerary']['coverage']['places_verified'] == 1
    assert b.tool_result['itinerary']['coverage']['reused_days'] == 0
    assert b.tool_result['itinerary']['days'][0]['places'][0]['name'] == '九寨沟风景名胜区'
    assert '你打算住在哪个片区' not in b.message and '包含从出发地往返' in b.message
    assert b.tool_result['generation'] == 'user_destination' and not scenic.model.calls
    assert len(scenic.scenic_requests) == 2


def test_scope_and_date_followups_preserve_destination(scenic):
    a = scenic.agent.chat_enhanced('synthetic-a', '九寨沟一日游', start_new=True)
    b = scenic.agent.chat_enhanced('synthetic-a', '只在景区内玩，不包含往返，2026-12-01', conversation_id=a.conversation_id)
    assert b.tool_result['itinerary']['trip_scope'] == 'onsite'
    assert b.tool_result['itinerary']['trip_date'] == '2026-12-01'
    assert b.tool_result['itinerary']['arrival_plan']['status'] == 'onsite_only'
    assert task(scenic, b.conversation_id)['itinerary']['destination_place'] == '九寨沟'


def test_roundtrip_scope_never_claims_complete(scenic):
    a = scenic.agent.chat_enhanced('synthetic-a', '九寨沟一日游，包含往返', start_new=True)
    assert a.tool_result['itinerary']['trip_scope'] == 'round_trip'
    assert '不能确认一天内可行' in a.message


def test_missing_and_bad_gps_do_not_query_private_arrival(scenic):
    for loc in ({'source': 'ip', 'city': '北京', 'lat': 39.9, 'lng': 116.4},
                {'source': 'browser', 'coordinate_system': 'gcj02', 'lat': 39.9, 'lng': 116.4,
                 'accuracy_m': 8000, 'acquired_at': time.time()*1000}):
        result = scenic.agent.chat_enhanced('synthetic-a', '九寨沟一日游', start_new=True, user_location=loc)
        assert result.tool_result['itinerary']['arrival_plan']['status'] == 'origin_required'
        assert not scenic.provider.requests


def test_valid_gps_reaches_real_arrival_tool_binding(scenic, monkeypatch):
    calls = []
    def route(self, origin, destination, api_key, **kwargs):
        calls.append((origin, destination, kwargs))
        bound = self._gaode_geocode(destination, api_key, details=True)
        assert bound['adcode'] == '513225'
        return {'origin': origin, 'destination': destination, 'origin_city': '北京市',
                'destination_city': bound['city'], 'origin_coord': {'lng': 116.4, 'lat': 39.9},
                'destination_coord': {'lng': 103.9, 'lat': 33.2},
                'routes': [{'type': '公交+地铁', 'distance_km': 1500., 'duration_min': 1000.,
                            'cost_yuan': None, 'carbon_kg': None, 'polyline': '116.4,39.9;103.9,33.2'}]}
    monkeypatch.setattr(ArrivalPlanningTool, '_gaode_route', route)
    monkeypatch.setattr(ArrivalPlanningTool, '_fetch_weather_at', lambda *a, **kw: None)
    result = scenic.agent.chat_enhanced('synthetic-a', '九寨沟一日游', start_new=True,
        user_location={'source': 'browser', 'city': '北京', 'coordinate_system': 'gcj02',
                       'lat': 39.9, 'lng': 116.4, 'accuracy_m': 100, 'acquired_at': time.time()*1000})
    arrival = result.tool_result['itinerary']['arrival_plan']
    assert arrival['status'] == 'verified' and arrival['destination'] == '九寨沟风景名胜区'
    assert calls[0][0] == '当前位置' and result.tool_result['origin_kind'] == 'current'
    assert '单程约1000分钟' in result.message
    from agent.travel.presentation import presentation_snapshot
    snapshot = presentation_snapshot(result)
    assert snapshot['presentation_status'] == 'omitted_private_location'
    saved = task(scenic, result.conversation_id)['itinerary']['journey']['arrival_plan']
    assert saved['routes'] == [] and 'origin_coord' not in saved


def test_new_session_does_not_resurrect_old_scenic_task(scenic):
    a = scenic.agent.chat_enhanced('synthetic-a', '九寨沟一日游', start_new=True)
    b = scenic.agent.chat_enhanced('synthetic-a', '杭州一日游', start_new=True)
    assert a.conversation_id != b.conversation_id
    assert task(scenic, b.conversation_id)['request_state']['destination'] == '杭州'


@pytest.mark.parametrize('mutation', ['ambiguous', 'wrong_adcode', 'facility', 'bad_coord', 'bad_id'])
def test_invalid_or_ambiguous_poi_never_becomes_a_verified_map_point(scenic, mutation):
    p = poi()
    if mutation == 'ambiguous': scenic.scenic_cases['九寨沟'] += [poi(identity='other')]
    elif mutation == 'wrong_adcode': p['adcode'] = '110101'
    elif mutation == 'facility': p['name'] = '九寨沟景区停车场'
    elif mutation == 'bad_coord': p['location'] = 'nan,33'
    elif mutation == 'bad_id': p['id'] = ''
    if mutation != 'ambiguous': scenic.scenic_cases['九寨沟'] = [p]
    result = scenic.agent.chat_enhanced('synthetic-a', '九寨沟一日游', start_new=True)
    assert not result.tool_result['itinerary']['days'][0]['places']
    assert '已保留目的地' in result.message


def test_empty_invalid_journey_is_not_reused(monkeypatch):
    monkeypatch.setenv('GAODE_API_KEY', '')
    model = seed_itinerary('杭州一日游'); model.update(task_id='synthetic', task_version=1, proposal_error='invalid_model_output')
    first = journey.build_journey(model, '## 第1天\n尚待安排')
    model['task_version'] = 2
    second = journey.build_journey(model, '## 第1天\n尚待安排', previous=first)
    assert second['coverage']['reused_days'] == 0


def test_fixed_field_error_does_not_store_model_content():
    with pytest.raises(ProposalError) as exc:
        parse_proposal({'schema_version': 1, 'days': [{'day': 1, 'city': '北京', 'stops': [{'name': '故宫博物院'}]}]},
                       seed_itinerary('九寨沟一日游'))
    assert exc.value.code == 'destination_city_missing'
    assert str(exc.value) == 'invalid structured itinerary proposal'


def test_ambiguous_user_choice_uses_exact_current_evidence_no_new_place_query(scenic):
    scenic.scenic_cases['九寨沟'].append(poi(identity='synthetic-other'))
    a = scenic.agent.chat_enhanced('synthetic-a', '九寨沟一日游', start_new=True)
    t = task(scenic, a.conversation_id)
    action = {'type': 'travel_place', 'task_id': t['task_id'], 'task_version': t['version'],
              'day': 1, 'place_index': 1, 'poi_id': 'synthetic-scenic'}
    b = scenic.agent.chat_enhanced('synthetic-a', '确认公共地点', conversation_id=a.conversation_id, plan_action=action)
    assert b.tool_result['itinerary']['destination_status'] == 'verified'
    assert len(scenic.scenic_requests) == 1
    assert b.tool_result['itinerary']['days'][0]['places'][0]['provenance'] == 'user_confirmation'


def test_provider_error_keeps_task_and_does_not_invent_map(scenic, monkeypatch):
    def fail(*a, **k): raise TimeoutError('synthetic transport timeout')
    monkeypatch.setattr(journey, 'urlopen', fail)
    a = scenic.agent.chat_enhanced('synthetic-a', '九寨沟一日游', start_new=True)
    assert a.tool_result['itinerary']['destination_status'] in ('provider_unavailable', 'provider_timeout')
    assert task(scenic, a.conversation_id)['request_state']['destination'] == '九寨沟'
    assert a.tool_result['itinerary']['days'][0]['places'] == []


def test_cancellation_not_swallowed(scenic):
    from agent.trace import JobCancelled
    cancel = Event(); cancel.set()
    with pytest.raises(JobCancelled):
        scenic.agent.chat_enhanced('synthetic-a', '九寨沟一日游', start_new=True, cancel_event=cancel)


def good_gps():
    return {'source':'browser','city':'北京','coordinate_system':'gcj02','lat':39.9,'lng':116.4,
            'accuracy_m':100,'acquired_at':time.time()*1000}


def test_real_route_parser_and_poi_share_local_budget(scenic):
    result = scenic.agent.chat_enhanced('synthetic-a', '九寨沟一日游', start_new=True, user_location=good_gps())
    view = result.tool_result['itinerary']
    assert view['arrival_plan']['status'] == 'verified'
    assert len(scenic.scenic_requests) == 1
    assert len(scenic.provider.requests) == 4
    assert view['coverage']['http_calls'] == 5
    assert not view['coverage']['budget_limited']


def test_exhausted_local_budget_does_not_start_arrival_http(scenic, monkeypatch):
    monkeypatch.setattr(journey, 'MAX_HTTP', 1)
    result = scenic.agent.chat_enhanced('synthetic-a', '九寨沟一日游', start_new=True, user_location=good_gps())
    view = result.tool_result['itinerary']
    assert view['days'][0]['places'] and view['arrival_plan']['routes'] == []
    assert view['coverage']['http_calls'] == 1 and view['coverage']['budget_limited']
    assert view['coverage']['budget_reason'] == 'request_limit'
    assert scenic.provider.requests == []
