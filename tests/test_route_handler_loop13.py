"""Navigation phases over isolated normal stores and the real scoring tool."""
from copy import deepcopy
from dataclasses import replace
import ast
import io
import json
import logging
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from threading import Event
import time
from types import SimpleNamespace

import pytest

from agent.domain_execution import DomainInvocation, run_domain
from agent.run_context import RunContext, activate_run, current_run, RunScopeError
from agent.run_journal import RunJournalUnavailable
from agent.tool_runtime import RunBudget, RuntimeLimit
from agent.trace import JobCancelled, Trace
from agent.travel.request import parse_travel_request
from agent.travel.route_handler import RouteHandler, RouteServices, RouteOptions
from tests.test_agent_stage_tasks_loop11 import runtime

PHASES = ['prepare', 'propose', 'execute', 'validate', 'finalize']
MESSAGE = '从北京西单到北京国贸怎么走'


@pytest.fixture
def routing(runtime, monkeypatch):
    from agent.tools.extended import TravelPlanningTool
    calls = []
    def route(self, origin, destination, api_key, **kwargs):
        calls.append({'origin': origin, 'destination': destination, **deepcopy(kwargs)})
        return {'origin': origin, 'destination': destination,
            'origin_coord': {'lng': 116.37, 'lat': 39.91},
            'destination_coord': {'lng': 116.46, 'lat': 39.91},
            'routes': [{'type': '地铁', 'line': '合成地铁', 'distance_km': 8.0, 'duration_min': 24,
                        'cost_yuan': None, 'carbon_kg': None,
                        'geometry_segments': ['116.37,39.91;116.38,39.91', '116.45,39.91;116.46,39.91'],
                        'polyline': '', 'steps': ['合成公共交通步骤'], 'route_source': 'controlled-public-route'},
                       {'type': '自驾', 'distance_km': 9.0, 'duration_min': 30,
                        'cost_yuan': None, 'carbon_kg': None}]}
    monkeypatch.setattr(TravelPlanningTool, '_gaode_route', route)
    monkeypatch.setattr(TravelPlanningTool, '_fetch_weather_at', lambda *a: {'description': '合成天气', 'temp_c': 20})
    return SimpleNamespace(runtime=runtime, calls=calls, tool=TravelPlanningTool)


def invocation(event=None):
    return DomainInvocation('synthetic-a', 'fixture-chat', MESSAGE, Trace(), event)


def handler(routing, request=None, *, event=None):
    agent = routing.runtime.agent
    services = RouteServices(tool_factory=routing.tool,
        response_factory=lambda **kw: SimpleNamespace(**kw), increment_count=agent._increment_conversation_count,
        save_turn=agent._save_conversation, logger=logging.getLogger('synthetic-route'))
    return RouteHandler(services, request or parse_travel_request(MESSAGE))


def test_real_enhanced_same_run_five_phases_and_single_final_stm(routing, monkeypatch):
    seen = []
    for phase in PHASES:
        original = getattr(RouteHandler, phase)
        def wrapped(self, *args, _phase=phase, _original=original):
            seen.append((_phase, current_run().run_id)); return _original(self, *args)
        monkeypatch.setattr(RouteHandler, phase, wrapped)
    result = routing.runtime.agent.chat_enhanced('synthetic-a', MESSAGE, start_new=True, command_id='d'*32)
    info = result.personalization_info
    assert info['domain_execution']['phases'] == PHASES
    assert info['domain_execution']['validation'] == {'status': 'complete', 'scope': 'queried_route_observations', 'problems': []}
    assert seen == [(phase, info['run']['run_id']) for phase in PHASES]
    assert len(routing.calls) == 1 and not routing.runtime.model.calls
    history = routing.runtime.agent.short_term_memory.get_conversation_history(result.conversation_id)
    assert [(row['role'], row['content']) for row in history] == [('user', MESSAGE), ('assistant', result.message)]
    assert info['conversation_commit']['saved'] and info['run']['budget']['tool_calls'] == 1
    from agent.commands import read_command_status
    assert read_command_status('synthetic-a', 'd'*32)['status'] == 'done'
    cached = routing.runtime.agent.chat_enhanced('synthetic-a', MESSAGE, start_new=True, command_id='d'*32)
    assert cached.message == result.message and len(routing.calls) == 1


