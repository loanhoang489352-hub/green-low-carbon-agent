"""Holdout-style synthetic route checks; no map or model access."""
from copy import deepcopy

from agent.travel.plan_check import check_plan


def _data():
    routes = [
        {'type': '公交+地铁', 'distance_km': 8.0, 'duration_min': 25,
         'score': .8, 'recommendation_eligible': True},
        {'type': '骑行', 'distance_km': 7.0, 'duration_min': 28,
         'score': .9, 'recommendation_eligible': True},
        {'type': '自驾', 'distance_km': 10.0, 'duration_min': 20,
         'score': .4, 'recommendation_eligible': True},
    ]
    return {'routes': routes, 'recommended': routes[1], 'weather': {'weathercode': 0}}


def test_successful_ranked_route_remains_valid():
    assert check_plan(_data()).status == 'complete'


def test_rain_excludes_cycling_even_when_it_has_highest_score():
    value = _data()
    value['weather'] = {'weathercode': 65}
    result = check_plan(value)
    assert result.status == 'partial'
    assert result.problems == ('recommendation_ineligible',)
    assert result.eligible_indexes == (0, 2)


def test_preview_only_combination_cannot_be_recommended():
    value = _data()
    value['routes'][1]['composition'] = {'status': 'derived_from_provider'}
    value['routes'][1]['recommendation_eligible'] = False
    assert 'recommendation_ineligible' in check_plan(value).problems


def test_lower_scored_choice_is_detected_without_changing_provider_data():
    value = _data()
    value['recommended'] = value['routes'][0]
    original = deepcopy(value)
    assert 'recommendation_not_highest_scored' in check_plan(value).problems
    assert value == original


def test_no_eligible_candidate_is_partial():
    value = _data()
    for route in value['routes']:
        route['recommendation_eligible'] = False
    assert 'no_eligible_route' in check_plan(value).problems
