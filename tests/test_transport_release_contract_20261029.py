"""Explicit contracts for the two existing reference versions, never mixed.

The candidate freezes the deployed 2018 reference; another workspace change
contains the revised CCG 2022 lifecycle reference. This suite validates the selected version
without pretending that its factors are interchangeable.
"""
import pytest
from carbon.accounting import factor_registry
from agent.travel.carbon import assess_route_carbon, transit_carbon_segments
from agent.tools.extended import CarbonBehaviorQuantificationTool


def contract():
    registry = factor_registry()
    national = (registry.get('transport_passenger') or {}).get('national_reference')
    if national:
        assert national['version']=='ccg2022-f1-r2'
        return .015, .04314, 'ccg2022-f1-r2', False
    assert registry['transport_reference']['version']=='2018-pdd-2020-11-30'
    return .054, .0286, '2018-pdd-2020-11-30', True


def test_versioned_route_reference_and_unavailable_modes():
    bus, metro, version, historical = contract()
    result=assess_route_carbon('公交',10,'北京')
    assert result['carbon_kg']==pytest.approx(10*bus)
    assert result['carbon_factor_version']==version
    assert result['carbon_reference_scope']['historical_reference'] is historical
    assert result['carbon_status']=='estimated_scenario'
    if historical:
        assert 'CO2e' not in result['carbon_factor_unit']
        assert assess_route_carbon('高铁',300,'上海')['carbon_kg'] is None
        assert assess_route_carbon('飞机',800,'上海')['carbon_kg'] is None
    else:
        assert 'CO2e' in result['carbon_factor_unit']
        assert assess_route_carbon('高铁',300,'上海')['carbon_kg']==pytest.approx(7.8)


def test_alternative_transit_lines_never_double_count():
    bus,metro,_,_=contract()
    parts=transit_carbon_segments([
        {'walking':{'distance':'1000'},'bus':{'buslines':[{'name':'1路','distance':'2000'},{'name':'2路','distance':'2000'}]}},
        {'bus':{'buslines':[{'name':'地铁1号线','distance':'7000'}]}}])
    assert sum(p['distance_km'] for p in parts)==10
    result=assess_route_carbon('公交+地铁',10,'北京',parts)
    assert result['carbon_kg']==pytest.approx(2*bus+7*metro,abs=.0001)
    assert 'Σ' in result['carbon_formula']


@pytest.mark.parametrize('missing_walk',[False,True])
def test_missing_segments_keep_composition_range(missing_walk):
    bus,metro,_,_=contract()
    parts=transit_carbon_segments([{'walking':{'steps':[{'instruction':'步行到站'}]},'bus':{'buslines':[{'name':'公交','distance':'10000'}]}}]) if missing_walk else None
    result=assess_route_carbon('公交+地铁',10,'北京',parts)
    assert result['carbon_kg_range']=={'low':0,'high':round(10*max(bus,metro),4)}
    assert 'Σ' not in result['carbon_formula']


def test_rail_never_takes_a_bus_factor():
    parts=transit_carbon_segments([{'bus':{'buslines':[{'type':'市郊铁路','name':'S2线','distance':'10000'}]}}])
    assert parts[0]['mode'] in {'unsupported','rail_conventional'}
    assert assess_route_carbon('公交+地铁',10,'北京',parts)['carbon_kg'] is None


def test_reference_scenario_never_becomes_carbon_credit():
    bus,_,_,_=contract()
    result=CarbonBehaviorQuantificationTool().execute(behavior_type='bus',amount=10,details={'city':'北京'})
    assert result.success and result.data['planning_estimate']['carbon_kg']==pytest.approx(10*bus)
    assert result.data['actual_emission_kg'] is None
    assert result.data['avoided_emission_kg'] is None
