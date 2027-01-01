from agent.travel.intake import compute_queue
from agent.travel.state import request_state_for_task, merge_request_state
from agent.travel.handler import city_arrival_options, render_city_arrival_options
from agent.travel.handler import ItineraryHandler, ItineraryServices
from agent.travel.request import TravelRequest
from agent.run_context import RunContext, activate_run
from agent.tools.base import ToolResult
from types import SimpleNamespace
import logging


def test_initial_cross_city_origin_survives_empty_itinerary_model():
    text = "从北京到贵阳绿色低碳出行怎么走"
    task = {"goal": text, "updates": [], "itinerary": {
        "base_city": "贵阳", "destination_place": "贵阳", "origin": None,
        "origin_kind": "missing", "duration_days": None,
    }}
    before = request_state_for_task(task)
    assert before["origin"] == "北京"
    assert "origin" not in compute_queue(before)
    merge_request_state(task, text, continuing=False)
    after = request_state_for_task(task)
    assert after["origin"] == "北京"
    assert task["itinerary"]["origin"] == "北京"
    assert "origin" not in compute_queue(after)


def test_city_arrival_options_only_use_verified_observations_and_keep_unknown_carbon():
    routes = [
        {'type': '公共交通（含铁路）', 'line': 'A', 'duration_min': 700,
         'cost_yuan': 410, 'carbon_kg': None},
        {'type': '公共交通（含铁路）', 'line': 'B', 'duration_min': 520,
         'cost_yuan': 600, 'carbon_kg': 65},
        {'type': '自驾', 'line': 'C', 'duration_min': 680,
         'cost_yuan': 800, 'carbon_kg': 300},
    ]
    assert city_arrival_options({'status': 'unavailable', 'routes': routes}) == []
    # Numeric fields without a unit are not comparable.
    assert '低碳优先' not in render_city_arrival_options({'status': 'verified', 'routes': routes})
    for route in routes[1:]:
        route.update(carbon_unit='kgCO2/人次', carbon_factor_source='synthetic',
                     carbon_boundary='same-boundary', carbon_factor_version='test-v1')
    options = city_arrival_options({'status': 'verified', 'routes': routes})
    assert [item['label'] for item in options] == ['低碳优先', '预算优先']
    rendered = render_city_arrival_options({'status': 'verified', 'routes': routes})
    assert '65.00千克CO₂' in rendered
    assert '碳量待核实' in rendered
    assert '城市落点不等于车站' in rendered
    assert '低碳优先出行方案' in rendered and '预算优先出行方案' in rendered
    profile = {'behavior_profile': {'travel_habits': {'commute_mode': 'bus',
        '_evidence': {'commute_mode': {'status': 'confirmed', 'source': 'user_form'}}}}}
    personalized = render_city_arrival_options({'status': 'verified', 'routes': routes},
        {'days': [{'day': 1}]}, profile)
    assert '已确认的公共交通习惯' in personalized
    assert '共用下方按日景点候选' in personalized


def test_city_arrival_uses_validated_route_tool_and_attaches_navigation():
    calls = []
    data = {'origin': '北京', 'destination': '贵阳', 'routes': [
        {'type': '公共交通（含铁路）', 'line': '合成线路', 'distance_km': 1200,
         'duration_min': 600, 'cost_yuan': 400, 'carbon_kg': None}],
        'weather': {}, 'weights': {'carbon': 0.4}}
    class FakeTool:
        def execute(self, **kwargs):
            calls.append(kwargs)
            return ToolResult(success=True, data=data)
    services = ItineraryServices(None, lambda _: {}, lambda _: [], None,
        lambda _: '', SimpleNamespace, logging.getLogger('test'),
        intercity_tool_factory=FakeTool)
    request = TravelRequest(kind='itinerary', origin='北京', origin_kind='place',
                            destination='贵阳', city='贵阳', days=2)
    work = SimpleNamespace(request=request, model={'base_city': '贵阳'}, journey={},
        invocation=SimpleNamespace(user_id='test-user', conversation_id='test-conv', trace=None))
    with activate_run(RunContext('test-user', 'test-conv')):
        from agent.turn_runtime import invoke, runtime
        invoke('domain.execute', ItineraryHandler(services, request)._attach_city_arrival, work)
        assert runtime().events[-1]['action'] == 'travel.arrival'
    assert calls and calls[0]['origin'] == '北京' and calls[0]['destination'] == '贵阳'
    assert work.journey['arrival_plan']['status'] == 'verified'
    assert work.journey['arrival_plan']['destination_precision'] == 'city_only'
