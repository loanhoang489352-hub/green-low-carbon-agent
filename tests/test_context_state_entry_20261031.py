"""Business-state regressions through deployed-style enhanced chat and Skills."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from tests.test_experience_chat_entry_20261028 import chat
from tests.test_itinerary_map_entry_20261029 import itinerary_chat
from agent.routing.demand import Demand, advance_state
from agent.routing.task_context import bind_task_owners
from agent.travel.state import tool_context_for_task
from agent.travel.request import parse_travel_request
from agent.energy.task_state import record_priority, priority_overlay
from user_profile.conversation_facts import extract_priority_preference


def owned_route(text='从杭州站到西湖怎么走'):
    state = advance_state({}, Demand(domain='travel', act='plan', intent='travel_planning',
                                     relation='new', message=text), text)
    return bind_task_owners(state, 'alice', 'chat-a')


@pytest.mark.parametrize('prefix', ['', '我周末要', '我周末打算', '这周末我想去', '请给我规划'])
def test_city_is_normalized_before_any_map_query(prefix):
    parsed = parse_travel_request(prefix + '杭州两日游')
    assert parsed.city == '杭州'
    assert parsed.days == 2


def test_reply_origin_and_hotel_preserves_actual_itinerary_and_map(itinerary_chat):
    agent, provider, contexts, old = itinerary_chat
    goal = '我周末要杭州两日游给我规划详细计划'
    first = agent.chat_enhanced('synthetic-a', goal, start_new=True)
    before = agent._dialogue_store.load('synthetic-a', first.conversation_id)['task_envelopes']['travel']
    assert first.tool_result['itinerary']['coverage']['places_verified'] == 4
    reply = agent.chat_enhanced('synthetic-a', '我从上海虹桥站出发，住宿你推荐', first.conversation_id)
    after = agent._dialogue_store.load('synthetic-a', first.conversation_id)['task_envelopes']['travel']
    assert after['task_id'] == before['task_id'] and after['goal'] == goal
    assert after['request_state']['origin'] == '上海虹桥站'
    assert after['request_state']['accommodation_request'] == 'recommend'
    assert after['itinerary']['origin'] == '上海虹桥站'
    assert after['itinerary']['duration_days'] == 2
    assert reply.tool_result['request_kind'] == 'itinerary'
    assert reply.tool_result['itinerary']['coverage']['places_verified'] == 4
    # An intercity origin opens the choice card. It may add alternatives and
    # defer unconfirmed routes, but must keep all four verified public places.
    after_days = reply.tool_result['itinerary']['days']
    first_days = first.tool_result['itinerary']['days']
    def identities(days):
        return [(d['day'], d['city'], d['requested_places'], [
            (p['id'], p['name'], p['lng'], p['lat'], p['status'], p['place_index'])
            for p in d['places']]) for d in days]
    assert identities(after_days) == identities(first_days)
    assert reply.tool_result['itinerary']['choice_stage'] == 'stop'
    assert not after['itinerary'].get('confirmed_places')
    assert '需要知道 **出发地** 和 **目的地**' not in reply.message
    # The current intercity flow may geocode the two supplied public endpoints,
    # but must not replace either with the device location.
    for url, query in old.requests:
        assert '/v3/geocode/geo?' in url
        assert query['address'][0] in {'上海虹桥站', '杭州'}
        assert not {'location', 'origin', 'destination', 'lng', 'lat'}.intersection(query)


def test_short_route_followup_and_mode_edit_use_state_not_history(chat):
    agent, provider = chat
    first = agent.chat_enhanced('synthetic-a', '从长沙南站到橘子洲怎么走', start_new=True)
    cid = first.conversation_id
    task = agent._dialogue_store.load('synthetic-a', cid)['task_envelopes']['travel']
    assert task['request_state']['origin'] == '长沙南站'
    # Force a fresh STM reader and no relevant historical message projection.
    agent._recent_conversation_history = lambda *a, **kw: []
    followup = agent.chat_enhanced('synthetic-a', '给我绿色低碳方案', cid)
    current = agent._dialogue_store.load('synthetic-a', cid)['task_envelopes']['travel']
    assert current['task_id'] == task['task_id']
    assert current['request_state']['destination'] == '橘子洲'
    assert followup.tool_result['routes']
    assert provider.transit()
    changed = agent.chat_enhanced('synthetic-a', '只坐公交', cid)
    current = agent._dialogue_store.load('synthetic-a', cid)['task_envelopes']['travel']
    assert current['request_state']['mode'] == 'transit'
    assert changed.tool_result['routes']


def test_legal_jev_plan_continue_does_not_replace_task():
    state = owned_route()
    before = deepcopy(state['task_envelopes']['travel'])
    text = '给我绿色低碳出行方案'
    state = advance_state(state, Demand(domain='travel', act='plan', intent='travel_planning',
                                       relation='continue', message=text, source='jev'), text)
    task = state['task_envelopes']['travel']
    assert task['task_id'] == before['task_id'] and task['goal'] == before['goal']
    assert task['request_state']['origin'] == '杭州站'
    assert state['last_requests']['travel'] == before['goal']


def test_explicit_new_route_is_not_merged_with_old_trip():
    state = owned_route()
    old_id = state['task_envelopes']['travel']['task_id']
    text = '从北京西站到国贸怎么走'
    state = advance_state(state, Demand(domain='travel', act='plan', intent='travel_planning',
                                       relation='continue', message=text), text)
    assert state['task_envelopes']['travel']['task_id'] != old_id
    assert state['task_envelopes']['travel']['request_state']['origin'] == '北京西站'


def test_replan_existing_route_preserves_endpoints():
    from agent.travel.state import continuation_demand
    state = owned_route()
    old = state['task_envelopes']['travel']['task_id']
    demand = continuation_demand(state, '重新规划低碳方案')
    assert demand is not None
    state = advance_state(state, demand, demand.message)
    assert state['task_envelopes']['travel']['task_id'] == old
    assert state['task_envelopes']['travel']['request_state']['destination'] == '西湖'


@pytest.mark.parametrize('text', ['如果我从上海站出发呢', '我朋友从上海站出发', '不要从上海站出发', '上次我从上海站出发'])
def test_noncommittal_message_cannot_update_route(text):
    state = owned_route()
    before = deepcopy(state['task_envelopes'])
    state = advance_state(state, Demand(domain='travel', act='update', intent='travel_planning',
                                       relation='continue', message=text), text)
    assert state['task_envelopes'] == before


def test_dispatcher_fills_known_slots_and_rejects_other_session():
    from agent.tool_dispatcher import _prepare_arguments
    from agent.tools.extended import TravelPlanningTool
    state = owned_route()
    task = tool_context_for_task(state, user_id='alice', conversation_id='chat-a')
    context = {'user_id': 'alice', 'conversation_id': 'chat-a', 'travel_task': task}
    args = _prepare_arguments(TravelPlanningTool(), {'origin': 'wrong', 'destination': 'wrong'}, context)
    assert args['origin'] == '杭州站' and args['destination'] == '西湖'
    assert _prepare_arguments(TravelPlanningTool(), {}, context)['origin'] == '杭州站'
    with pytest.raises(ValueError):
        _prepare_arguments(TravelPlanningTool(), {}, {**context, 'conversation_id': 'chat-b'})
    with pytest.raises(ValueError):
        _prepare_arguments(TravelPlanningTool(), {}, {**context, 'task_version': task['version'] + 1})


def test_skill_uses_same_bound_state_and_does_not_guess_current_location(monkeypatch):
    from agent.skills.builtin import LowCarbonTravelSkill
    from agent.skills.skill import SkillContext
    from agent.tools import extended
    calls = []
    class Tool:
        def execute(self, **kwargs):
            calls.append(kwargs)
            return SimpleNamespace(success=True, data={})
    monkeypatch.setattr(extended, 'TravelPlanningTool', Tool)
    task = tool_context_for_task(owned_route(), user_id='alice', conversation_id='chat-a')
    result = LowCarbonTravelSkill().execute(SkillContext(user_id='alice', conversation_id='chat-a',
        message='', metadata={'travel_task': task}))
    assert result.success and calls[-1]['origin'] == '杭州站' and calls[-1]['destination'] == '西湖'
    calls.clear()
    missing = LowCarbonTravelSkill().execute(SkillContext(user_id='alice', message='西湖'))
    assert not missing.success and not calls


@pytest.mark.parametrize(('text', 'expected'), [
    ('节能建议保持舒适优先', 'comfort'), ('节能建议少折腾优先', 'easy'),
    ('节能建议省钱优先', 'money'), ('我更重视舒适', 'comfort'),
    ('不要舒适优先', None), ('如果舒适优先呢', None), ('朋友说舒适优先', None),
    ('“节能建议保持舒适优先”这个按钮是什么', None), ('舒适优先，省钱优先', None),
])
def test_one_parser_respects_explicit_priority_and_context(text, expected):
    from user_profile.domain_mining import extract_household_patch
    assert extract_priority_preference(text) == expected
    assert extract_household_patch(text).get('priority') == expected


@pytest.mark.parametrize('soft', [True, False])
def test_comfort_changes_actual_plan_then_survives_stale_profile_on_resume(chat, monkeypatch, soft):
    agent, _ = chat
    monkeypatch.setenv('GREEN_AGENT_COMFORT_SOFT_PREF', 'true' if soft else 'false')
    monkeypatch.setenv('ENERGY_LLM_EXPLANATION', 'false')
    agent.profile_manager.update_profile('synthetic-a', {'behavior_profile': {'home_energy_usage': {
        'family_size': 3, 'city': 'beijing', 'home_size_sqm': 90, 'monthly_electricity_bill': 180,
        'appliances': ['ac', 'electric_water_heater', 'fridge', 'washer'], 'priority': 'easy',
        'uses_gas': False, 'ac_temp_setting': 24,
    }}})
    first = agent.chat_enhanced('synthetic-a', '先给我家庭节能规划', start_new=True)
    second = agent.chat_enhanced('synthetic-a', '节能建议保持舒适优先', first.conversation_id)
    assert first.personalization_info['energy_plan']['profile_snapshot']['priority'] == 'easy'
    plan = second.personalization_info['energy_plan']
    assert plan['profile_snapshot']['priority'] == 'comfort'
    assert '保持舒适优先' in second.message
    if not soft:
        assert 'ac_temp_up_1c' not in {a['id'] for a in plan['actions']}
    else:
        # An explicit exclusion, unlike a ranking priority, is a hard constraint.
        correction = agent.chat_enhanced('synthetic-a', '保持舒适优先，别调高空调温度', first.conversation_id)
        corrected = correction.personalization_info['energy_plan']
        assert 'ac_temp_up_1c' not in {a['id'] for a in corrected['actions']}
    state = agent._dialogue_store.load('synthetic-a', first.conversation_id)
    assert priority_overlay(state, user_id='synthetic-a', conversation_id=first.conversation_id) == {'priority': 'comfort'}
    assert priority_overlay(state, user_id='synthetic-b', conversation_id=first.conversation_id) == {}
    # Simulate an old canonical projection; this session's explicit requirement wins.
    agent.profile_manager.update_profile('synthetic-a', {'behavior_profile': {'home_energy_usage': {'priority': 'easy'}}})
    resumed = agent._handle_energy_planning('synthetic-a', '家庭节能规划', first.conversation_id, None,
                                           apply_message_hints=False, llm_truly_available=False)
    assert resumed.personalization_info['energy_plan']['profile_snapshot']['priority'] == 'comfort'


def test_core_command_supplies_conversation_and_task_to_skill(chat, monkeypatch):
    from agent import skills
    agent, _ = chat
    first = agent.chat_enhanced('synthetic-a', '从长沙南站到橘子洲怎么走', start_new=True)
    seen = []
    class Skill:
        def execute(self, context):
            seen.append(context)
            return SimpleNamespace(success=True, data={'summary': 'public synthetic skill output'})
    monkeypatch.setattr(skills, 'get_skill_executor', lambda: SimpleNamespace(get=lambda name: Skill()))
    agent.chat_enhanced('synthetic-a', '/skill low_carbon_travel', first.conversation_id)
    assert seen[-1].conversation_id == first.conversation_id and seen[-1].message == ''
    assert seen[-1].metadata['travel_task']['origin'] == '长沙南站'
    fresh = agent.chat_enhanced('synthetic-a', '/skill low_carbon_travel', start_new=True)
    assert fresh.conversation_id != first.conversation_id
    assert 'travel_task' not in seen[-1].metadata


def test_old_overwritten_itinerary_is_recovered_on_demand_without_new_session(itinerary_chat):
    agent, _, _, _ = itinerary_chat
    first = agent.chat_enhanced('synthetic-a', '我周末要杭州两日游', start_new=True)
    state = agent._dialogue_store.load('synthetic-a', first.conversation_id)
    task = state['task_envelopes']['travel']
    task.update(goal='我从上海虹桥站出发，住宿你推荐', updates=[])
    for key in ('request_state', 'itinerary', 'task_kind'):
        task.pop(key, None)
    state['last_decision'] = {'domain': 'travel', 'act': 'plan', 'relation': 'continue'}
    agent._dialogue_store.save('synthetic-a', first.conversation_id, state)
    agent.short_term_memory.add_messages(first.conversation_id, [
        {'role': 'user', 'content': task['goal']}, {'role': 'assistant', 'content': '旧版本缺参回复'},
    ], user_id='synthetic-a')
    reply = agent.chat_enhanced('synthetic-a', '给我绿色低碳方案', first.conversation_id)
    saved = agent._dialogue_store.load('synthetic-a', first.conversation_id)['task_envelopes']['travel']
    assert saved['restored_from_session_history']
    assert saved['request_state']['origin'] == '上海虹桥站'
    assert saved['request_state']['city'] == '杭州'
    assert reply.tool_result['request_kind'] == 'itinerary'


@pytest.mark.parametrize('boundary', ['取消', '另开新行程', '现在从公司到公园怎么走'])
def test_legacy_recovery_stops_at_task_boundaries(boundary):
    from agent.travel.state import recover_legacy_task
    state = owned_route()
    task = state['task_envelopes']['travel']
    task.update(goal='我从上海站出发，住宿你推荐', updates=[])
    task.pop('request_state')
    state['recent'] = [
        {'role': 'user', 'content': '杭州两日游'},
        {'role': 'user', 'content': boundary},
        {'role': 'user', 'content': task['goal']},
    ]
    state['last_decision'] = {'domain': 'travel', 'relation': 'continue'}
    before = deepcopy(state)
    assert recover_legacy_task(state, user_id='alice', conversation_id='chat-a') == before


def test_legacy_energy_text_constraint_is_used_only_inside_its_own_session():
    state = {'active_domain': 'energy', 'task_envelopes': {'energy': {
        'status': 'active', 'task_id': 'public-task', 'version': 2,
        'user_id': 'alice', 'conversation_id': 'chat-a', 'updates': ['节能建议保持舒适优先'],
    }}}
    assert priority_overlay(state, user_id='alice', conversation_id='chat-a') == {'priority': 'comfort'}
    assert priority_overlay(state, user_id='alice', conversation_id='chat-b') == {}


def test_itinerary_mode_constraint_controls_actual_route_results(itinerary_chat):
    agent, provider, _, _ = itinerary_chat
    first = agent.chat_enhanced('synthetic-a', '杭州两日游', start_new=True)
    provider.requests.clear()
    result = agent.chat_enhanced('synthetic-a', '只坐公交', first.conversation_id)
    assert result.tool_result['itinerary']['coverage']['legs_verified'] == 2
    state = agent._dialogue_store.load('synthetic-a', first.conversation_id)
    assert state['task_envelopes']['travel']['request_state']['mode'] == 'transit'
    for day in result.tool_result['itinerary']['days']:
        for leg in day['legs']:
            assert leg['routes'] and all(route['type'] in ('公交', '地铁', '公交+地铁') for route in leg['routes'])