def test_verified_route_streams_exact_final_answer_in_sections(routing):
    pieces = []
    result = routing.runtime.agent.chat_enhanced(
        'synthetic-a', MESSAGE, start_new=True, on_delta=pieces.append)
    assert result.intent == 'travel_planning'
    assert result.personalization_info['domain_execution']['validation']['status'] == 'complete'
    assert len(pieces) >= 2
    assert ''.join(pieces) == result.message
    assert len(routing.calls) == 1


def test_real_route_run_persists_replayable_verified_deltas(routing, tmp_path):
    from server.stream_runs import StreamRunStore, execute_run
    path = tmp_path / 'stream_runs.db'
    stream = StreamRunStore(db_path=path)
    stream_id, created = stream.start_run('synthetic-a', 'synthetic-client-1',
                                          {'message': MESSAGE, 'start_new': True})
    assert created
    execute_run(stream_id, 'synthetic-a', {'message': MESSAGE, 'start_new': True},
                routing.runtime.agent, Event(), store=stream)
    replay = StreamRunStore(db_path=path).events_since(stream_id, 0)
    deltas = [row for row in replay if row['type'] == 'delta']
    assert len(deltas) >= 2
    assert ''.join(row['data']['text'] for row in deltas) == stream.get_run(stream_id)['result']['message']
    assert any(row['type'] == 'status' and row['data'].get('step') == 'review' for row in replay)
    assert replay[-1]['type'] == 'result'
    assert [row['seq'] for row in replay] == sorted({row['seq'] for row in replay})


def test_core_thin_and_legacy_chat_saves_one_turn(routing):
    root = Path(__file__).resolve().parents[1]
    tree = ast.parse((root/'src/agent/core.py').read_text(encoding='utf-8'))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'GreenAgent')
    method = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == '_handle_travel_planning')
    assert method.end_lineno - method.lineno < 30
    result = routing.runtime.agent.chat('synthetic-a', MESSAGE)
    assert result.personalization_info['conversation_commit']['saved']
    assert len(routing.runtime.agent.short_term_memory.get_conversation_history(result.conversation_id)) == 2


@pytest.mark.parametrize('geometry', [True, False])
def test_real_tool_provider_http_adapter_and_scoring_contract_reaches_handler(runtime, monkeypatch, geometry):
    import urllib.request
    from tests.test_travel_truthfulness import provider
    def acquire(*args, **kwargs):
        response = provider(*args, **kwargs)
        def strip(value):
            if isinstance(value, dict):
                value.pop('polyline', None)
                for child in value.values(): strip(child)
            elif isinstance(value, list):
                for child in value: strip(child)
        if not geometry: strip(response.payload)
        return response
    monkeypatch.setattr(urllib.request, 'urlopen', acquire)
    result = runtime.agent.chat_enhanced('synthetic-a', '从西单到国贸怎么走', start_new=True)
    assert result.personalization_info['domain_execution']['validation']['status'] == 'complete'
    assert result.personalization_info['run']['budget']['tool_calls'] == 1
    routes = {route['type']: route for route in result.tool_result['routes']}
    assert {'公交+地铁', '骑行', '自驾', '步行'} <= routes.keys()
    if geometry:
        assert routes['公交+地铁']['polyline'] != routes['自驾']['polyline']
        assert routes['骑行']['polyline'] != routes['步行']['polyline']
    else:
        assert all(not route.get('polyline') and not route.get('geometry_segments') for route in routes.values())
    assert result.tool_result['recommended'] in result.tool_result['routes']
    for line in result.message.splitlines():
        if '**步行**' in line or '**骑行**' in line:
            assert '情景碳排差值' not in line  # Direct-operation zero is not the driving reference boundary.
    assert '⬇️ -碳' not in result.message and '碳排最低' not in result.message
    assert not runtime.model.calls


@pytest.mark.parametrize('origin,destination,kind,missing', [
    ('我家', '北京国贸', 'home', ['origin']),
    (None, '北京国贸', 'missing', ['origin']),
    ('北京西单', None, 'place', ['destination']),
    (None, None, 'missing', ['origin', 'destination'])])
