"""Recomputable estimates and honest routing diagnostics; no provider requests."""
from copy import deepcopy
import pytest
from agent.travel.carbon import assess_route_carbon
from agent.travel.presentation import presentation_snapshot
from agent.intent import IntentRecognizer
from agent.routing import Router
from agent.trace import Trace
from tests.test_trace_profile_jev import jev


def mixed():
    return assess_route_carbon('公交+地铁',10,'北京',[
        {'mode':'walk','distance_km':1.0}, {'mode':'bus','distance_km':2.0}, {'mode':'metro','distance_km':7.0}])


def test_mixed_can_be_independently_recomputed_with_source_and_boundaries():
    result=mixed();calc=result['carbon_calculation']
    assert calc['method']=='segment_sum' and len(calc['terms'])==3
    products=[t['distance_km']*t['factor']/t['divisor'] for t in calc['terms']]
    assert [t['emission_kg'] for t in calc['terms']]==products
    assert round(sum(products),4)==result['carbon_kg']==calc['result_kg']
    assert calc['covered_distance_km']==10 and calc['distance_residual_km']==0
    assert calc['terms'][0]['boundary']=='direct_vehicle_operation_only'
    assert '生命周期' in ' '.join(result['carbon_assumptions'])
    assert calc['factor_version']==result['carbon_factor_version'] and calc['source_url']==result['carbon_factor_source']
    assert calc['evidence_status']=='registered_reference_not_independently_verified'


@pytest.mark.parametrize('distance',[0,0.000001,10.043])
def test_known_single_route_distance_precision_and_final_rounding(distance):
    result=assess_route_carbon('自驾',distance,'北京');term=result['carbon_calculation']['terms'][0]
    assert term['distance_km']==distance
    assert round(term['emission_kg'],4)==result['carbon_kg']
    assert term['factor']==.25 and term['divisor']==1


def test_existing_carpool_formula_is_disclosed_without_redividing_factor():
    result=assess_route_carbon('自驾',12,'北京',occupancy=3)
    term=result['carbon_calculation']['terms'][0]
    assert term['factor']==.25 and term['divisor']==3 and term['emission_kg']==1
    assert result['carbon_kg']==1


def test_missing_segments_do_not_fabricate_auditable_terms_or_wrong_upper_mode():
    result=assess_route_carbon('公交+地铁',10,'北京');calc=result['carbon_calculation']
    assert calc['method']=='composition_range' and calc['terms']==[]
    assert calc['covered_distance_km'] is None
    assert '上界全程地铁' in result['carbon_formula']


def test_unknown_rail_still_unknown_and_inputs_not_mutated():
    parts=[{'mode':'rail_conventional','distance_km':10}];before=deepcopy(parts)
    result=assess_route_carbon('公交+地铁',10,'北京',parts)
    assert result['carbon_kg'] is None and 'carbon_calculation' not in result and parts==before


def test_distance_gap_is_visible_and_never_invented_as_a_segment():
    result=assess_route_carbon('公交+地铁',10,'北京',[{'mode':'bus','distance_km':9.9}])
    calc=result['carbon_calculation']
    assert calc['distance_residual_km']==pytest.approx(.1)
    assert len(calc['terms'])==1 and result['carbon_kg']==pytest.approx(.1485)


def test_public_history_projection_retains_recomputation_data():
    from agent.travel.presentation import _project
    result=mixed();public=_project(result,[0])
    assert public['carbon_calculation']==result['carbon_calculation']


def test_full_saved_history_and_plaintext_keep_same_evidence():
    from agent.travel.route_handler import _render_routes
    route={**mixed(),'type':'公交+地铁','distance_km':10,'duration_min':20,'cost_yuan':3}
    response={'intent':'travel_planning','tool_result':{'request_kind':'route','routes':[route]}}
    public=presentation_snapshot(response)
    assert public['tool_result']['routes'][0]['carbon_calculation']==route['carbon_calculation']
    text=_render_routes({'routes':[route]},'合成甲','合成乙')
    assert '0.04314' in text and '估算展开' in text and '待复核' in text


def test_destination_only_reports_approved_jev_choice(jev):
    calls,control=jev;control['choice']='travel_plan';trace=Trace()
    demand=Router(IntentRecognizer(),trace=trace).understand('我要去国家图书馆')
    assert demand.routing['choice']=='travel_plan' and len(calls)==1
    assert demand.source=='jev' and demand.rule=='explicit_route'
    assert any(s.get('status')=='done' and '采用 Jev' in s.get('detail',{}).get('summary','') for s in trace.steps)


def test_injected_model_skip_is_not_described_as_missing_origin(jev):
    calls,_=jev;demand=Router(IntentRecognizer(),model=lambda *a:None).understand('从北京站到故宫怎么走')
    assert demand.routing['reason']=='injected_classifier' and not calls
