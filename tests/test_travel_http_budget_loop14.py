"""Controlled HTTP retries/late results share the owning Run's stop decision."""
from concurrent.futures import ThreadPoolExecutor
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Event, Barrier

import pytest

from agent.provider_runtime import provider_attempt, provider_pause
from agent.run_context import RunContext, activate_run
from agent.run_journal import RunJournal
from agent.routing.demand import DialogueStateStore
from agent.tool_runtime import RunBudget, RuntimeLimit
from agent.trace import JobCancelled
from agent.tools.extended import TravelPlanningTool
from tests.test_travel_truthfulness import provider, Response


class VirtualEvent:
    def __init__(self, clock, *, cancel_on_wait=False):
        self.clock, self.cancelled, self.cancel_on_wait, self.waits = clock, False, cancel_on_wait, []
    def is_set(self): return self.cancelled
    def set(self): self.cancelled = True
    def wait(self, seconds):
        self.waits.append(seconds); self.clock[0] += seconds
        if self.cancel_on_wait: self.cancelled = True
        return self.cancelled


def virtual(seconds=1, *, cancel_on_wait=False):
    clock = [0.0]; event = VirtualEvent(clock, cancel_on_wait=cancel_on_wait)
    context = RunContext('synthetic-a', 'fixture-chat', cancel_event=event,
        budget=RunBudget(timeout_seconds=seconds, clock=lambda: clock[0]))
    return context, clock, event


def test_http_retry_counts_attempts_and_tightens_each_native_timeout(monkeypatch):
    import utils.amap_http as amap
    context, clock, event = virtual(.5); timeouts = []
    def open(request, timeout, **kwargs):
        timeouts.append(timeout)
        if len(timeouts) == 1:
            clock[0] += .1
            raise OSError('controlled failure')
        return Response({'status': '1'})
    monkeypatch.setattr(amap, 'urlopen', open)
    with activate_run(context): result = TravelPlanningTool._read_json('https://restapi.amap.com/synthetic')
    assert result['status'] == '1' and timeouts == pytest.approx([.5, .2])
    assert event.waits == [.2] and context.budget.provider_attempts == 2
    assert context.budget.model_calls == context.budget.tool_calls == 0


@pytest.mark.parametrize('when', ['response', 'exception', 'pause'])
def test_cancelled_http_never_starts_next_retry_or_returns_late_result(monkeypatch, when):
    import utils.amap_http as amap
    context, clock, event = virtual(cancel_on_wait=when == 'pause'); calls = []
    def open(*args, **kwargs):
        calls.append(1)
        if when != 'pause': event.set()
        if when != 'response': raise OSError('controlled failure')
        return Response({'private_payload': 'never delivered'})
    monkeypatch.setattr(amap, 'urlopen', open)
    with pytest.raises(JobCancelled), activate_run(context):
        TravelPlanningTool._read_json('https://restapi.amap.com/synthetic')
    assert calls == [1] and context.status == 'cancelled'
    assert context.budget.summary()['stop_code'] == 'CANCELLED'


@pytest.mark.parametrize('error', [False, True])
def test_expired_http_result_or_error_cannot_become_provider_fallback(monkeypatch, error):
    import utils.amap_http as amap
    context, clock, event = virtual(.1); calls = []
    def open(*args, **kwargs):
        calls.append(kwargs['timeout']); clock[0] = .2
        if error: raise OSError('controlled transport error')
        return Response({'status': '1'})
    monkeypatch.setattr(amap, 'urlopen', open)
    with pytest.raises(RuntimeLimit) as stopped, activate_run(context):
        TravelPlanningTool._read_json('https://restapi.amap.com/synthetic')
    assert stopped.value.code == 'RUN_DEADLINE' and calls == [.1]


def test_without_run_existing_read_retry_and_timeout_are_preserved(monkeypatch):
    import utils.amap_http as amap
    import agent.provider_runtime as hooks
    timeouts, waits = [], []
    def open(*args, **kwargs):
        timeouts.append(kwargs['timeout'])
        if len(timeouts) == 1: raise OSError('controlled failure')
        return Response({'status': '1'})
    monkeypatch.setattr(amap, 'urlopen', open)
    monkeypatch.setattr(hooks.time, 'sleep', waits.append)
    assert TravelPlanningTool._read_json('https://restapi.amap.com/synthetic')['status'] == '1'
    assert timeouts == [8, 8] and waits == [.2]


