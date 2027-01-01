import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from agent.travel.route_handler import _route_advice


def test_advice_uses_only_observed_route_and_explicit_habit():
    bus = {'type': '公交+地铁'}
    bike = {'type': '骑行'}
    data = {'routes': [bus, bike], 'recommended': bus,
            'weather': {'cycling_ok': False}}
    tips = _route_advice(data, 'drive')
    assert len(tips) == 3
    assert '公共交通' in tips[0]
    assert '不建议骑行' in tips[1]
    assert '自驾通勤' in tips[2]
    assert 'kg' not in ''.join(tips)


def test_advice_does_not_invent_a_recommendation():
    assert _route_advice({'routes': [{'type': '步行'}],
                          'recommended': {'type': '自驾'}}, 'drive') == []
    assert all('自驾通勤' not in tip for tip in _route_advice(
        {'routes': [{'type': '步行'}], 'recommended': {'type': '步行'}}, None))


def test_bad_cycling_weather_does_not_encourage_the_selected_bike_route():
    bike = {'type': '骑行'}
    bus = {'type': '公交'}
    tips = _route_advice({'routes': [bike, bus], 'recommended': bike,
                          'weather': {'cycling_ok': False}})
    assert '不建议采用' in tips[0]
    assert '准备头盔' not in ''.join(tips)
