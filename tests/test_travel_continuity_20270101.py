"""Synthetic, provider-free pending-stop regressions for the public itinerary flow."""
from copy import deepcopy
import logging
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from agent.domain_execution import DomainInvocation, run_domain
from agent.intent import IntentRecognizer
from agent.routing import DemandInterpreter, advance_state
from agent.travel import journey
from agent.travel.handler import ItineraryHandler, ItineraryServices
from agent.travel.itinerary import itinerary_turn
from agent.travel.itinerary_plan_check import expected_choice_wait
from agent.travel.request import TravelRequest
from agent.travel.selection import first_pending_stop, selection_demand
from agent.turn_runtime import report_ready

SCOPE = dict(user_id='synthetic-a', conversation_id='trip')
REQUEST = TravelRequest(kind='itinerary', origin='西安北站', origin_kind='place',
                        destination='西安', city='西安', days=1)


def task(state):
    return state['task_envelopes']['travel']


def route(state, text):
    return itinerary_turn(state, text, **SCOPE)


def step(state, demand):
    state = advance_state(state, demand, demand.message)
    generate = Mock(return_value='')
    services = ItineraryServices(lambda *_: state, lambda *_: {}, lambda *_: [],
                                 generate, lambda *_: '', SimpleNamespace, logging.getLogger())
    handler = ItineraryHandler(services, REQUEST)
    result = run_domain(handler, DomainInvocation(**SCOPE, message=demand.message))
    generate.assert_not_called()
    task(state)['itinerary'] = result._itinerary_model
    return state, result


@pytest.fixture
def pending(monkeypatch):
    monkeypatch.setenv('GAODE_API_KEY', 'synthetic')
    calls = []
    names = ['合成公园', '合成博物馆', '待核广场']
    def request(self, path, params):
        name = params.get('keywords', '')
        calls.append(name or path)
        allowed = names[:2] + ['大唐芙蓉园']
        points = []
        if name in allowed:
            i = allowed.index(name) + 1
            points.append(dict(id=f'p{i}', name=name, cityname='西安市', adcode='610113',
                               type='风景名胜', location=f'{i},0'))
        return dict(status='1', pois=points)
    monkeypatch.setattr(journey._Budget, 'request', request)
    goal = '从西安北站出发，西安一日游'
    proposal = dict(schema_version=1, days=[dict(day=1, city='西安',
                                                stops=[dict(name=name) for name in names])])
    model = dict(schema_version=1, duration_days=1, base_city='西安',
                 origin=REQUEST.origin, origin_kind='place', trip_scope='onsite',
                 proposal=proposal, day_stops={}, day_suggestions={})
    model['journey'] = journey.build_journey(dict(model, task_id='tx', task_version=2,
        choice_first=True, user_constraint_text=goal), '')
    t = dict(**SCOPE, domain='travel', task_id='tx', version=2, goal=goal, updates=[],
             status='active', task_kind='itinerary', itinerary=model, request_state=REQUEST.as_dict())
    state = dict(active_domain='travel', task_envelopes={'travel': t}, last_requests={'travel': goal})
    for i in (1, 2):
        action = dict(type='travel_place', task_id='tx', task_version=task(state)['version'],
                      day=1, place_index=i, poi_id=f'p{i}')
        state, _ = step(state, selection_demand(state, action, **SCOPE))
    calls.clear()
    return state, calls


def test_named_empty_stop_is_not_a_confirmation_or_report(pending):
    state, calls = pending
    state, result = step(state, route(state, '第1天第3站改为：大唐不夜城'))
    j = task(state)['itinerary']['journey']
    info = result.personalization_info['domain_execution']
    assert calls == ['大唐不夜城']
    assert j['days'][0]['requested_places'][-1] == '大唐不夜城'
    assert j['choice_progress']['confirmed'] == 2
    assert info['observations'][-1]['next'] == dict(day=1, place_index=3, action='verify_stop')
    assert info['validation']['status'] == 'partial'
    assert not expected_choice_wait(j, info['validation']['problems'])
    assert result.personalization_info['itinerary_plan']['user_confirmation']['status'] != 'pending'
    assert not report_ready(result)
    assert '大唐不夜城' in result.message and '补充景点全名' not in result.message
    assert '大唐不夜城' in route(state, '继续').question
    for msg in ['第1天第3站改为：大唐不夜城', '大唐不夜城', '不夜城']:
        repeated = route(state, msg)
        assert repeated and repeated.act == 'clarify' and '大唐不夜城' in repeated.question
        assert advance_state(state, repeated, msg)['task_envelopes'] == state['task_envelopes']
    assert calls == ['大唐不夜城']
    _, retried = step(state, route(state, '重新核验本站'))
    assert calls == ['大唐不夜城', '大唐不夜城'] and '大唐不夜城' in retried.message