@pytest.mark.parametrize('coordinate,attempts', [(True, 1), (False, 2)])
def test_weather_http_uses_shared_attempt_counter_and_parent_timeout(monkeypatch, coordinate, attempts):
    import urllib.request
    context, clock, event = virtual(.7); timeouts = []
    def open(request, timeout, **kwargs):
        timeouts.append(timeout); clock[0] += .1
        return Response({'results': [{'latitude': 39.9, 'longitude': 116.4}],
                         'current_weather': {'temperature': 22, 'weathercode': 1}})
    monkeypatch.setattr(urllib.request, 'urlopen', open)
    with activate_run(context):
        result = TravelPlanningTool()._fetch_weather_at({'lat': 39.9, 'lng': 116.4} if coordinate else None, '北京')
    assert result['temp_c'] == 22 and len(timeouts) == attempts
    assert timeouts[0] == .7 and all(0 < number <= .7 for number in timeouts)
    assert context.budget.provider_attempts == attempts


@pytest.mark.parametrize('coordinate', [True, False])
def test_weather_cancel_propagates_instead_of_returning_none(monkeypatch, coordinate):
    import urllib.request
    context, clock, event = virtual(); calls = []
    def open(*args, **kwargs):
        calls.append(1); event.set(); return Response({'results': [], 'current_weather': {}})
    monkeypatch.setattr(urllib.request, 'urlopen', open)
    with pytest.raises(JobCancelled), activate_run(context):
        TravelPlanningTool()._fetch_weather_at({'lat': 39.9, 'lng': 116.4} if coordinate else None, '北京')
    assert calls == [1]


@pytest.mark.parametrize('path,kind', [('geocode/geo','cancel'), ('transit/integrated','deadline'),
    ('bicycling','cancel'), ('direction/driving','deadline'), ('direction/walking','cancel'), ('open-meteo','deadline')])
def test_actual_route_tool_never_swallows_stop_at_any_network_stage(monkeypatch, path, kind):
    import urllib.request
    import utils.amap_http as amap
    context, clock, event = virtual(5); calls = []
    def open(request, **kwargs):
        url = getattr(request, 'full_url', request); calls.append(url.split('?', 1)[0])
        result = provider(request, **kwargs)
        if path in url:
            if kind == 'cancel': event.set()
            else: clock[0] = 6
        return result
    monkeypatch.setenv('GAODE_API_KEY', 'synthetic-key')
    monkeypatch.setattr(amap, 'urlopen', open)
    monkeypatch.setattr(urllib.request, 'urlopen', open)
    expected = JobCancelled if kind == 'cancel' else RuntimeLimit
    with pytest.raises(expected), activate_run(context):
        TravelPlanningTool().execute(origin='西单', destination='国贸', city='北京')
    assert path in calls[-1] and context.budget.provider_attempts == len(calls)


def test_itinerary_http_parent_timeout_and_context_reach_worker(monkeypatch):
    from agent.travel import journey
    context, clock, event = virtual(.8); seen = []
    def open(request, timeout):
        seen.append(timeout); return io.BytesIO(json.dumps({'status': '1'}).encode())
    monkeypatch.setattr(journey, 'urlopen', open)
    with activate_run(context): result = journey._Budget(event).request('/synthetic', {})
    assert result['status'] == '1' and seen[0] == pytest.approx(.8)
    assert context.budget.provider_attempts == 1


def test_itinerary_qps_wait_cannot_outlive_parent_deadline(monkeypatch):
    from agent.travel import journey
    context, clock, event = virtual(.2); calls = []
    def open(*args, **kwargs):
        calls.append(1); return io.BytesIO(json.dumps({'infocode': '10021'}).encode())
    monkeypatch.setattr(journey, 'urlopen', open)
    with pytest.raises(RuntimeLimit) as stopped, activate_run(context):
        journey._Budget(event).request('/synthetic', {})
    assert stopped.value.code == 'RUN_DEADLINE' and calls == [1] and event.waits == [.2]


def test_itinerary_late_worker_result_propagates_parent_stop(monkeypatch):
    from agent.travel import journey
    context, clock, event = virtual(.5)
    def open(*args, **kwargs):
        clock[0] = 1; return io.BytesIO(b'{"status":"1"}')
    monkeypatch.setattr(journey, 'urlopen', open)
    with pytest.raises(RuntimeLimit) as stopped, activate_run(context):
        journey._Budget(event).request('/synthetic', {})
    assert stopped.value.code == 'RUN_DEADLINE'


