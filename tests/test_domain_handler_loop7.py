"""Shared phase boundaries and the extracted itinerary with controlled ports."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Event
from types import SimpleNamespace
import json
import logging
import os
import subprocess
import sys

import pytest

from agent.domain_execution import DomainInvocation, DomainValidation, run_domain
from agent.run_context import RunContext, RunScopeError, activate_run, current_run
from agent.run_journal import RunJournal
from agent.tool_runtime import RunBudget, RuntimeLimit
from agent.trace import JobCancelled, Trace
from agent.travel.handler import ItineraryHandler, ItineraryServices
from agent.travel.request import parse_travel_request
from tests.test_experience_chat_entry_20261028 import chat
from tests.test_itinerary_map_entry_20261029 import itinerary_chat
from tests.test_itinerary_journey_20261029 import journey_provider
from tests.test_structured_itinerary_loop6 import proposal, set_generator, stored, two_days

PHASES = ['prepare', 'propose', 'execute', 'validate', 'finalize']


class Handler:
    domain, name = 'synthetic', 'fixture'
    def __init__(self, hook=lambda name: None, validation=None):
        self.calls = []
        self.hook = hook
        self.validation = validation or DomainValidation('complete', 'fixture_scope')
    def call(self, name):
        self.calls.append(name)
        self.hook(name)
    def prepare(self, invocation):
        self.call('prepare')
        return SimpleNamespace(invocation=invocation)
    def propose(self, work):
        self.call('propose')
        return work
    def execute(self, work):
        self.call('execute')
        return work
    def validate(self, work):
        self.call('validate')
        return self.validation
    def revise(self, *args):
        pytest.fail('No revision policy was requested')
    def finalize(self, work, validation):
        self.call('finalize')
        return SimpleNamespace(personalization_info={'kept': True}, message='fixture')


def test_one_pass_records_only_actual_phases_and_preserves_shared_identity():
    context = RunContext('synthetic-a', 'fixture-chat')
    seen = []
    handler = Handler(lambda phase: seen.append(current_run().run_id))
    with activate_run(context):
        result = run_domain(handler, DomainInvocation('synthetic-a', 'fixture-chat', 'fixture'))
    assert handler.calls == PHASES and seen == [context.run_id] * 5
    assert current_run() is None and context.status == 'done'
    report = result.personalization_info['domain_execution']
    assert report['phases'] == PHASES and report['revision'] == {'status': 'not_requested'}
    assert report['validation']['status'] == 'complete'
    assert result.personalization_info['kept'] is True


@pytest.mark.parametrize('phase', PHASES)
def test_explicit_cancellation_after_each_phase_blocks_later_work_without_a_run(phase):
    stop = Event()
    handler = Handler(lambda name: stop.set() if name == phase else None)
    with pytest.raises(JobCancelled):
        run_domain(handler, DomainInvocation('synthetic-a', 'fixture-chat', 'fixture', cancel_event=stop))
    assert handler.calls == PHASES[:PHASES.index(phase) + 1]


@pytest.mark.parametrize('phase', PHASES)
def test_parent_deadline_after_each_phase_cannot_be_reset(phase):
    clock = [0.0]
    context = RunContext('synthetic-a', 'fixture-chat', budget=RunBudget(timeout_seconds=1, clock=lambda: clock[0]))
    def expire(name):
        if name == phase: clock[0] = 2.0
    handler = Handler(expire)
    with pytest.raises(RuntimeLimit) as error:
        with activate_run(context):
            run_domain(handler, DomainInvocation('synthetic-a', 'fixture-chat', 'fixture'))
    assert error.value.code == 'RUN_DEADLINE'
    assert handler.calls == PHASES[:PHASES.index(phase) + 1]
    assert current_run() is None and context.status == 'failed'


@pytest.mark.parametrize('phase', PHASES)
def test_failure_in_each_phase_is_not_swallowed_or_followed_by_finalization(phase):
    error = RuntimeError('synthetic phase failure')
    def fail(name):
        if name == phase: raise error
    handler = Handler(fail)
    with pytest.raises(RuntimeError) as caught:
        run_domain(handler, DomainInvocation('synthetic-a', 'fixture-chat', 'fixture'))
    assert caught.value is error
    assert handler.calls == PHASES[:PHASES.index(phase) + 1]


@pytest.mark.parametrize('owner,cid', [('other', 'fixture-chat'), ('synthetic-a', 'other-chat')])
def test_wrong_execution_scope_cannot_start_a_domain(owner, cid):
    handler = Handler()
    with pytest.raises(RunScopeError):
        with activate_run(RunContext('synthetic-a', 'fixture-chat')):
            run_domain(handler, DomainInvocation(owner, cid, 'fixture'))
    assert not handler.calls


def test_partial_validation_lowers_parent_delivery_without_automatic_revision():
    context = RunContext('synthetic-a', 'fixture-chat')
    handler = Handler(validation=DomainValidation('partial', 'fixture_scope', ('missing_evidence',)))
    with activate_run(context):
        result = run_domain(handler, DomainInvocation('synthetic-a', 'fixture-chat', 'fixture'))
    assert context.status == 'partial' and handler.calls == PHASES
    assert result.personalization_info['domain_execution']['validation']['problems'] == ['missing_evidence']


def test_wrong_validation_contract_cannot_reach_finalization():
    handler = Handler(validation={'status': 'complete'})
    with pytest.raises(TypeError):
        run_domain(handler, DomainInvocation('synthetic-a', 'fixture-chat', 'fixture'))
    assert handler.calls == PHASES[:-1]


def test_direct_handler_import_does_not_import_core_or_initialize_a_model(tmp_path):
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / 'src'))
    code = "import sys; from agent.travel.handler import ItineraryHandler; assert 'agent.core' not in sys.modules; print('imported')"
    result = subprocess.run([sys.executable, '-c', code], env=env, cwd=tmp_path,
                            capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == 'imported'
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize('name,module', [('GreenAgent', 'core'), ('LangGraphAgent', 'langgraph_agent')])
def test_old_package_exports_remain_identical_and_cached(tmp_path, name, module):
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / 'src'))
    code = ("import sys, agent, importlib; assert 'agent.core' not in sys.modules; "
            "assert 'agent.langgraph_agent' not in sys.modules; "
            f"assert '{name}' in agent.__all__ and '{name}' in dir(agent); "
            f"value=agent.{name}; assert value is getattr(importlib.import_module('agent.{module}'), '{name}'); "
            f"assert value is agent.{name}; print('compatible')")
    result = subprocess.run([sys.executable, '-c', code], env=env, cwd=tmp_path,
                            capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == 'compatible'
    assert list(tmp_path.iterdir()) == []


def services(generator, **overrides):
    return ItineraryServices(**{
        'load_state': None, 'load_profile': lambda uid: {'user_id': uid},
        'load_history': lambda cid: [], 'generate_candidate': generator,
        'carbon_block': lambda city: '', 'response_factory': SimpleNamespace,
        'logger': logging.getLogger('synthetic-handler'), **overrides})


def test_real_itinerary_can_execute_with_ports_and_no_greenagent(journey_provider):
    observed = []
    def generate(message, context):
        observed.append((message, context.user_id, current_run().run_id))
        return json.dumps(proposal(), ensure_ascii=False)
    context = RunContext('synthetic-a', 'fixture-chat')
    with activate_run(context):
        result = run_domain(ItineraryHandler(services(generate), parse_travel_request('杭州一日游')),
                            DomainInvocation('synthetic-a', 'fixture-chat', '杭州一日游', trace=Trace()))
    assert observed == [('杭州一日游', 'synthetic-a', context.run_id)]
    assert result._itinerary_model['proposal']['days'][0]['stops'] == [{'name': '西湖'}, {'name': '断桥'}]
    assert result.tool_result['itinerary']['coverage']['places_verified'] == 2
    assert context.budget.model_calls == context.budget.tool_calls == 1
    assert result.personalization_info['domain_execution']['validation']['status'] == 'complete'
    assert 'departure' in result.tool_result['itinerary']['missing_fields']


def test_reusing_handler_object_does_not_share_account_work_or_run(journey_provider):
    barrier = Barrier(2)
    seen = []
    def generate(message, context):
        barrier.wait(timeout=3)
        seen.append((context.user_id, context.conversation_id, current_run().run_id))
        return json.dumps(proposal(), ensure_ascii=False)
    handler = ItineraryHandler(services(generate), parse_travel_request('杭州一日游'))
    def execute(owner):
        context = RunContext(owner, owner + '-chat')
        with activate_run(context):
            result = run_domain(handler, DomainInvocation(owner, owner + '-chat', '杭州一日游'))
        return result, context
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(execute, ['synthetic-a', 'synthetic-b']))
    assert len({context.run_id for _, context in results}) == 2
    assert set(seen) == {(c.user_id, c.conversation_id, c.run_id) for _, c in results}
    assert results[0][0]._itinerary_model is not results[1][0]._itinerary_model
    assert all(c.budget.model_calls == c.budget.tool_calls == 1 for _, c in results)


def test_enhanced_itinerary_uses_domain_contract_and_existing_durable_run(itinerary_chat, monkeypatch):
    agent, _, _, _ = itinerary_chat
    seen = []
    original = ItineraryHandler.validate
    def validate(handler, work):
        seen.append(current_run().run_id)
        return original(handler, work)
    monkeypatch.setattr(ItineraryHandler, 'validate', validate)
    set_generator(agent, lambda message: two_days())
    result = agent.chat_enhanced('synthetic-a', '杭州两日游', start_new=True)
    info = result.personalization_info
    assert info['domain_execution']['phases'] == PHASES
    assert info['domain_execution']['validation']['status'] == 'complete'
    assert seen == [info['run']['run_id']]
    record = RunJournal(agent._dialogue_store).get('synthetic-a', result.conversation_id, seen[0])
    assert info['domain_execution']['stop_reason'] == 'ask_user'
    assert info['domain_execution']['observations'][-1]['next'] == {
        'action': 'confirm_stop', 'day': 1, 'place_index': 1}
    assert record['status'] == 'waiting_user' and record['state_commits']
    assert stored(agent, result.conversation_id)['itinerary']['proposal'] == two_days()


def test_zero_of_zero_legacy_map_cannot_mark_domain_or_run_complete(itinerary_chat):
    agent, provider, _, _ = itinerary_chat
    set_generator(agent, lambda message: '没有可供核验的公共景点，等待补充。')
    result = agent.chat_enhanced('synthetic-a', '杭州一日游', start_new=True)
    assert not provider.requests
    info = result.personalization_info
    assert info['domain_execution']['validation']['status'] == 'partial'
    assert info['domain_execution']['validation']['problems'] == ['unverified_places']
    assert info['run']['status'] == 'partial'
    assert RunJournal(agent._dialogue_store).get('synthetic-a', result.conversation_id,
                                               info['run']['run_id'])['status'] == 'partial'


def test_stopping_after_domain_validation_prevents_state_and_conversation_commit(itinerary_chat, monkeypatch):
    agent, _, _, _ = itinerary_chat
    stop = Event()
    original = ItineraryHandler.validate
    def validate(handler, work):
        result = original(handler, work)
        stop.set()
        return result
    monkeypatch.setattr(ItineraryHandler, 'validate', validate)
    set_generator(agent, lambda message: two_days())
    with pytest.raises(JobCancelled):
        agent.chat_enhanced('synthetic-a', '杭州两日游', start_new=True, cancel_event=stop)
    cid = agent._dialogue_store.latest_conversation_id('synthetic-a')
    assert 'proposal' not in stored(agent, cid)['itinerary']
    assert agent.short_term_memory.get_conversation_history(cid) == []
