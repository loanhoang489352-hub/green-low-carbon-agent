"""Isolation and bounded execution of the first two read-only specialists."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock
from types import SimpleNamespace
import time

from agent.run_context import RunContext, activate_run
from agent.travel import evidence_subagents as specialists


def test_pilot_requires_explicit_cross_city_multiday_version_and_switch(monkeypatch):
    model = {'origin': '北京', 'base_city': '南京', 'duration_days': 2}
    task = {'task_id': 'synthetic-task', 'version': 1, 'user_id': 'synthetic-user'}
    monkeypatch.delenv('GREEN_AGENT_READONLY_SUBAGENTS', raising=False)
    monkeypatch.delenv('GREEN_AGENT_READONLY_SUBAGENTS_PERCENT', raising=False)
    assert specialists.pilot_eligible(model, task)
    monkeypatch.setenv('GREEN_AGENT_READONLY_SUBAGENTS', '0')
    assert not specialists.pilot_eligible(model, task)
    monkeypatch.setenv('GREEN_AGENT_READONLY_SUBAGENTS', '1')
    monkeypatch.setenv('GREEN_AGENT_READONLY_SUBAGENTS_PERCENT', '100')
    assert specialists.pilot_eligible(model, task)
    assert specialists.pilot_eligible({**model, 'origin': '北京南站'}, task)
    assert not specialists.pilot_eligible({**model, 'origin': '南京'}, task)
    assert not specialists.pilot_eligible({**model, 'duration_days': 1}, task)
    assert not specialists.pilot_eligible(model, {'task_id': 'synthetic-task'})


def test_two_children_are_parallel_bounded_and_bound_to_parent(monkeypatch):
    entered = {'hotel': Event(), 'reading': Event()}
    release = Event()

    def child(task, cancel_event):
        run = specialists.current_run()
        assert run.user_id == 'synthetic-user'
        entered[task.kind].set()
        assert release.wait(2)
        return {'status': 'found', 'data': [], 'source': 'synthetic'}

    monkeypatch.setattr(specialists, '_run', child)
    with activate_run(RunContext('synthetic-user', 'synthetic-conversation')) as run:
        dispatch = specialists.EvidenceDispatcher('synthetic-user', 'synthetic-conversation',
                                                  'synthetic-task', 3, run.cancel_event)
        assert dispatch.submit('hotel', '南京', anchor={'name': '合成公共景点'})
        assert dispatch.submit('reading', '南京')
        assert entered['hotel'].wait(2) and entered['reading'].wait(2)
        assert not dispatch.submit('hotel', '南京')
        assert not dispatch.submit('other', '南京')
        assert run.budget.tool_calls == 2
        release.set()
        assert dispatch.collect('hotel')['task_version'] == 3
        assert dispatch.collect('reading')['kind'] == 'reading'


def test_timeout_does_not_retry_or_merge_late_evidence(monkeypatch):
    release = Event()
    calls = []

    def slow(task, cancel_event):
        calls.append(task.kind)
        release.wait(2)
        return {'status': 'found', 'data': ['late'], 'source': 'synthetic'}

    monkeypatch.setattr(specialists, '_run', slow)
    with activate_run(RunContext('synthetic-user', 'synthetic-conversation')) as run:
        dispatch = specialists.EvidenceDispatcher('synthetic-user', 'synthetic-conversation',
                                                  'synthetic-task', 1, run.cancel_event)
        assert dispatch.submit('reading', '南京')
        assert dispatch.collect('reading', timeout_seconds=.02) == {'status': 'timeout'}
        release.set()
        assert calls == ['reading']


def test_parent_merges_two_evidence_results_before_delivery(monkeypatch):
    from agent.domain_execution import DomainInvocation
    from agent.travel.handler import ItineraryHandler, ItineraryServices, ItineraryWork
    from agent.travel.request import TravelRequest
    from agent.travel import journey

    monkeypatch.setenv('GREEN_AGENT_READONLY_SUBAGENTS', '1')
    monkeypatch.setenv('GREEN_AGENT_READONLY_SUBAGENTS_PERCENT', '100')
    anchor_point = {'id': 'synthetic-place', 'name': '合成公共景点', 'status': 'verified',
                    'selection_status': 'user_confirmed', 'coordinate_system': 'gcj02',
                    'city': '南京市', 'adcode': '320100', 'lng': 118.8, 'lat': 32.05,
                    'place_index': 1}
    observed = {'task_id': 'synthetic-task', 'task_version': 1,
                'days': [{'day': 1, 'city': '南京', 'places': [anchor_point], 'legs': []},
                         {'day': 2, 'city': '南京', 'places': [], 'legs': []}],
                'coverage': {'places_requested': 1, 'places_verified': 1,
                             'legs_requested': 0, 'legs_verified': 0, 'partial': False},
                'missing_fields': ['hotel'], 'hotel_search_deferred': True}
    calls = []

    def build(model, text, **kwargs):
        calls.append(kwargs['defer_confirmed_hotel'])
        return dict(observed)

    def child(task, cancel_event):
        if task.kind == 'hotel':
            return {'status': 'found', 'data': [{'name': '合成酒店', 'address': '合成地址',
                    'status': 'verified', 'source': '高德地点检索 API',
                    'search_scope': 'confirmed_stop_nearby', 'anchor_name': '合成公共景点',
                    'city': '南京市', 'adcode': '320100', 'straight_line_km': 0.2}],
                    'source': '高德地点检索 API'}
        from agent.travel.reading import search_url
        return {'status': 'found', 'data': {'status': 'found', 'results': [
            {'title': '合成游记', 'url': 'https://example.org/reading', 'source': 'example.org'}],
            'search_url': search_url('南京')},
            'source': '公开 RSS 搜索链接'}

    monkeypatch.setattr(journey, 'build_journey', build)
    monkeypatch.setattr(specialists, '_run', child)
    task = {'user_id': 'synthetic-user', 'conversation_id': 'synthetic-conversation',
            'task_id': 'synthetic-task', 'version': 1, 'status': 'active', 'goal': '南京游记'}
    services = ItineraryServices(load_state=lambda *_: {'task_envelopes': {'travel': task}},
        load_profile=lambda *_: {}, load_history=lambda *_: [], generate_candidate=None,
        carbon_block=lambda *_: '', response_factory=lambda **kwargs: SimpleNamespace(**kwargs),
        logger=SimpleNamespace(exception=lambda *_: None))
    request = TravelRequest(kind='itinerary', origin='北京', destination='南京', city='南京', days=2)
    handler = ItineraryHandler(services, request)
    invocation = DomainInvocation('synthetic-user', 'synthetic-conversation', '南京游记')
    work = ItineraryWork(invocation, request, model={'origin': '北京', 'base_city': '南京',
        'duration_days': 2, 'accommodation_request': 'recommend'}, task=task,
        text='合成行程', generation='rule')
    with activate_run(RunContext('synthetic-user', 'synthetic-conversation')):
        from agent.turn_runtime import invoke, runtime
        invoke('domain.execute', handler.execute, work)
        validation = invoke('domain.validate', handler.validate, work)
        result = invoke('domain.finalize', handler.finalize, work, validation)
        assert [node['action'] for node in runtime().events].count('travel.evidence') == 2
    assert calls == [True]
    assert result.tool_result['itinerary']['hotels'][0]['name'] == '合成酒店'
    assert 'hotel' not in result.tool_result['itinerary']['missing_fields']
    assert result.tool_result['reading']['results'][0]['source'] == 'example.org'
    assert result.tool_result['evidence_subagents']['count'] == 2
    assert result.personalization_info['itinerary_plan']['status'] == 'complete'


def test_200_synthetic_parents_never_exceed_four_child_slots(monkeypatch):
    active = peak = 0
    lock = Lock()

    def child(task, cancel_event):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(.005)
        with lock:
            active -= 1
        return {'status': 'no_results', 'data': [], 'source': 'synthetic'}

    monkeypatch.setattr(specialists, '_run', child)

    def parent(number):
        with activate_run(RunContext(f'user-{number}', f'conversation-{number}')) as run:
            dispatch = specialists.EvidenceDispatcher(run.user_id, run.conversation_id,
                                                      f'task-{number}', 1, run.cancel_event)
            started = [kind for kind in ('hotel', 'reading') if dispatch.submit(
                kind, '南京', anchor={'name': '合成公共景点'} if kind == 'hotel' else None)]
            for kind in started:
                assert dispatch.collect(kind, timeout_seconds=1)['status'] == 'no_results'
            return len(started)

    with ThreadPoolExecutor(max_workers=8) as parents:
        accepted = list(parents.map(parent, range(200)))
    assert sum(accepted) > 0
    assert all(count <= 2 for count in accepted)
    assert peak <= 4 and active == 0


def test_specialist_rejects_hotel_outside_confirmed_anchor(monkeypatch):
    from agent.travel import journey

    monkeypatch.setenv('GAODE_API_KEY', 'synthetic-key')
    monkeypatch.setattr(journey, 'lookup_hotels', lambda *args, **kwargs: [{
        'status': 'verified', 'source': journey.PLACE_SOURCE, 'search_scope': 'city',
        'anchor_name': '合成公共景点', 'city': '南京市'}])
    with activate_run(RunContext('synthetic-user', 'synthetic-conversation')):
        result = specialists._run(specialists.EvidenceTask('hotel', '南京', 'task', 1,
            {'name': '合成公共景点', 'lng': 118.8, 'lat': 32.05}), None)
    assert result['status'] == 'invalid_evidence' and result['data'] == []


def test_parent_rejects_stale_or_wrong_city_child_result():
    task = {'task_id': 'synthetic-task', 'version': 4}
    result = {'kind': 'hotel', 'task_id': 'synthetic-task', 'task_version': 3,
              'city': '南京', 'status': 'found', 'source': '高德地点检索 API',
              'data': [{'status': 'verified', 'source': '高德地点检索 API',
                        'search_scope': 'confirmed_stop_nearby', 'anchor_name': '合成公共景点',
                        'city': '南京市', 'adcode': '320100', 'straight_line_km': .1}]}
    assert not specialists.parent_accepts(result, 'hotel', task, '南京',
                                          anchor={'name': '合成公共景点'})
    assert not specialists.parent_accepts({**result, 'task_version': 4, 'city': '苏州'},
                                          'hotel', task, '南京', anchor={'name': '合成公共景点'})