@pytest.mark.parametrize('text', ['现在把第1天第3站改为“大唐不夜城”', '请把第1天第3站改为大唐不夜城',
                                  '第1天第3站改为"大唐不夜城"', '这站换成「大唐不夜城」',
                                  '第三站换成大唐不夜城', '大唐不夜城'])
def test_only_pending_position_changes(pending, text):
    state, calls = pending
    decision = route(state, text)
    assert decision and decision.itinerary_change.get('op') == 'replace_pending_stop'
    assert decision.itinerary_change['name'] == '大唐不夜城'
    next_state, _ = step(state, decision)
    t = task(next_state)
    assert t['version'] == 5
    assert t['itinerary']['confirmed_places'] == task(state)['itinerary']['confirmed_places']
    assert t['itinerary']['journey']['days'][0]['requested_places'] == ['合成公园', '合成博物馆', '大唐不夜城']
    assert calls == ['大唐不夜城']


@pytest.mark.parametrize('text', ['请把第1天第1站改为大唐不夜城', '如果第1天第3站改为大唐不夜城',
                                  '把第1天第3站改为大唐不夜城，之后去西湖', '“第1天第3站改为大唐不夜城”',
                                  '去车站怎么走', '我住南京', '我今天不去大唐不夜城', '什么是碳普惠？'])
def test_scope_guard_does_not_convert_ambiguous_turn_into_an_edit(pending, text):
    state, _ = pending
    d = route(state, text)
    assert not d or not d.itinerary_change
    assert itinerary_turn(state, '大唐不夜城', user_id='synthetic-b', conversation_id='trip') is None


@pytest.mark.parametrize('text', ['记录这个问题，无法正确组装上下文。', '记录本次对话，上下文异常',
                                  '请暂停行程，先记录一个问题', '帮我反馈：第三站已经说过了，别再问了'])
def test_feedback_and_resume_preserve_evidence_without_new_calls(pending, text):
    state, calls = pending
    state, _ = step(state, route(state, '第1天第3站改为：大唐不夜城'))
    original = deepcopy(task(state))
    calls.clear()
    d = route(state, text)
    assert d and d.act == 'clarify' and d.relation == 'interrupt' and '没有自动提交' in d.question
    paused = advance_state(state, d, text)
    assert task(paused)['status'] == 'paused' and task(paused)['version'] == original['version']
    assert task(paused)['itinerary'] == original['itinerary']
    resume = DemandInterpreter(IntentRecognizer()).understand('继续行程', paused)
    assert resume.relation == 'resume'
    resumed, answer = step(paused, resume)
    j = task(resumed)['itinerary']['journey']
    assert not calls and '大唐不夜城' in answer.message
    assert j['task_version'] == task(resumed)['version']
    assert j['days'] == original['itinerary']['journey']['days']
    assert first_pending_stop(j) == dict(day=1, place_index=3)


