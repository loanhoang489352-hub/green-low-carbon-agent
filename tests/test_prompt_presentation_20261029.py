"""Public synthetic evidence and history snapshots; no live accounts/providers."""
from copy import deepcopy
import json
from types import SimpleNamespace

import pytest

from llm.client import build_chat_prompt
from agent.travel.presentation import presentation_snapshot, PRESENTATION_MAX_BYTES


def knowledge_data(prompt):
    for message in prompt:
        if '[上下文资料包' in message['content']:
            data = json.loads(message['content'].rsplit('\n', 1)[-1])
            if data['section'] == 'knowledge':
                return data
    raise AssertionError('missing knowledge in final model prompt')


def test_actual_itinerary_factor_block_reaches_final_model_prompt_whole():
    from agent.core import GreenAgent
    from carbon.accounting import factor_registry
    reference = factor_registry()['transport_reference']
    body = GreenAgent._build_itinerary_carbon_block(object(), '杭州')
    # Release factors may contain fewer supported modes than the development
    # registry. The contract is complete evidence, not an arbitrary body length.
    assert body and all(token in body for token in ('口径：', '单位：', '来源：',
                                                   '2018年北京历史交通情景', '未校准'))
    prompt = build_chat_prompt('杭州两日游', wiki_context={}, user_id='synthetic',
        retrieved_knowledge=[{'title': '低碳出行历史参考因子', 'content': body,
            'source_url': reference['source_url'], 'evidence_status': 'verified_historical',
            'reporting_year': reference.get('reporting_year'), 'geography': reference.get('geography'),
            'geography_transfer': True}])
    data = knowledge_data(prompt)
    assert data['truncated'] is False
    assert data['data']['sources'][0]['content'] == body
    assert data['data']['sources'][0]['evidence_status'] == 'verified_historical'
    assert data['data']['sources'][0]['source_url'] == reference['source_url']
    assert data['data']['sources'][0]['reporting_year'] == 2018
    assert data['data']['sources'][0]['geography_transfer'] is True
    assert prompt[-1] == {'role': 'user', 'content': '杭州两日游'}


def evidence(body='正文：E = 距离km × 0.05 kgCO2/(人·km)。2018北京历史参考，跨地区未校准。'):
    return {'title': '同名参考', 'content': body, 'metadata': {
        'source_url': 'https://example.org/public-factor', 'evidence_status': 'verified_historical',
        'year': 2018, 'geography': '北京', 'unit': 'kgCO2/(人·km)',
        'formula': 'E = 距离km × 0.05', 'assumptions': ['跨地区未校准'],
        'reference_scope': {'historical_reference': True, 'geography_transfer': True},
        'api_key': 'not-public', 'user_id': 'another-account'}}


def test_body_and_complete_evidence_not_title_only_and_input_untouched():
    item = evidence()
    before = deepcopy(item)
    prompt = build_chat_prompt('比较', wiki_context={}, retrieved_knowledge=[item])
    data = knowledge_data(prompt)['data']['sources'][0]
    for field in ('source_url', 'evidence_status', 'year', 'geography', 'unit',
                  'formula', 'assumptions', 'reference_scope'):
        assert data[field] == item['metadata'][field]
    assert data['content'] == item['content']
    assert 'api_key' not in data and 'user_id' not in data
    assert item == before


def test_rag_body_already_present_occurs_once_without_losing_sources():
    item = evidence('相同完整正文：E=2km×0.05，单位kgCO2/人，2018北京历史参考。')
    rag = '背景\n' + item['content'] + '\n其余说明'
    data = knowledge_data(build_chat_prompt('比较', wiki_context={}, rag_context=rag,
                          retrieved_knowledge=[item]))['data']
    assert data['content'] == rag
    assert 'content' not in data['sources'][0]
    assert data['sources'][0]['content_status'] == 'included_in_rag_context'
    assert data['sources'][0]['source_url'] == item['metadata']['source_url']


