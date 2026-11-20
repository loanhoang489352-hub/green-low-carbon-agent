"""Structured candidates drive real bounded tools; all external I/O is synthetic."""
from copy import deepcopy
import json

import pytest

from agent.travel import journey
from agent.travel.proposal import (ProposalError, execution_days, install_proposal,
                                   looks_structured, parse_proposal, render_proposal)
from memory.short_term import ShortTermMemory
from tests.test_experience_chat_entry_20261028 import chat
from tests.test_itinerary_journey_20261029 import journey_provider, model
from tests.test_itinerary_map_entry_20261029 import itinerary_chat
from tests.test_complete_repair_20261031 import choices


def proposal(day=1, city='杭州', names=('西湖', '断桥')):
    return {'schema_version': 1, 'days': [
        {'day': day, 'city': city, 'stops': [{'name': name} for name in names]}],
        'assumptions': ['住宿与到达时间待确认']}


def two_days():
    value = proposal(names=('西湖博物馆', '断桥'))
    value['days'] += proposal(day=2, names=('灵隐寺', '飞来峰'))['days']
    return value


def stored(agent, cid):
    return agent._dialogue_store.load('synthetic-a', cid)['task_envelopes']['travel']


def set_generator(agent, fn):
    calls = []
    class Generator:
        def generate_with_llm(self, message, context):
            calls.append((message, context))
            value = fn(message)
            return json.dumps(value, ensure_ascii=False) if isinstance(value, dict) else value
    agent.response_generator = Generator()
    return calls


@pytest.mark.parametrize('wrapper', ['plain', 'json', 'JSON', 'unlabelled'])
def test_json_and_fences_validate_without_mutating_input(wrapper):
    value = proposal()
    value['days'][0]['stops'][0]['stay_minutes'] = 90
    before = deepcopy(value)
    text = json.dumps(value, ensure_ascii=False)
    if wrapper != 'plain':
        text = '```' + ('' if wrapper == 'unlabelled' else wrapper) + '\n' + text + '\n```'
    assert looks_structured(text)
    result = parse_proposal(text, model())
    result['days'][0]['stops'][0]['name'] = '雷峰塔'
    assert value == before
    assert '建议停留90分钟' in render_proposal(before, 2)


@pytest.mark.parametrize('case', [
    'root_extra', 'schema_bool', 'schema_float', 'no_days', 'day_zero', 'day_bool',
    'day_outside', 'duplicate_day', 'day_extra', 'wrong_city', 'city_type',
    'no_stops', 'too_many_stops', 'stop_extra', 'coordinate', 'verified', 'route',
    'duplicate_alias', 'stay_bool', 'stay_float', 'stay_negative', 'stay_over_day',
    'stay_sum', 'html', 'url', 'private', 'city_name', 'station', 'empty_key',
    'assumption_html', 'assumption_url', 'assumption_type', 'too_many_assumptions',
    'duration_bool', 'duration_zero', 'total_cap', 'invalid_json', 'duplicate_key',
])
def test_untrusted_candidates_rejected_before_execution(case):
    value, current = proposal(), model()
    entry = value['days'][0]
    stop = entry['stops'][0]
    if case == 'root_extra': value['task_id'] = 'invented'
    elif case == 'schema_bool': value['schema_version'] = True
    elif case == 'schema_float': value['schema_version'] = 1.0
    elif case == 'no_days': value['days'] = []
    elif case == 'day_zero': entry['day'] = 0
    elif case == 'day_bool': entry['day'] = True
    elif case == 'day_outside': entry['day'] = 3
    elif case == 'duplicate_day': value['days'].append(deepcopy(entry))
    elif case == 'day_extra': entry['price'] = 0
    elif case == 'wrong_city': entry['city'] = '苏州'
    elif case == 'city_type': entry['city'] = ['杭州']
    elif case == 'no_stops': entry['stops'] = []
    elif case == 'too_many_stops': entry['stops'] += [{'name': '灵隐寺'}, {'name': '雷峰塔'}]
    elif case in ('stop_extra', 'coordinate', 'verified', 'route'):
        stop[{'stop_extra': 'poi_id', 'coordinate': 'lng', 'verified': 'verified', 'route': 'route'}[case]] = 1
    elif case == 'duplicate_alias': entry['stops'] = [{'name': '断桥'}, {'name': '断桥残雪'}]
    elif case == 'stay_bool': stop['stay_minutes'] = True
    elif case == 'stay_float': stop['stay_minutes'] = 90.0
    elif case == 'stay_negative': stop['stay_minutes'] = -1
    elif case == 'stay_over_day': stop['stay_minutes'] = 1441
    elif case == 'stay_sum':
        for item in entry['stops']: item['stay_minutes'] = 800
    elif case in ('html', 'url', 'private', 'city_name', 'station', 'empty_key'):
        stop['name'] = {'html': '<b>西湖</b>', 'url': 'https://example.test/西湖',
            'private': '我的住所', 'city_name': '杭州市', 'station': '杭州东高铁站', 'empty_key': '公园'}[case]
    elif case == 'assumption_html': value['assumptions'] = ['<script>bad</script>']
    elif case == 'assumption_url': value['assumptions'] = ['https://example.test']
    elif case == 'assumption_type': value['assumptions'] = [True]
    elif case == 'too_many_assumptions': value['assumptions'] *= 9
    elif case == 'duration_bool': current['duration_days'] = False
    elif case == 'duration_zero': current['duration_days'] = 0
    elif case == 'total_cap':
        current['duration_days'] = 3
        value['days'] = [{'day': day, 'city': '杭州', 'stops': [
            {'name': name} for name in ('西湖', '断桥', '灵隐寺')]} for day in (1, 2, 3)]
    elif case == 'invalid_json': value = '{"schema_version":1,"days":'
    elif case == 'duplicate_key': value = json.dumps(value).replace('"schema_version": 1', '"schema_version": 1,"schema_version": 1')
    with pytest.raises(ProposalError, match='^invalid structured itinerary proposal$'):
        parse_proposal(value, current)


