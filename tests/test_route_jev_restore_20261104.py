"""One-file production-compatible route restoration; all Jev HTTP is synthetic."""
import socket
import sqlite3

import pytest

from agent.intent import IntentRecognizer
from agent.routing import Router
from agent.trace import Trace
from tests.test_trace_profile_jev import jev


@pytest.fixture(autouse=True)
def no_external_io(monkeypatch):
    def deny(*args, **kwargs): pytest.fail('unexpected real transport or database')
    monkeypatch.setattr(socket.socket, 'connect', deny)
    monkeypatch.setattr(socket, 'create_connection', deny)
    monkeypatch.setattr(sqlite3, 'connect', deny)


def test_full_route_keeps_existing_jev_and_real_trace_diagnostics(jev):
    calls, control = jev; control['choice'] = 'travel_plan'
    trace = Trace()
    demand = Router(IntentRecognizer(), trace=trace).understand('从北京站到故宫怎么走')
    assert (demand.source, demand.domain, demand.act) == ('jev', 'travel', 'plan')
    assert demand.rule == 'explicit_route' and demand.routing['applied'] is True and len(calls) == 1
    assert any(e['status'] == 'done' and '采用 Jev' in e.get('detail', {}).get('summary', '') for e in trace.steps)


def test_destination_only_uses_jev_after_explicit_policy_approval(jev):
    calls, control = jev; control['choice']='travel_plan'
    demand = Router(IntentRecognizer()).understand('我要去国家图书馆')
    assert (demand.source, demand.domain, demand.act) == ('jev', 'travel', 'plan')
    assert demand.routing['applied'] is True and demand.routing['choice']=='travel_plan'
    assert len(calls)==1


@pytest.mark.parametrize('failure', ['low_confidence','http_402','conflict'])
def test_full_route_keeps_deterministic_fallback_for_existing_rejection_rules(jev, failure):
    calls, control = jev; control['choice'] = 'travel_plan'
    if failure == 'low_confidence': control['confidence'] = .56
    elif failure == 'http_402': control['status'] = 402
    else: control['choice'] = 'energy_plan'
    demand = Router(IntentRecognizer()).understand('从北京站到故宫怎么走', {'active_domain':'travel'})
    assert (demand.source, demand.domain, demand.act, demand.relation) == ('rules','travel','plan','continue')
    assert demand.routing['applied'] is False and len(calls) == 1
    assert demand.routing['outcome'] == ('rule_conflict' if failure == 'conflict' else failure)


def test_off_stays_off_without_transport(jev, monkeypatch):
    calls, _ = jev; monkeypatch.setenv('JEV_ROUTING_MODE','off')
    demand = Router(IntentRecognizer()).understand('从北京站到故宫怎么走')
    assert demand.source == 'rules' and demand.routing['outcome'] == 'disabled' and not calls


def test_shadow_never_applies_provider_proposal(jev, monkeypatch):
    calls, control = jev; control['choice']='travel_plan'; monkeypatch.setenv('UNDERSTANDING_MODE','shadow')
    demand = Router(IntentRecognizer()).understand('从北京站到故宫怎么走')
    assert demand.source == 'rules' and demand.routing['applied'] is False
    assert demand.routing['outcome'] == 'shadow' and len(calls) == 1


def test_explicit_route_does_not_start_injected_demand_model_or_jev(jev):
    calls, _ = jev
    def model(*args, **kwargs): pytest.fail('explicit route called injected model')
    demand = Router(IntentRecognizer(), model=model).understand('从北京站到故宫怎么走')
    assert demand.source == 'rules' and demand.routing['outcome'] == 'deterministic_control' and not calls