def test_valid_address_still_requires_exact_current_proof(pending, monkeypatch):
    state, calls = pending
    state, answer = step(state, route(state, '第1天第3站改为：大唐芙蓉园'))
    assert answer.personalization_info['domain_execution']['observations'][0]['next']['action'] == 'confirm_stop'
    assert not report_ready(answer)
    action = dict(type='travel_place', task_id='tx', task_version=5, day=1, place_index=3, poi_id='p3')
    for altered in [dict(action, task_version=4), dict(action, poi_id='not-present'),
                    dict(action, place_index=1, poi_id='p1')]:
        with pytest.raises(ValueError):
            selection_demand(state, altered, **SCOPE)
    with pytest.raises(ValueError):
        selection_demand(state, action, user_id='other-owner', conversation_id='trip')
    decision = selection_demand(state, action, **SCOPE)
    approved = advance_state(state, decision, decision.message)
    with pytest.raises(ValueError):
        selection_demand(approved, action, **SCOPE)
    with pytest.raises(ValueError):
        selection_demand(state, dict(type='travel_place_batch', task_id='tx', task_version=5,
            choices=[dict(day=1, place_index=3, poi_id='p3')] * 2), **SCOPE)
    j = task(state)['itinerary']['journey']
    j['days'][0]['observed_at'] -= 1801
    with pytest.raises(ValueError):
        selection_demand(state, action, **SCOPE)
    assert calls == ['大唐芙蓉园']


def test_ce_1_1_cross_city_anchor_drift_freezes_prior_and_invalidates_downstream():
    """CE-1.1: Prior explicit-city day stays frozen; old-anchor legs & biased downstream stops invalidate."""
    from agent.travel.itinerary import apply_itinerary_change
    day1_place = dict(place_index=1, id='nj1', name='南京博物院', city='南京', status='verified',
                      selection_status='user_confirmed', provenance='user_confirmation')
    day2_place = dict(place_index=1, id='nj2', name='夫子庙', city='南京', status='verified',
                      selection_status='user_confirmed', provenance='user_confirmation')
    day3_place = dict(place_index=1, id='nj3', name='中山公园', city='南京', status='verified',
                      selection_status='user_confirmed', provenance='user_confirmation')
    old_leg = dict(origin='nj2', destination='nj2b', status='verified', carbon_kg=1.23)
    day1_leg = dict(origin='nj1', destination='nj1b', status='verified', carbon_kg=0.45)
    journey_data = dict(
        task_id='trip-drift', task_version=3,
        days=[
            dict(day=1, city='南京', places=[day1_place], legs=[day1_leg], requested_places=['南京博物院'], unresolved_places=[]),
            dict(day=2, city='南京', places=[day2_place], legs=[old_leg], requested_places=['夫子庙'], unresolved_places=[]),
            dict(day=3, city='南京', places=[day3_place], legs=[old_leg], requested_places=['中山公园'], unresolved_places=[]),
        ],
        transfers=[dict(origin='nj2', destination='h1', carbon_kg=0.8)],
        connections=[dict(day=2, carbon_kg=0.9)],
    )
    model = dict(
        schema_version=1, duration_days=3, base_city='南京',
        day_stops={'1': {'stops': ['南京', '南京博物院'], 'source': 'user_update'},
                   '3': {'stops': ['中山公园'], 'source': 'user_update'}},
        day_suggestions={'1': {'text': 'Day 1', 'source': 'assistant_proposal'},
                         '2': {'text': 'Day 2', 'source': 'assistant_proposal'},
                         '3': {'text': 'Day 3', 'source': 'assistant_proposal'}},
        confirmed_places={'1': {'1': day1_place}, '2': {'1': day2_place}, '3': {'1': day3_place}},
        journey=journey_data, patches=[], invalidated_days=[],
    )
    task_env = dict(**SCOPE, domain='travel', status='active', task_id='trip-drift', version=3,
                    goal='南京三日游', itinerary=model)
    patch = dict(op='set_day_stops', day_index=2, stops=['苏州', '拙政园'],
                 base_task_id='trip-drift', base_version=3, **SCOPE)
    updated = apply_itinerary_change(task_env, patch)
    new_model = updated['itinerary']
    # Day 1 stays frozen (confirmed + legs + carbon intact, not invalidated)
    assert 1 not in new_model['invalidated_days']
    assert new_model['confirmed_places']['1']['1']['name'] == '南京博物院'
    assert new_model['journey']['days'][0]['legs'] == [day1_leg]
    # Day 2 (edited anchor) and Day 3 (downstream same-name stop lacking explicit city) are invalidated
    assert 2 in new_model['invalidated_days'] and 3 in new_model['invalidated_days']
    assert '2' not in new_model['confirmed_places'] and '3' not in new_model['confirmed_places']
    assert new_model['journey']['days'][1]['legs'] == []
    assert new_model['journey']['days'][2]['legs'] == []
    assert 'transfers' not in new_model['journey'] and 'connections' not in new_model['journey']