@pytest.mark.parametrize('local', ['requests', 'capacity'])
def test_child_local_limits_do_not_become_permanent_parent_stops(monkeypatch, local):
    from agent.travel import journey
    context, clock, event = virtual()
    class Busy:
        def execute(self, *a, **kw): raise RuntimeLimit('TOOL_CAPACITY', 'controlled busy')
    monkeypatch.setattr(journey, 'get_tool_runtime', lambda: Busy())
    with activate_run(context):
        child = journey._Budget(event)
        if local == 'requests': child.calls = journey.MAX_HTTP
        with pytest.raises(journey._StopBatch): child.request('/synthetic', {})
        context.budget.before_model(); context.budget.check_time()
    assert context.status == 'done' and context.budget.provider_attempts == 0
    assert 'stop_code' not in context.budget.summary()


def test_concurrent_admission_cannot_exceed_quota_and_first_stop_wins():
    budget = RunBudget(max_model_calls=1); barrier = Barrier(8)
    def call():
        barrier.wait(timeout=3)
        try: budget.before_model(); return True
        except RuntimeLimit: return False
    with ThreadPoolExecutor(max_workers=8) as pool: results = list(pool.map(lambda _: call(), range(8)))
    assert sum(results) == budget.model_calls == 1
    budget.cancel_event = Event(); budget.cancel_event.set()
    with pytest.raises(RuntimeLimit) as stopped: budget.check_time()
    assert stopped.value.code == 'MODEL_CALL_BUDGET'


@pytest.mark.parametrize('attempts', [0, 2, True, -1, '2'])
def test_journal_only_persists_safe_attempt_counts_and_fixed_stop(tmp_path, attempts):
    journal = RunJournal(DialogueStateStore(tmp_path/'state.db'))
    journal.start('run-a', 'synthetic-a', 'fixture-chat')
    journal.finish('run-a', 'synthetic-a', 'fixture-chat', status='failed', error_code='RUN_DEADLINE',
        budget={'provider_attempts': attempts, 'provider_attempt_scope': 'private-url', 'stop_code': 'RUN_DEADLINE',
                'url': 'private-url', 'api_key': 'private-key'})
    record = journal.get('synthetic-a', 'fixture-chat', 'run-a')
    budget = record['budget']
    assert budget['stop_code'] == 'RUN_DEADLINE'
    assert ('provider_attempts' in budget) is (type(attempts) is int and attempts >= 0)
    if 'provider_attempts' in budget:
        assert budget['provider_attempt_scope'] == 'travel_http_hooks'
    assert 'private-' not in json.dumps(record)


def test_caught_stop_blocks_http_and_next_run_is_independent():
    first = RunContext('synthetic-a', budget=RunBudget(max_model_calls=0))
    with pytest.raises(RuntimeLimit), activate_run(first):
        try: first.budget.before_model()
        except RuntimeLimit: pass
        with provider_attempt(8): pytest.fail('stopped run started HTTP')
    second = RunContext('synthetic-b')
    with activate_run(second):
        with provider_attempt(8) as timeout: assert 0 < timeout <= 8
    assert first.budget.provider_attempts == 0 and second.budget.provider_attempts == 1


@pytest.mark.parametrize('stop', ['private-provider-error', ['RUN_DEADLINE'], None])
def test_journal_rejects_unknown_or_non_scalar_stop_codes(tmp_path, stop):
    journal = RunJournal(DialogueStateStore(tmp_path/'state.db'))
    journal.start('run-a', 'synthetic-a', 'fixture-chat')
    journal.finish('run-a', 'synthetic-a', 'fixture-chat', status='failed', budget={'stop_code':stop})
    assert journal.get('synthetic-a', 'fixture-chat', 'run-a')['budget'] == {'deadline_mode': 'cooperative'}


def test_fresh_http_helper_import_does_not_initialize_agent_or_data(tmp_path):
    root = Path(__file__).resolve().parents[1]
    code = '''import sys,importlib.abc
class Guard(importlib.abc.MetaPathFinder):
 def find_spec(self,name,*args):
  if name in ('agent.core','main'): raise AssertionError('HTTP helper imported coordinator')
sys.meta_path.insert(0,Guard())
from agent.provider_runtime import provider_attempt
with provider_attempt(8) as seconds: assert seconds==8
print('independent-provider-runtime')
'''
    child = subprocess.run([sys.executable,'-c',code],cwd=tmp_path,text=True,capture_output=True,timeout=20,
        env=dict(os.environ,PYTHONPATH=str(root/'src'),DATA_DIR=str(tmp_path/'missing'),PYTHONDONTWRITEBYTECODE='1'))
    assert child.returncode == 0, child.stderr
    assert child.stdout.strip() == 'independent-provider-runtime' and not list(tmp_path.iterdir())