def test_unresolved_endpoints_remain_partial_without_route_provider(routing, origin, destination, kind, missing):
    request = replace(parse_travel_request(MESSAGE), origin=origin, destination=destination, origin_kind=kind)
    h = handler(routing, request)
    implicit_current = origin is None and bool(destination)
    if not implicit_current:
        h.services = replace(h.services, tool_factory=lambda: pytest.fail('missing request constructed tool'))
    context = RunContext('synthetic-a', 'fixture-chat')
    with activate_run(context): result = run_domain(h, invocation())
    expected_status = 'partial' if implicit_current else 'waiting_user'
    assert context.status == expected_status and not routing.calls
    if implicit_current:
        # Approved current-location default still fails closed before any map provider.
        assert context.budget.tool_calls == 1
        assert result.tool_result['origin'] == '当前位置'
        assert result.tool_result['provider_code'] == 'PRECISE_LOCATION_REQUIRED'
    else:
        assert context.budget.tool_calls == 0 and result.tool_result['missing_fields'] == missing
        assert result.tool_result['origin'] == origin
        assert result.tool_result['destination'] == destination
    assert result.tool_result['routes'] == []
    assert result.personalization_info['domain_execution']['validation']['status'] == expected_status
    assert result.personalization_info['domain_execution']['validation']['scope'] == ('queried_route_observations' if implicit_current else 'required_route_endpoints')


@pytest.mark.parametrize('after', PHASES[:-1])
def test_phase_cancel_blocks_route_persistence(routing, monkeypatch, after):
    h = handler(routing); event = Event(); original = getattr(h, after)
    def stop(*args):
        result = original(*args); event.set(); return result
    monkeypatch.setattr(h, after, stop)
    h.services = replace(h.services, save_turn=lambda *a: pytest.fail('late STM write'),
                         increment_count=lambda *a: pytest.fail('late profile write'))
    context = RunContext('synthetic-a', 'fixture-chat', cancel_event=event)
    with pytest.raises(JobCancelled), activate_run(context): run_domain(h, invocation(event))
    assert context.status == 'cancelled'


def test_tool_admission_zero_is_not_swallowed(routing):
    context = RunContext('synthetic-a', 'fixture-chat', budget=RunBudget(max_tool_calls=0))
    with pytest.raises(RuntimeLimit) as error, activate_run(context): run_domain(handler(routing), invocation())
    assert error.value.code == 'TOOL_CALL_BUDGET' and not routing.calls and context.status == 'failed'


@pytest.mark.parametrize('stop', ['deadline', 'direct_cancel', 'scope', 'journal'])
def test_tool_return_stop_never_becomes_fallback_or_commit(routing, stop):
    clock = [0.0]; event = Event(); context = RunContext('synthetic-a', 'fixture-chat', budget=RunBudget(clock=lambda: clock[0]))
    h = handler(routing)
    def execute(**kwargs):
        if stop == 'deadline': clock[0] = 121
        elif stop == 'direct_cancel': event.set()
        elif stop == 'scope': raise RunScopeError('synthetic-private')
        else: raise RunJournalUnavailable()
        return SimpleNamespace(success=True, data={})
    h.services = replace(h.services, tool_factory=lambda: SimpleNamespace(execute=execute),
                         save_turn=lambda *a: pytest.fail('late save'), increment_count=lambda *a: pytest.fail('late count'))
    expected = {'deadline': RuntimeLimit, 'direct_cancel': JobCancelled, 'scope': RunScopeError, 'journal': RunJournalUnavailable}[stop]
    with pytest.raises(expected), activate_run(context): run_domain(h, invocation(event))


@pytest.mark.parametrize('code,category', [('ROUTE_PROVIDER_NOT_CONFIGURED', 'missing_api_key'),
    ('ROUTE_PROVIDER_RATE_LIMITED', 'rate_limited'), ('MODE_ROUTE_UNAVAILABLE', 'mode_unavailable'),
    ('PRECISE_LOCATION_REQUIRED', 'location_required'), ('UNKNOWN_PRIVATE_PROVIDER_CODE', 'no_route')])