def test_edit_scope_and_explicit_user_order_are_hard_constraints():
    current = model(day_stops={'2': {'stops': ['苏州', '苏州博物馆', '拙政园']}})
    value = proposal(2, '苏州市', ('苏州博物馆(本馆)', '拙政园'))
    normalized = parse_proposal(value, current, allowed_days=[2])
    assert normalized['days'][0]['city'] == '苏州'
    assert [item['name'] for item in normalized['days'][0]['stops']] == ['苏州博物馆', '拙政园']
    with pytest.raises(ProposalError): parse_proposal(value, current, allowed_days=[1])
    value['days'][0]['stops'].reverse()
    with pytest.raises(ProposalError): parse_proposal(value, current, allowed_days=[2])


def test_markdown_projection_cannot_turn_untrusted_assumptions_into_active_content():
    value = proposal(names=('苏州博物馆(本馆)',))
    value['assumptions'] = ['![outside](//public.example/image.png)', '**已核验**只是未确认文字']
    before = deepcopy(value)
    text = render_proposal(value, 1)
    assert '![outside](' not in text and '**已核验**' not in text
    assert r'\!\[outside\]\(' in text
    assert r'苏州博物馆\(本馆\)' in text
    assert value == before


def test_structured_execution_ignores_all_display_parsers(journey_provider, monkeypatch):
    current = model(duration_days=1, proposal=parse_proposal(proposal(), model()))
    def forbidden(*args): pytest.fail('Structured tools must not parse display text')
    monkeypatch.setattr(journey, '_candidate_names', forbidden)
    monkeypatch.setattr(journey, '_sections', forbidden)
    current['day_suggestions'] = {'1': {'text': '地点：雷峰塔 → 杭州博物馆'}}
    result = journey.build_journey(current, '地点：橘子洲 → 岳麓山')
    assert result['proposal_format'] == 'structured'
    assert result['days'][0]['requested_places'] == ['西湖', '断桥']
    assert result['coverage']['places_verified'] == 2 and result['coverage']['legs_verified'] == 1
    queries = [r['query']['keywords'][0] for r in journey_provider.requests if r['path'].endswith('/place/text')]
    assert queries == ['西湖', '断桥']


def test_missing_structured_day_is_partial_and_never_filled_from_prose(journey_provider):
    result = journey.build_journey(model(proposal=proposal()), '## 第2天\n地点：雷峰塔 → 杭州博物馆')
    assert result['coverage']['partial'] and result['coverage']['unplanned_days'] == 1
    assert result['days'][1]['requested_places'] == []
    assert not any('雷峰塔' in str(r['query']) for r in journey_provider.requests)


@pytest.mark.parametrize('bad', [None, [], {'schema_version': True, 'days': [], 'assumptions': []},
                               {'schema_version': 1, 'days': [{'day': 1}], 'assumptions': []}])
def test_malformed_saved_proposal_never_falls_back_to_prose(journey_provider, bad):
    result = journey.build_journey(model(proposal=bad), '## 第1天\n地点：西湖 → 断桥')
    assert result['proposal_format'] == 'invalid_structured'
    assert result['coverage']['partial'] and result['coverage']['unplanned_days'] == 2
    assert not journey_provider.requests


def test_server_invalidated_empty_proposal_remains_structured():
    assert execution_days(model()) is None
    assert execution_days(model(proposal={'schema_version': 1, 'days': [], 'assumptions': []})) == {}


