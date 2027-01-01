import pytest

from agent.domain_execution import DomainInvocation, DomainRevision, DomainValidation, run_domain
from agent.travel.proposal import recover_requested_stops
from tests.test_domain_handler_loop7 import Handler, ItineraryHandler, services, parse_travel_request, Trace
from tests.test_itinerary_journey_20261029 import journey_provider


def test_bounded_decisions():
    handler = Handler(validation=DomainValidation('partial', 'route', ('missing_leg',)))
    handler.revision_requested = lambda *_: True
    handler.revise = lambda work, validation: DomainRevision(work, True)
    result = run_domain(handler, DomainInvocation('synthetic-a', 'fixture-chat', 'test'))
    report = result.personalization_info['domain_execution']
    assert [o['decision'] for o in report['observations']] == ['revise', 'revision_limit']
    assert report['stop_reason'] == 'revision_limit'
    assert handler.calls.count('execute') == 2


def test_recover_before_map(journey_provider):
    goal = '杭州两日游。我想去西湖、断桥、灵隐寺和河坊街。'
    calls = []
    def generate(*args):
        calls.append(1)
        return '稍后安排'
    result = run_domain(ItineraryHandler(services(generate), parse_travel_request(goal)),
                        DomainInvocation('synthetic-a', 'fixture-chat', goal, trace=Trace()))
    assert calls == [1]
    report = result.personalization_info['domain_execution']
    assert report['phases'][2:4] == ['repair_candidate', 'execute']
    assert result.tool_result['itinerary']['coverage']['places_requested'] == 4
    assert not result._itinerary_model.get('confirmed_places')


@pytest.mark.parametrize('goal', ['我想去西湖、朋友家。','我想去西湖、断桥。不去西湖。','我想去西湖、断桥或者灵隐寺。'])
def test_unsafe_list(goal):
    assert recover_requested_stops(goal, {'duration_days': 1, 'base_city': '杭州'}) is None