def test_same_title_different_evidence_is_not_deduplicated():
    items = [evidence('第一个证据正文。'), evidence('第二个不同证据正文。')]
    data = knowledge_data(build_chat_prompt('比较', wiki_context={},
                          rag_context=items[0]['content'], retrieved_knowledge=items))['data']
    assert data['sources'][0]['content_status'] == 'included_in_rag_context'
    assert data['sources'][1]['content'] == items[1]['content']


@pytest.mark.parametrize('status', [None, '', 'unverified', 'source_linked', 'historical'])
def test_evidence_is_never_promoted(status):
    item = {'title': '资料', 'content': '未经校准的资料', 'evidence_status': status, 'metadata': 'invalid'}
    data = knowledge_data(build_chat_prompt('比较', wiki_context={}, retrieved_knowledge=[item]))['data']
    assert data['sources'][0]['evidence_status'] == (status or 'unverified')


def test_over_budget_evidence_is_explicitly_omitted_never_half_a_formula():
    item = evidence('数值不得孤立保留12345\n' + '长资料' * 3000 + '\nFORMULA_AT_END = 12345 × 因子')
    pack = knowledge_data(build_chat_prompt('比较', wiki_context={}, retrieved_knowledge=[item]))
    assert pack['truncated'] is True
    data = pack['data']
    assert data['omitted_content_records'] == 1
    assert data['sources'][0]['content_status'] == 'omitted_section_budget'
    assert data['sources'][0]['source_url'] == item['metadata']['source_url']
    assert data['sources'][0]['evidence_status'] == 'verified_historical'
    assert '12345' not in json.dumps(data, ensure_ascii=False)


def test_large_duplicate_rag_cannot_hide_small_complete_evidence():
    item = evidence('完整小证据，E=1km×0.05kgCO2/(人·km)，2018北京历史参考。')
    rag = '大量背景' * 10000 + item['content']
    data = knowledge_data(build_chat_prompt('比较', wiki_context={}, rag_context=rag,
                          retrieved_knowledge=[item]))['data']
    assert data['rag_context_status'] == 'omitted_section_budget'
    assert data['sources'][0]['content'] == item['content']
    assert data['sources'][0]['formula'] == item['metadata']['formula']


def test_household_explanation_keeps_estimate_unknown_and_public_reference():
    from agent.routing.task_context import task_prompt_message
    task = task_prompt_message({'active_domain': 'energy', 'task_envelopes': {'energy': {
        'task_id': 'public-fixture', 'domain': 'energy', 'user_id': 'synthetic',
        'conversation_id': 'session', 'status': 'active', 'version': 2,
        'goal': '仅调整照明，不买新设备', 'updates': ['预算50元']}}},
        'energy', user_id='synthetic', conversation_id='session')
    profile = {'user_id': 'synthetic', 'behavior_profile': {'home_energy_usage': {
        'monthly_electricity_bill': 218, '_evidence': {'monthly_electricity_bill': {
            'value': 218, 'status': 'estimated', 'estimated': True,
            'period': 'monthly', 'source': 'chat_explicit'}}}}}
    prompt = build_chat_prompt('说明假设', user_id='synthetic', conversation_id='session',
        user_profile=profile,
        wiki_context={}, task_context=task, retrieved_knowledge=[evidence()],
        conversation_history=[{'role': 'user', 'content': '我只想调整照明'},
                              {'role': 'assistant', 'content': '先前建议'}])
    assert knowledge_data(prompt)['data']['sources'][0]['content'] == evidence()['content']
    joined = json.dumps(prompt, ensure_ascii=False)
    assert '仅调整照明，不买新设备' in joined and '预算50元' in joined
    assert 'unknown/skipped不能擅自补值' in joined
    assert all(token in joined for token in ('estimated', 'monthly', 'chat_explicit', '218'))
    assert prompt[-2] == {'role': 'assistant', 'content': '先前建议'}