def test_structured_enhanced_round_persists_candidates_tools_and_history(itinerary_chat):
    agent, provider, _, _ = itinerary_chat
    calls = set_generator(agent, lambda message: two_days())
    result = agent.chat_enhanced('synthetic-a', '杭州两日游', start_new=True)
    task = stored(agent, result.conversation_id)
    assert task['itinerary']['proposal'] == two_days()
    assert '仅输出JSON' in calls[0][1].application_instructions
    assert result.tool_result['itinerary']['proposal_format'] == 'structured'
    assert result.tool_result['itinerary']['coverage']['places_verified'] == 4
    assert 'schema_version' not in result.message and '建议停留' not in result.message
    history = ShortTermMemory(agent.short_term_memory.db_path).get_conversation_history(result.conversation_id)
    saved = history[-1]['metadata']['presentation']['tool_result']['itinerary']
    assert saved['days'][0]['places'] == result.tool_result['itinerary']['days'][0]['places']
    assert saved['proposal_format'] == 'structured' and saved['coverage']['unplanned_days'] == 0


def test_real_response_generator_and_final_prompt_keep_json_contract(itinerary_chat, monkeypatch):
    from types import SimpleNamespace
    from agent.response import ResponseGenerator
    from llm.client import build_chat_prompt
    agent, _, _, _ = itinerary_chat
    prompts = []
    class Transport:
        def chat(self, messages):
            prompts.append(messages)
            instruction = messages[1]
            assert instruction['role'] == 'system'
            assert all(token in instruction['content'] for token in ('仅输出JSON', 'schema_version', '禁止添加坐标'))
            assert messages[-1] == {'role': 'user', 'content': '杭州两日游'}
            return SimpleNamespace(content=json.dumps(two_days(), ensure_ascii=False), error=None)
    generator = ResponseGenerator()
    monkeypatch.setenv('LLM_MOCK', 'false')
    monkeypatch.setattr(generator, '_get_llm_client', lambda: Transport())
    generator._build_prompt = build_chat_prompt
    agent.response_generator = generator
    result = agent.chat_enhanced('synthetic-a', '杭州两日游', start_new=True)
    assert len(prompts) == 1
    assert stored(agent, result.conversation_id)['itinerary']['proposal'] == two_days()
    assert result.tool_result['itinerary']['coverage']['places_verified'] == 4


def test_structured_day_change_preserves_unaffected_plan_and_evidence(itinerary_chat):
    agent, provider, _, _ = itinerary_chat
    set_generator(agent, lambda message: proposal(2, '苏州', ('苏州博物馆', '拙政园')) if '第二天' in message else two_days())
    first = agent.chat_enhanced('synthetic-a', '杭州两日游', start_new=True)
    old = deepcopy(stored(agent, first.conversation_id))
    provider.requests.clear()
    second = agent.chat_enhanced('synthetic-a', '第二天改去苏州', first.conversation_id)
    task = stored(agent, first.conversation_id)
    assert task['task_id'] == old['task_id'] and task['version'] > old['version']
    assert task['itinerary']['proposal']['days'][0] == old['itinerary']['proposal']['days'][0]
    assert second.tool_result['itinerary']['days'][0] == first.tool_result['itinerary']['days'][0]
    assert second.tool_result['itinerary']['coverage']['reused_days'] == 1
    assert second.tool_result['itinerary']['days'][1]['requested_places'] == ['苏州博物馆', '拙政园']
    assert {q['keywords'] for path, q in provider.requests if path.endswith('place/text')} == {'苏州博物馆', '拙政园'}


@pytest.mark.parametrize('bad', [
    '{"schema_version":1,"days":[{"day":2,"city":"苏州","stops":[{"name":"拙政园","lng":120}]}]}',
    '## 第2天\n地点：苏州博物馆 → 拙政园',
])
def test_invalid_structured_edit_does_not_harvest_points_or_revive_old_day(itinerary_chat, bad):
    agent, provider, _, _ = itinerary_chat
    set_generator(agent, lambda message: bad if '第二天' in message else two_days())
    first = agent.chat_enhanced('synthetic-a', '杭州两日游', start_new=True)
    provider.requests.clear()
    second = agent.chat_enhanced('synthetic-a', '第二天改去苏州', first.conversation_id)
    view = second.tool_result['itinerary']
    assert view['proposal_format'] == 'invalid_structured'
    assert view['coverage']['partial'] and view['coverage']['unplanned_days'] == 1
    assert view['days'][0] == first.tool_result['itinerary']['days'][0]
    assert view['days'][1]['requested_places'] == [] and not provider.requests
    assert len(stored(agent, first.conversation_id)['itinerary']['proposal']['days']) == 1


