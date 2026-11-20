"""The task gate's concrete city-with-duration failure and bounded counterexamples."""
from copy import deepcopy
import pytest

from agent.routing.demand import Demand, advance_state
from agent.travel.state import explicit_new, extract_patch
from tests.test_agent_experience_20261031 import trip


@pytest.mark.parametrize('text,days', [('我不去杭州了，改去苏州一日游', 1),
    ('目的地改为苏州3日游', 3), ('改去苏州市两日游', 2), ('不去杭州了改去苏州', 2)])
def test_explicit_city_duration_correction_keeps_task_and_clears_all_old_artifacts(text, days):
    state = trip(); old = deepcopy(state['task_envelopes']['travel'])
    assert not explicit_new(text)
    changed = advance_state(state, Demand(domain='travel', act='update', relation='continue',
        intent='travel_planning', message=text), text)['task_envelopes']['travel']
    assert changed['task_id'] == old['task_id'] and changed['version'] > old['version']
    request, model = changed['request_state'], changed['itinerary']
    assert request['city'] == model['base_city'] == '苏州'
    assert request['days'] == model['duration_days'] == days
    assert request['origin'] == old['request_state']['origin']
    assert not any(model.get(key) for key in ('day_stops', 'day_suggestions', 'journey', 'proposal', 'confirmed_places'))


@pytest.mark.parametrize('text', ['如果改去苏州一日游', '朋友改去苏州一日游', '“改去苏州一日游”',
    '改去苏州一日游可以吗', '不想改去苏州一日游', '第二天改去苏州一日游',
    '改去苏州博物馆一日游', '改去苏州0日游', '改去苏州91日游', '目的地改为明天', '改去目的地'])
def test_noncommittal_day_or_unknown_place_does_not_replace_whole_city(text):
    assert 'city' not in extract_patch(text, {'kind': 'itinerary'})


@pytest.mark.parametrize('text', ['苏州一日游', '另开一趟苏州一日游', '新行程：苏州两日游', '从上海站到苏州站怎么走'])
def test_complete_new_request_without_correction_or_explicit_new_stays_new(text):
    assert explicit_new(text)


@pytest.mark.parametrize('text', ['目的地改为明天', '改去目的地'])
def test_incomplete_replacement_is_not_a_new_trip_and_does_not_crash(text):
    assert explicit_new(text) is False
