"""Bounded accommodation search around confirmed public itinerary stops."""

import pytest

from agent.trace import JobCancelled
from agent.travel import journey


CITY = '南京'


def point(name, *, lng=118.80, lat=32.05, confirmed=True, city='南京市'):
    return {'id': name, 'name': name, 'lng': lng, 'lat': lat, 'city': city,
            'adcode': '320100', 'coordinate_system': 'gcj02', 'status': 'verified',
            'selection_status': 'user_confirmed' if confirmed else 'assistant_proposed_candidate'}


def poi(identity, name, lng, lat, *, city='南京市', category='宾馆酒店'):
    return {'id': identity, 'name': name, 'location': f'{lng},{lat}',
            'address': '合成地址', 'cityname': city, 'adcode': '320100', 'type': category}


class Budget:
    def __init__(self, pois=None, error=None):
        self.pois, self.error, self.calls = pois or [], error, []

    def request(self, path, params):
        self.calls.append((path, params))
        if self.error:
            raise self.error
        return {'status': '1', 'pois': self.pois}


def test_anchor_uses_last_confirmed_arrival_day_stop_only():
    days = [{'day': 1, 'city': CITY, 'places': [
        point('第一站'), point('中间候选', confirmed=False), point('最后确认站', lng=118.81)]},
        {'day': 2, 'city': CITY, 'places': [point('第二天站点', lng=118.90)]}]
    assert journey._hotel_anchor(days, CITY) == {
        'lng': 118.81, 'lat': 32.05, 'name': '最后确认站'}
    assert journey._hotel_anchor([{'day': 1, 'city': CITY, 'places': [
        point('候选', confirmed=False)]}], CITY) is None
    assert journey._hotel_anchor([{'day': 1, 'city': '北京', 'places': [
        point('跨城站点')]}], CITY) is None
    assert journey._hotel_anchor([{'day': 1, 'city': CITY, 'places': [
        point('坏坐标', lng=999)]}], CITY) is None


def test_nearby_hotel_search_is_one_bounded_request_and_filters_provider_noise():
    anchor = {'lng': 118.80, 'lat': 32.05, 'name': '最后确认站'}
    budget = Budget([
        poi('far', '远处酒店', 119.10, 32.05),
        poi('b', '次近酒店', 118.81, 32.05),
        poi('b', '重复酒店', 118.81, 32.05),
        poi('fake', '商务住宅', 118.805, 32.05, category='商务住宅'),
        poi('bad', '坏坐标酒店', 999, 32.05),
        poi('a', '最近酒店', 118.801, 32.05),
    ])
    hotels = journey.lookup_hotels(CITY, 'synthetic-key', budget, anchor=anchor)
    assert [h['id'] for h in hotels] == ['a', 'b']
    assert len(budget.calls) == 1
    path, params = budget.calls[0]
    assert path == '/v3/place/around'
    assert params['location'] == '118.800000,32.050000'
    assert params['radius'] == 5000 and params['sortrule'] == 'distance'
    assert all(h['search_scope'] == 'confirmed_stop_nearby' for h in hotels)
    assert all(h['straight_line_km'] < 5 for h in hotels)
    assert all(h['source'] == journey.PLACE_SOURCE for h in hotels)


def test_no_trusted_anchor_retains_city_query_without_nearby_claim():
    budget = Budget([poi('a', '合成酒店', 118.8, 32.05)])
    hotels = journey.lookup_hotels(CITY, 'synthetic-key', budget)
    assert budget.calls[0][0] == '/v3/place/text'
    assert budget.calls[0][1]['city'] == CITY
    assert hotels[0]['search_scope'] == 'city'
    assert 'straight_line_km' not in hotels[0]


def test_provider_failure_does_not_fabricate_and_cancellation_propagates():
    anchor = {'lng': 118.8, 'lat': 32.05, 'name': '确认站'}
    failed = Budget(error=OSError('synthetic outage'))
    assert journey.lookup_hotels(CITY, 'synthetic-key', failed, anchor=anchor) == []
    assert len(failed.calls) == 1
    cancelled = Budget(error=JobCancelled())
    with pytest.raises(JobCancelled):
        journey.lookup_hotels(CITY, 'synthetic-key', cancelled, anchor=anchor)