def test_whole_city_change_clears_all_old_structured_candidates(itinerary_chat):
    agent, provider, _, _ = itinerary_chat
    def answer(message):
        if '不打算' not in message: return two_days()
        value = proposal(1, '苏州', ('苏州博物馆', '拙政园'))
        value['days'] += proposal(2, '苏州', ('拙政园',))['days']
        return value
    set_generator(agent, answer)
    first = agent.chat_enhanced('synthetic-a', '杭州两日游', start_new=True)
    provider.requests.clear()
    second = agent.chat_enhanced('synthetic-a', '我不打算去杭州了打算去苏州', first.conversation_id)
    saved = stored(agent, first.conversation_id)['itinerary']
    assert saved['base_city'] == '苏州'
    assert all(day['city'] == '苏州' for day in saved['proposal']['days'])
    assert second.tool_result['itinerary']['coverage']['reused_days'] == 0
    assert all(q['city'] == '苏州' for path, q in provider.requests if path.endswith('place/text'))
    assert '杭州' not in json.dumps(saved['proposal'], ensure_ascii=False)


def test_legacy_history_can_upgrade_edited_day_with_explicit_provenance(itinerary_chat):
    agent, provider, _, _ = itinerary_chat
    first = agent.chat_enhanced('synthetic-a', '杭州两日游', start_new=True)
    assert 'proposal' not in stored(agent, first.conversation_id)['itinerary']
    set_generator(agent, lambda message: proposal(2, '苏州', ('苏州博物馆', '拙政园')))
    provider.requests.clear()
    second = agent.chat_enhanced('synthetic-a', '第二天改去苏州', first.conversation_id)
    current = stored(agent, first.conversation_id)['itinerary']
    assert current['proposal_legacy_days'] == [1]
    assert second.tool_result['itinerary']['proposal_format'] == 'mixed_structured'
    assert second.tool_result['itinerary']['days'][0] == first.tool_result['itinerary']['days'][0]
    assert {q['keywords'] for path, q in provider.requests if path.endswith('place/text')} == {'苏州博物馆', '拙政园'}


def test_confirmation_keeps_structured_candidates_and_does_not_call_model(choices):
    agent, first, old, action = choices
    # Convert the isolated old-day fixture to a validated candidate while keeping
    # its real unresolved provider observation and versioned confirmation action.
    snapshot = agent._dialogue_store.load_for_update('synthetic-a', first.conversation_id)
    current = snapshot['task_envelopes']['travel']['itinerary']
    install_proposal(current, parse_proposal(proposal(names=('西湖博物馆', '断桥')), current))
    agent._dialogue_store.save('synthetic-a', first.conversation_id, snapshot)
    def forbidden(message): pytest.fail('POI confirmation must reuse candidate plan')
    set_generator(agent, forbidden)
    second = agent.chat_enhanced('synthetic-a', '确认第1天第1站：西湖博物馆(总馆)', first.conversation_id, plan_action=action)
    assert stored(agent, first.conversation_id)['itinerary']['proposal'] == current['proposal']
    assert second.tool_result['generation'] == 'reuse'
    assert second.tool_result['itinerary']['coverage']['places_verified'] == 2
    assert second.tool_result['itinerary']['days'][0]['places'][0]['selection_status'] == 'user_confirmed'


def test_duration_reduction_drops_out_of_range_structured_days(itinerary_chat):
    agent, _, _, _ = itinerary_chat
    set_generator(agent, lambda message: proposal(names=('西湖博物馆', '断桥')) if '一天' in message else two_days())
    first = agent.chat_enhanced('synthetic-a', '杭州两日游', start_new=True)
    second = agent.chat_enhanced('synthetic-a', '改成一天', first.conversation_id)
    current = stored(agent, first.conversation_id)['itinerary']
    assert current['duration_days'] == 1
    assert [entry['day'] for entry in current['proposal']['days']] == [1]
    assert len(second.tool_result['itinerary']['days']) == 1


def test_invalid_initial_json_is_not_rendered_or_executed(itinerary_chat):
    agent, provider, _, _ = itinerary_chat
    bad = two_days()
    bad['days'][0]['stops'][0]['verified'] = True
    set_generator(agent, lambda message: bad)
    result = agent.chat_enhanced('synthetic-a', '杭州两日游', start_new=True)
    assert not provider.requests
    assert result.tool_result['generation'] == 'rule'
    assert result.tool_result['itinerary']['coverage']['partial']
    assert result.tool_result['itinerary']['proposal_format'] == 'invalid_structured'
    assert 'schema_version' not in result.message and '西湖博物馆' not in result.message
