"""Synthetic travel accounting, no network or model calls."""
from copy import deepcopy

import pytest

from agent.travel.carbon import assess_route_carbon, transit_carbon_segments
from agent.travel.comparable_carbon import carbon_choices, choose_carbon, footprint, route_label
from agent.travel.presentation import _project
from agent.travel.strategies import compare


def transit(line, minutes, *parts, distance=100):
    modes = [dict(mode=mode, distance_km=km) for mode,km in parts]
    kind = '公共交通（含铁路）'
    return dict(type=kind, line=line, distance_km=distance, duration_min=minutes, transfer_count=1,
                **assess_route_carbon(kind, distance, '合成城市', modes))


def test_multiple_missing_segments_keep_known_terms_and_bounded_scenario():
    trip = transit('a', 90, ('metro', 4), ('high_speed_rail', None), ('rail_conventional', None))
    assert trip['carbon_kg'] is None
    assert trip['carbon_calculation']['terms'][0]['emission_kg'] == pytest.approx(.04314 * 4)
    assert '情景范围' in route_label(trip)
    combined = footprint([('到达', [trip])], [trip])
    assert combined['status'] == 'range' and combined['total_kg'] is None
    assert combined['low'] == round(.04314 * 4 + .026 * 96, 4)
    assert combined['high'] == round(.04314 * 4 + .027 * 96, 4)
    assert combined == _project(combined, [0])


def test_rail_placeholder_and_unknown_category_never_become_zero_or_bus():
    parts = transit_carbon_segments([{'railway': {'name':'合成列车','trip':'G98','distance':'0'}}])
    assert parts == [dict(mode='high_speed_rail', distance_km=None)]
    result = assess_route_carbon('公共交通（含铁路）', 130, '合成城市', parts)
    assert result['carbon_kg'] == pytest.approx(130 * .026)
    assert '推算铁路距离' in str(result['carbon_assumptions'])
    unknown = transit_carbon_segments([{'railway': {'name':'合成列车','distance':'98000'}}])
    assert assess_route_carbon('公共交通（含铁路）', 98, '合成城市', unknown)['carbon_kg'] is None


def test_mixed_boundary_and_incomplete_legs_preserve_only_subtotals():
    a = transit('a', 90, ('metro', 4), ('rail_unknown', None))
    b = transit('b', 60, ('metro', 4), ('high_speed_rail', 96))
    c = dict(type='自驾', **assess_route_carbon('自驾', 80))
    assert a['carbon_kg'] is None and a['known_carbon_kg'] == .1726
    a.pop('carbon_note')
    assert '已知部分' in route_label(a)
    assert not choose_carbon([a,b,c])
    partial = footprint([('城市', []), ('景点', [])], [a,b])
    assert partial['total_kg'] is None and partial['covered_legs'] == 1
    assert partial['low'] == b['carbon_kg']
    conflict = footprint([('城市', []), ('景点', [])], [c,b])
    assert conflict['status'] == 'incompatible' and conflict['low'] is None


def test_overlap_or_revision_drift_rejects_false_order():
    interval = transit('a', 80, ('high_speed_rail', None), ('rail_conventional', None))
    central = transit('b', 60, ('rail_conventional', 50), ('high_speed_rail', 50))
    assert choose_carbon([interval,central]) is None
    assert '重叠' in carbon_choices([('到达',[interval,central])])[1]
    modified = dict(central, carbon_kg=1, carbon_kg_range=None, carbon_factor_version='other')
    assert choose_carbon([modified,central]) is None


@pytest.mark.parametrize('bad', [None, True, -1, float('nan'), float('inf'), '1.0'])
def test_invalid_amount_cannot_be_ranked(bad):
    valid = transit('a', 60, ('high_speed_rail', 100))
    invalid = dict(valid, carbon_kg=bad, carbon_kg_range=None)
    assert choose_carbon([valid,invalid]) is None


def test_distinct_verified_combinations_only_use_like_for_like_delta():
    one = transit('a', 91, ('metro', 2), ('high_speed_rail', 98))
    two = transit('b', 45, ('metro', 2), ('rail_conventional', 98))
    journey = dict(days=[], arrival_plan=dict(status='verified', routes=[one,two]))
    original = deepcopy(journey)
    combos = compare(journey, {})
    assert journey == original and len(combos) == 2
    assert '低碳优先' in combos[0]['title'] and 'CO₂e/人次' in combos[0]['description']
    assert '多 0.098 kg CO₂e/人次' in combos[1]['description']
    assert _project(combos, [0]) == combos


def test_same_group_stays_comparable_with_unrelated_candidates():
    first = transit('a', 65, ('high_speed_rail', 100))
    second = transit('b', 89, ('rail_conventional', 100))
    car = dict(type='自驾', duration_min=45, **assess_route_carbon('自驾', 3))
    legs, note = carbon_choices([('到达',[car,first,second]), ('市内',[car])])
    assert legs == [first, car]
    assert '仅第1段' in note and '未参与碳排比较' in note

def test_partial_arrival_not_hidden_by_zero_walking_legs():
    rail = transit('a', 90, ('metro', 4), ('rail_unknown', None))
    walk = dict(type='步行', carbon_kg=0)
    result = footprint([('到达', []), ('景点', []), ('步行', [])], [rail, walk, walk])
    assert result['total_kg'] is None and result['covered_legs'] == 2
    assert result['reason'].startswith('第1段已知部分约 0.1726 kg CO₂e/人次')
    assert '全程无法合计' in result['reason']
    assert result['legs'][0]['status'] == 'partial'