def test_provider_failure_partial_fixed_public_diagnostics(routing, code, category):
    h = handler(routing)
    h.services = replace(h.services, tool_factory=lambda: SimpleNamespace(execute=lambda **kw:
        SimpleNamespace(success=False, error='private-secret', data={'code': code, 'provider_detail': 'private-payload'})))
    context = RunContext('synthetic-a', 'fixture-chat')
    with activate_run(context): result = run_domain(h, invocation())
    assert context.status == 'partial' and result.tool_result['error_category'] == category
    assert 'private-' not in json.dumps(vars(result), ensure_ascii=False)


def test_ordinary_tool_exception_is_partial_and_does_not_leak(routing):
    h = handler(routing)
    def fail(**kw): raise OSError('private-key-and-path')
    h.services = replace(h.services, tool_factory=lambda: SimpleNamespace(execute=fail))
    result = run_domain(h, invocation())
    assert result.tool_result['provider_code'] == 'ROUTE_SERVICE_UNAVAILABLE'
    assert 'private-' not in result.message and result.personalization_info['domain_execution']['validation']['status'] == 'partial'


@pytest.mark.parametrize('corrupt', ['empty', 'destination', 'mode', 'nan', 'negative', 'boolean', 'huge', 'recommended', 'score', 'geometry'])
def test_invalid_observations_rejected_as_a_whole(routing, monkeypatch, corrupt):
    h = handler(routing); execute = h.execute
    def invalid(work):
        work = execute(work)
        if corrupt == 'empty': work.data['routes'] = []
        elif corrupt == 'destination': work.data['destination'] = 'other-place'
        elif corrupt == 'mode': work.request = replace(work.request, mode='walking')
        elif corrupt == 'nan': work.data['routes'][0]['carbon_kg'] = float('nan')
        elif corrupt == 'negative': work.data['routes'][0]['duration_min'] = -1
        elif corrupt == 'boolean': work.data['routes'][0]['distance_km'] = True
        elif corrupt == 'huge': work.data['routes'][0]['distance_km'] = 10**1000
        elif corrupt == 'recommended': work.data['recommended'] = {'type': 'invented'}
        elif corrupt == 'score': work.data['routes'][0]['score'] = 2
        elif corrupt == 'geometry': work.data['routes'][0]['geometry_segments'] = [dict(private='x')]
        return work
    monkeypatch.setattr(h, 'execute', invalid)
    result = run_domain(h, invocation())
    assert result.tool_result['routes'] == [] and result.tool_result['provider_code'] == 'ROUTE_RESULT_INVALID'
    assert result.personalization_info['domain_execution']['validation']['status'] == 'partial'


def test_plan_repairs_lower_scored_recommendation_from_observed_candidates(routing, monkeypatch):
    h = handler(routing); execute = h.execute
    def wrong_choice(work):
        work = execute(work)
        ranked = sorted(work.data['routes'], key=lambda route: route['score'])
        assert ranked[0]['score'] < ranked[-1]['score']
        work.data['recommended'] = ranked[0]
        return work
    monkeypatch.setattr(h, 'execute', wrong_choice)
    result = run_domain(h, invocation())
    plan = result.personalization_info['travel_plan']
    assert [step['status'] for step in plan['steps']] == ['complete'] * 5
    assert plan['review']['revision'] == 'selected_highest_eligible_observed_route'
    assert result.tool_result['recommended']['score'] == max(
        route['score'] for route in result.tool_result['routes'])
    assert len(routing.calls) == 1


def test_plan_rejects_unscored_ineligible_recommendation(routing, monkeypatch):
    h = handler(routing); execute = h.execute
    def unfit(work):
        work = execute(work)
        for route in work.data['routes']:
            route['score'] = None
            route['recommendation_eligible'] = False
        return work
    monkeypatch.setattr(h, 'execute', unfit)
    result = run_domain(h, invocation())
    assert result.tool_result['routes'] == []
    assert result.personalization_info['travel_plan']['steps'][3]['status'] == 'partial'
    assert result.personalization_info['domain_execution']['validation']['status'] == 'partial'


def test_geometry_history_unknown_dimensions_and_honest_explanation(routing):
    from agent.travel.presentation import presentation_snapshot
    result = run_domain(handler(routing), invocation())
    route = result.tool_result['routes'][0]
    assert route['geometry_segments'] == ['116.37,39.91;116.38,39.91', '116.45,39.91;116.46,39.91']
    snapshot = presentation_snapshot(result)
    assert snapshot['tool_result']['routes'][0]['geometry_segments'] == route['geometry_segments']
    assert '费用未知' in result.message and '暂不可核验' in result.message and '骑行适宜度 未知' in result.message
    assert '用时最短' not in result.message and '碳排最低' not in result.message