def route_response():
    route = {'type': '公交+地铁', 'line': '合成公共线路', 'steps': ['步行到公共站点', '换乘测试线'],
        'polyline': '120.1,30.2;120.2,30.3', 'duration_min': 30, 'distance_km': 5,
        'cost_yuan': None, 'fare_source': 'unavailable', 'carbon_kg': .2,
        'carbon_status': 'estimated_scenario', 'carbon_boundary': 'reference_boundary',
        'carbon_factor_source': 'https://example.org/factor', 'carbon_factor_version': 'v-public',
        'source_ref': 'public-factor-registry:2018-beijing',
        'carbon_factor_unit': 'kgCO2/(人·km)', 'carbon_formula': '5km × 0.04kgCO2/(人·km)',
        'carbon_assumptions': ['2018北京历史参考，跨地区未校准'],
        'carbon_reference_scope': {'geography': '北京', 'reporting_year': 2018,
            'historical_reference': True, 'geography_transfer': True, 'requested_geography': '杭州'},
        'navigation_url': 'https://uri.amap.com/navigation?mode=bus&from=120.1%2C30.2',
        'raw_provider_response': {'secret': 'do-not-persist'}}
    return SimpleNamespace(intent='travel_planning', suggestions=['查看第二天'],
        tool_result={'origin': '公共广场', 'destination': '公共公园',
            'origin_coord': {'lng': 120.1, 'lat': 30.2},
            'destination_coord': {'lng': 120.2, 'lat': 30.3},
            'routes': [route], 'recommended': route, 'source': '合成提供商',
            'provider_detail': 'raw secret', 'user_id': 'private-account'},
        trace=[{'context': 'private'}], rag_context='private prompt')


def test_route_snapshot_keeps_geometry_steps_full_carbon_evidence_and_no_internals():
    response = route_response()
    before = deepcopy(response)
    snapshot = presentation_snapshot(response)
    assert snapshot['schema_version'] == 1
    assert snapshot['tool_result']['request_kind'] == 'route'
    route = snapshot['tool_result']['routes'][0]
    for key in ('polyline', 'steps', 'carbon_formula', 'carbon_factor_unit', 'carbon_factor_source',
                'carbon_factor_version', 'carbon_assumptions', 'carbon_reference_scope', 'source_ref'):
        assert route[key] == response.tool_result['routes'][0][key]
    dumped = json.dumps(snapshot)
    assert all(s not in dumped for s in ('private', 'secret', 'trace', 'rag_context', 'provider_detail'))
    assert response == before
    snapshot['tool_result']['routes'][0]['steps'].append('外部修改')
    assert response == before


def test_itinerary_snapshot_round_trip_stm_retains_all_days_places_legs(tmp_path):
    from memory.short_term import ShortTermMemory
    response = route_response()
    response.tool_result = {'request_kind': 'itinerary', 'itinerary': {'schema_version': 1,
        'days': [{'day': 1, 'city': '杭州', 'places': [{'id': 'public-a', 'name': '公共公园',
            'lng': 120.1, 'lat': 30.2, 'status': 'verified', 'coordinate_system': 'gcj02',
            'provenance': {'provider': '合成提供商', 'source_url': 'https://example.org/place'}}],
            'legs': [{'origin': '公共广场', 'destination': '公共公园',
                'routes': response.tool_result['routes'], 'recommended': response.tool_result['recommended'],
                'status': 'verified'}]}, {'day': 2, 'city': '杭州', 'places': [], 'legs': []}],
        'coverage': {'status': 'partial', 'covered_legs': 1, 'required_legs': 2,
                     'places_requested': 3, 'places_verified': 2, 'legs_requested': 2,
                     'legs_verified': 1, 'http_calls': 8, 'budget_limited': True,
                     'budget_reason': 'call_limit', 'reused_days': 0},
        'missing_fields': ['hotel', 'arrival_origin']}}
    snapshot = presentation_snapshot(response)
    memory = ShortTermMemory(str(tmp_path / 'stm.db'))
    assert memory.add_messages('synthetic-session', [
        {'role': 'assistant', 'content': '公开合成回复', 'metadata': {'presentation': snapshot}}],
        user_id='synthetic-account')
    reopened = ShortTermMemory(str(tmp_path / 'stm.db'))
    saved = reopened.get_conversation_history('synthetic-session')[0]['metadata']['presentation']
    assert saved == snapshot
    restored = saved['tool_result']['itinerary']
    assert restored['coverage'] == response.tool_result['itinerary']['coverage']
    assert restored['missing_fields'] == ['hotel', 'arrival_origin']
    assert restored['days'][0]['places'] == response.tool_result['itinerary']['days'][0]['places']
    assert restored['days'][1] == {'day': 2, 'city': '杭州', 'places': [], 'legs': []}
    leg = restored['days'][0]['legs'][0]
    assert leg['routes'][0]['polyline'] == '120.1,30.2;120.2,30.3'
    assert leg['recommended']['carbon_assumptions'] == ['2018北京历史参考，跨地区未校准']
    assert 'raw_provider_response' not in json.dumps(saved)


