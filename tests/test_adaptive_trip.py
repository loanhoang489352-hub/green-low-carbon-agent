from types import SimpleNamespace
import pytest
from agent.travel.handler import ItineraryHandler, rank_actions, graph_topics
from agent.travel.selection import selection_demand


def test_graph_ab():
    actions = [{'action': '步行', 'basis': '本次明确选择'},
               {'action': '核对公交接驳', 'basis': '交通'},
               {'action': '核对步行路线', 'basis': '住宿'}]
    topics = graph_topics({'hits': [{'matched_terms': ['步行','未知'], 'content': '步行'}]})
    assert topics == {'步行'}
    assert rank_actions(actions, set()) == actions
    assert rank_actions(actions, topics) == [actions[0], actions[2], actions[1]]


def test_replan():
    point = {'place_index': 1}
    journey = {'days': [{'day': 2, 'places': [point]}], 'task_id': 't', 'task_version': 1}
    work = SimpleNamespace(scenic=False, evidence_pilot=True, journey=journey,
                           coverage={'places_requested': 1}, model={'accommodation_request':'recommend'})
    def step():
        return ItineraryHandler.next_requirement(None, work)
    assert step() == {'action':'confirm_stop', 'day':2, 'place_index':1}
    work.evidence_pilot = False
    assert step()['action'] == 'confirm_stop'
    work.evidence_pilot = True
    task = {'task_id':'t','version':1,'user_id':'u','conversation_id':'c','itinerary':{'journey':journey}}
    with pytest.raises(ValueError, match='confirm stops'):
        selection_demand({'active_domain':'travel','task_envelopes':{'travel':task}},
                         {'type':'travel_hotel','task_id':'t','task_version':1,'hotel_id':'h'},
                         user_id='u',conversation_id='c')
    point['selection_status'] = 'user_confirmed'
    assert step()['action'] == 'clarify_lodging'
    journey['hotels'] = [{'id':'h'}]
    assert step()['action'] == 'choose_hotel'
    journey['selected_hotel'] = journey['hotels'][0]
    assert step() is None