@pytest.mark.parametrize('boundary', ['same', 'different', 'missing'])
def test_carbon_differences_require_explicit_common_scope(routing, monkeypatch, boundary):
    h = handler(routing); execute = h.execute
    def quantify(work):
        work = execute(work)
        common = {'carbon_boundary': 'synthetic-common', 'carbon_unit': 'kgCO2/人次',
            'carbon_factor_unit': 'kgCO2/人km', 'carbon_factor_version': 'fixture-v1',
            'carbon_reference_scope': {'year': 'fixture', 'geography': 'fixture'}}
        for index, route in enumerate(work.data['routes']): route.update(common, carbon_kg=index + .2)
        if boundary == 'different': work.data['routes'][0]['carbon_boundary'] = 'other'
        elif boundary == 'missing': work.data['routes'][0].pop('carbon_unit')
        work.data['recommended'] = work.data['routes'][0]
        return work
    monkeypatch.setattr(h, 'execute', quantify)
    result = run_domain(h, invocation())
    assert ('情景碳排差值' in result.message) is (boundary == 'same')


def test_legacy_save_failure_is_reported_without_repeating_tool(routing):
    h = handler(routing); h.services = replace(h.services, save_turn=lambda *a: False)
    context = RunContext('synthetic-a', 'fixture-chat')
    with activate_run(context): result = run_domain(h, invocation())
    assert context.status == 'partial' and result.personalization_info['conversation_commit']['saved'] is False
    assert '未保存成功' in result.message and len(routing.calls) == 1


def test_enhanced_failed_route_is_saved_partial_and_explicit_retry_keeps_task(routing, monkeypatch):
    from agent.commands import read_command_status
    original = routing.tool._gaode_route
    monkeypatch.setattr(routing.tool, '_gaode_route', lambda *a, **kw: None)
    first = routing.runtime.agent.chat_enhanced('synthetic-a', MESSAGE, start_new=True, command_id='a'*32)
    assert first.personalization_info['run']['status'] == 'partial'
    assert read_command_status('synthetic-a', 'a'*32)['status'] == 'partial'
    store = routing.runtime.agent._dialogue_store
    task = store.load('synthetic-a', first.conversation_id)['task_envelopes']['travel']
    monkeypatch.setattr(routing.tool, '_gaode_route', original)
    retried = routing.runtime.agent.chat_enhanced('synthetic-a', '重试路线查询', conversation_id=first.conversation_id)
    next_task = store.load('synthetic-a', first.conversation_id)['task_envelopes']['travel']
    assert next_task['task_id'] == task['task_id'] and retried.tool_result['routes']
    assert retried.tool_result['origin'] == '北京西单' and len(routing.calls) == 1


def test_enhanced_cancel_after_tool_does_not_commit_route_or_turn(routing, monkeypatch):
    event = Event(); original = routing.tool._gaode_route
    def late(*args, **kwargs):
        value = original(*args, **kwargs); event.set(); return value
    monkeypatch.setattr(routing.tool, '_gaode_route', late)
    with pytest.raises(JobCancelled):
        routing.runtime.agent.chat_enhanced('synthetic-a', MESSAGE, start_new=True, cancel_event=event)
    conversations = routing.runtime.agent.conversation_store.list_user_conversations('synthetic-a')
    assert len(conversations) == 1
    assert not routing.runtime.agent.short_term_memory.get_conversation_history(conversations[0].conversation_id)
    with sqlite3.connect(routing.runtime.agent._dialogue_store.path) as conn:
        assert conn.execute('SELECT status FROM agent_runs').fetchall() == [('cancelled',)]