@pytest.mark.parametrize('origin', ['当前位置', '我的当前位置', '我现在的位置', '这里',
                                    '当前地点', ' current location ', 'HERE'])
def test_browser_gps_route_never_becomes_persistent_history_snapshot(origin):
    response = route_response()
    response.tool_result['origin'] = origin
    snapshot = presentation_snapshot(response)
    assert snapshot['presentation_status'] == 'omitted_private_location'
    assert snapshot['tool_result']['code'] == 'HISTORY_LOCATION_NOT_STORED'
    dumped = json.dumps(snapshot)
    assert all(text not in dumped for text in ('120.1', '30.2', 'polyline', 'navigation_url'))


def test_named_browser_gps_source_still_respects_do_not_persist():
    response = route_response()
    response.tool_result['origin_source'] = 'browser'
    assert presentation_snapshot(response)['presentation_status'] == 'omitted_private_location'


def test_energy_other_tools_and_non_travel_do_not_persist_private_payload():
    assert presentation_snapshot(SimpleNamespace(intent='energy_planning',
        tool_result={'household': 'private', 'routes': []})) is None
    assert presentation_snapshot({'intent': 'energy_planning',
        'tool_result': {'request_kind': 'route', 'routes': []}}) is None
    assert presentation_snapshot({'message': '普通回复'}) is None


def test_legal_long_geometry_kept_whole_and_oversize_explicitly_unavailable():
    response = route_response()
    polyline = ';'.join(['120.1,30.2', '120.2,30.3'] * 4000)
    response.tool_result['routes'][0]['polyline'] = polyline
    snapshot = presentation_snapshot(response)
    assert snapshot['tool_result']['routes'][0]['polyline'] == polyline
    assert len(json.dumps(snapshot, ensure_ascii=False).encode()) < PRESENTATION_MAX_BYTES
    response.tool_result['routes'][0]['polyline'] = polyline * 10
    snapshot = presentation_snapshot(response)
    assert snapshot['presentation_status'] == 'omitted_size_limit'
    assert snapshot['tool_result']['code'] == 'HISTORY_PRESENTATION_TOO_LARGE'
    assert 'polyline' not in json.dumps(snapshot)


def test_url_credentials_and_nested_private_fields_are_stripped():
    response = route_response()
    response.tool_result['routes'][0]['carbon_factor_source'] = (
        'https://user:password@example.org/factor?year=2018&key=private-key&token=private-token')
    response.tool_result['routes'][0]['carbon_reference_scope']['api_key'] = 'private-key'
    snapshot = presentation_snapshot(response)
    source = snapshot['tool_result']['routes'][0]['carbon_factor_source']
    assert source == 'https://example.org/factor?year=2018'
    assert 'private' not in json.dumps(snapshot)
