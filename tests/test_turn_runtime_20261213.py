"""End-to-end scheduler invariants, with synthetic inputs and zero network."""
from types import SimpleNamespace

import pytest

from agent.domain_execution import DomainInvocation, DomainRevision, DomainValidation, run_domain
from agent.loop import CentralLoop, Decision
from agent.run_context import RunContext, activate_run
from agent.turn_runtime import PolicyViolation, TurnRuntime, call, domain_tool, report_ready, runtime
from tests.test_domain_handler_loop7 import Handler
from tests.test_travel_intake import chat


def test_intake_suspends_and_resumes_in_new_request(chat):
    agent, provider = chat
    first = agent.chat_enhanced('synthetic-a', '我要去南京', user_city='北京', start_new=True)
    second = agent.chat_enhanced('synthetic-a', '2天', first.conversation_id, user_city='北京')
    for result in [first, second]:
        report = result.personalization_info['runtime']
        actions = [step['action'] for step in report['steps']]
        assert report['decision'] == 'ask_user'
        assert actions.index('intent.resolve') < actions.index('travel.form')
        assert actions.count('travel.form') == 1
        assert not set(actions).intersection({'wiki.read','graph.read','travel.map','travel.plan','report.check'})
    assert not provider.requests
    assert first.personalization_info['runtime']['next_input'] != second.personalization_info['runtime']['next_input']


def test_nested_admission_wait_and_scope():
    with activate_run(RunContext('a', 'a1')):
        scope = runtime()
        with pytest.raises(PolicyViolation):
            domain_tool('travel.map', lambda: None)
        assert scope.invoke(call('domain.execute', domain_tool, 'travel.map', lambda: 7)) == 7
        assert scope.events[1]['parent'] == 1
        scope.wait('choose_hotel')
        with pytest.raises(PolicyViolation):
            scope.invoke(call('travel.plan', lambda: None))
    with activate_run(RunContext('b', 'b1')):
        assert not runtime().events and runtime().next_input is None


def test_action_cap_and_unregistered_action():
    scope = TurnRuntime()
    with pytest.raises(PolicyViolation):
        scope.invoke(call('unregistered', lambda: None))
    for _ in range(64):
        scope.invoke(call('knowledge.search', lambda: []))
    with pytest.raises(PolicyViolation):
        scope.invoke(call('knowledge.search', lambda: []))


@pytest.mark.parametrize('problems,attempts,decision', [
    (['places', 'places'], 2, 'revision_limit'),
    (['places', 'legs', None], 3, 'deliver'),
    (['places', 'legs', 'duration'], 3, 'revision_limit'),
])
def test_retry_requires_progress(problems, attempts, decision):
    handler = Handler()
    issues = iter(problems)
    def validate(work):
        issue = next(issues)
        return DomainValidation('partial', 'scope', (issue,)) if issue else DomainValidation('complete', 'scope')
    handler.validate = validate
    handler.revision_requested = lambda *args: True
    handler.revise = lambda work, validation: DomainRevision(work, True)
    result = run_domain(handler, DomainInvocation('a', 'b', 'test'))
    report = result.personalization_info['domain_execution']
    assert len(report['observations']) == attempts and report['stop_reason'] == decision


def test_custom_decider_cannot_bypass_harness():
    item = Decision('graph.read', {'query':'q'}, 'model')
    invalid = [Decision('wiki.read', {'query':'q'}, 'model'),
               Decision('graph.read', {'query':'q','user_id':'b'}, 'model')]
    decider = SimpleNamespace(propose=lambda *a, **kw: invalid + [item, item])
    loop = CentralLoop(goal={}, decider=decider)
    calls = []
    TurnRuntime().drive(loop.gather({'graph.read': lambda query: calls.append(query),
                                    'wiki.read': lambda query: pytest.fail('not offered')},
                                   message='q', optional=[item]))
    assert calls == ['q']


def test_report_is_denied_until_confirmed_and_validated():
    point = {'place_index': 1}
    journey = {'days':[{'day':1, 'places':[point]}], 'hotel_choice_required': True,
               'coverage':{'partial':False, 'places_verified':1}}
    execution = {'stop_reason':'deliver', 'validation':{'status':'complete'}}
    response = SimpleNamespace(personalization_info={'domain_execution':execution},
                               tool_result={'itinerary':journey})
    assert not report_ready(response)
    point['selection_status'] = 'user_confirmed'
    assert not report_ready(response)
    journey['selected_hotel'] = {'id':'a'}
    assert report_ready(response)
    journey['coverage']['partial'] = True
    assert not report_ready(response)
    journey['coverage']['partial'] = False
    execution['stop_reason'] = 'ask_user'
    assert not report_ready(response)