def test_current_origin_history_does_not_persist_location_geometry(routing):
    from agent.travel.presentation import presentation_snapshot
    request = replace(parse_travel_request(MESSAGE), origin='当前位置', origin_kind='current')
    h = handler(routing, request)
    # This test exercises the handler projection only. Location permission
    # itself is verified by existing real-tool precision tests.
    data = routing.tool().execute(origin='北京西单', destination='北京国贸').data
    data['origin'] = '当前位置'
    h.services = replace(h.services, tool_factory=lambda: SimpleNamespace(execute=lambda **kw: SimpleNamespace(success=True, data=data)))
    result = run_domain(h, invocation())
    assert result.tool_result['routes']
    snapshot = presentation_snapshot(result)
    assert snapshot['presentation_status'] == 'omitted_private_location'
    assert snapshot['tool_result']['routes'] == []


def test_handler_options_and_work_are_request_local(routing):
    location = {'city': '北京', 'nested': {'value': 1}}
    h = handler(routing); h = RouteHandler(h.services, h.request, RouteOptions('北京', location))
    location['nested']['value'] = 9
    first = h.propose(h.prepare(invocation()))
    first.arguments['location']['nested']['value'] = 7
    second = h.propose(h.prepare(invocation()))
    assert second.arguments['location']['nested']['value'] == 1 and first is not second


def test_json_sse_jobs_same_routes_and_saved_command(routing, monkeypatch):
    import server.chat_jobs as jobs_module
    import llm.user_keys
    import utils.geolocate
    from server.router import RouterRegistry
    from server.routers.chat import register_chat_routes
    from agent.commands import read_command_status
    jobs = jobs_module.ChatJobStore(max_running=1)
    monkeypatch.setattr(jobs_module, 'get_chat_job_store', lambda: jobs)
    monkeypatch.setattr(llm.user_keys, 'has_key', lambda *a: True)
    monkeypatch.setattr(utils.geolocate, 'best_location', lambda **kw: SimpleNamespace(to_dict=lambda: {}))
    registry = RouterRegistry(); register_chat_routes(registry); views = []
    try:
        for index, path in enumerate(('/api/chat/enhanced', '/api/chat/stream-trace', '/api/chat/jobs')):
            output = []
            host = SimpleNamespace(current_user={'user_id': 'synthetic-a'}, agent=routing.runtime.agent,
                path=path, headers={}, client_address=('127.0.0.1', 0), wfile=io.BytesIO(),
                send_response=lambda *a: None, send_header=lambda *a: None, end_headers=lambda: None,
                send_json=lambda value, **kw: output.append(value))
            key = str(index+5)*32
            registry.find('POST', path).handler(host, {'message': MESSAGE, 'start_new': True, 'command_id': key})
            if index == 0: result = output[-1]
            elif index == 1:
                stream = host.wfile.getvalue().decode('utf-8'); assert 'event: error' not in stream
                result = json.loads(stream.split('event: done\ndata: ', 1)[1].split('\n\n', 1)[0])
            else:
                deadline = time.monotonic()+8
                while True:
                    response = jobs.poll('synthetic-a', output[-1]['job_id'])
                    if response['status'] != 'running': break
                    assert time.monotonic() < deadline; time.sleep(.01)
                assert response['status'] == 'done'; result = response['result']
            assert result['personalization']['domain_execution']['phases'] == PHASES
            assert result['personalization']['conversation_commit']['saved']
            assert read_command_status('synthetic-a', key)['status'] == 'done'
            views.append(result['tool_result'])
    finally: jobs.shutdown(wait=True)
    assert views[0] == views[1] == views[2] and len(routing.calls) == 3 and not routing.runtime.model.calls


def test_fresh_import_does_not_load_coordinator_or_create_data(tmp_path):
    root = Path(__file__).resolve().parents[1]
    code = '''import sys,importlib.abc
class Guard(importlib.abc.MetaPathFinder):
 def find_spec(self,name,*args):
  if name in ('agent.core','main'): raise AssertionError('route imported coordinator')
sys.meta_path.insert(0,Guard())
from agent.travel.route_handler import RouteHandler,RouteServices
print('independent-route-handler')
'''
    result = subprocess.run([sys.executable, '-c', code], cwd=tmp_path, text=True, capture_output=True, timeout=20,
        env=dict(os.environ, PYTHONPATH=str(root/'src'), DATA_DIR=str(tmp_path/'missing'), PYTHONDONTWRITEBYTECODE='1'))
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == 'independent-route-handler' and not list(tmp_path.iterdir())