def test_ce_1_2_late_slow_query_and_retry_cannot_overwrite_resolved_stop(pending, tmp_path):
    """CE-1.2: Monotonic version + CAS/idempotency blocks late callbacks and retries after resolution."""
    from agent.routing import DialogueStateStore
    from agent.routing.state_version import StateConflict
    state, calls = pending
    db = DialogueStateStore(tmp_path / 'ce12.db')
    db.save(SCOPE['user_id'], SCOPE['conversation_id'], state)
    # Slow query snapshot taken at version before resolution
    stale_snapshot = db.load_for_update(SCOPE['user_id'], SCOPE['conversation_id'])
    # Meanwhile stop 3 resolves to 大唐芙蓉园
    live = db.load_for_update(SCOPE['user_id'], SCOPE['conversation_id'])
    resolved_state, _ = step(live, route(live, '第1天第3站改为：大唐芙蓉园'))
    db.save(SCOPE['user_id'], SCOPE['conversation_id'], resolved_state)
    resolved_version = task(resolved_state)['version']
    assert calls == ['大唐芙蓉园']
    # Late slow-query write must fail with StateConflict
    with pytest.raises(StateConflict):
        db.save(SCOPE['user_id'], SCOPE['conversation_id'], stale_snapshot)
    # Timeout retry '重新核验本站' after stop is already selectable (confirm_stop) triggers zero extra map calls
    calls.clear()
    retry_decision = route(resolved_state, '重新核验本站')
    assert retry_decision is None
    assert calls == []
    # Stale replace_pending_stop with old version is rejected
    with pytest.raises(ValueError):
        from agent.travel.itinerary import apply_itinerary_change
        apply_itinerary_change(task(resolved_state), dict(
            op='replace_pending_stop', day_index=1, place_index=3, name='回民街',
            base_task_id=task(resolved_state)['task_id'], base_version=resolved_version - 1, **SCOPE))
    assert task(db.load(SCOPE['user_id'], SCOPE['conversation_id']))['version'] == resolved_version


def test_ce_1_3_clarify_interjection_new_trip_switch_and_cross_user_isolation(pending):
    """CE-1.3: Interjection zero side-effects; new trip unbinds old task; cross-user zero leakage."""
    state, calls = pending
    # 1. Unrelated interjection during active travel intake leaves slot untouched
    intake_state = deepcopy(state)
    intake_state['travel_intake'] = {'active': True, 'field': 'days', 'queue': ['days', 'origin'], 'collected': {}}
    intake_state['expected_slot'] = 'days'
    interp = DemandInterpreter(IntentRecognizer())
    interject = interp.understand('什么是碳普惠？', intake_state)
    assert interject.domain == 'general'
    after_interject = advance_state(intake_state, interject, '什么是碳普惠？')
    assert after_interject.get('travel_intake') == intake_state['travel_intake']
    assert calls == []
    # 2. Explicit new trip creates a brand-new task_id without mixing old西安 stops
    old_tid = task(state)['task_id']
    new_demand = interp.understand('另一趟行程，去杭州玩2天', state)
    switched = advance_state(state, new_demand, '另一趟行程，去杭州玩2天')
    new_task = task(switched)
    assert new_task['task_id'] != old_tid
    assert new_task['itinerary']['base_city'] == '杭州'
    assert not new_task['itinerary'].get('confirmed_places')
    # Old task selection lease is rejected against new task
    with pytest.raises(ValueError):
        selection_demand(switched, dict(type='travel_place', task_id=old_tid,
                                        task_version=task(state)['version'], day=1, place_index=3, poi_id='p3'), **SCOPE)
    # 3. Cross-user callback with same conversation_id is rejected
    with pytest.raises(ValueError):
        selection_demand(state, dict(type='travel_place', task_id=old_tid,
                                     task_version=task(state)['version'], day=1, place_index=3, poi_id='p3'),
                         user_id='synthetic-b', conversation_id=SCOPE['conversation_id'])
