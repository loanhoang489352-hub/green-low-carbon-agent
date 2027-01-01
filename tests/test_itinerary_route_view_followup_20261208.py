"""A repeated route-view clarification reuses owned, observed itinerary legs."""
from agent.core import GreenAgent
from agent.travel.presentation import presentation_snapshot


class Trace:
    def add(self, *args, **kwargs):
        pass
    def to_dict(self):
        return []


class Archive:
    def __init__(self, history):
        self.history = history
        self.reads = []
    def get_archived_history(self, conversation_id, *, user_id):
        self.reads.append((conversation_id, user_id))
        if (conversation_id, user_id) != ('owned', 'synthetic-a'):
            raise LookupError('unavailable')
        return self.history


def snapshot():
    data = {'request_kind': 'itinerary', 'itinerary': {
        'days': [{'day': 1, 'city': '合成城市', 'places': [], 'legs': [
            {'status': 'verified', 'origin': 'a', 'destination': 'b',
             'routes': [{'type': '公交', 'polyline': '1,1;2,2'}]}]},
            {'day': 2, 'city': '合成城市', 'places': [], 'legs': [],
             'unresolved_places': [{'status': 'unmatched', 'name': '合成待核实地点'}]}],
        'coverage': {'legs_requested': 2, 'legs_verified': 1, 'partial': True, 'status': 'partial'}}}
    return presentation_snapshot({'intent': 'travel_planning', 'tool_result': data})


def agent(history):
    instance = GreenAgent.__new__(GreenAgent)
    instance.short_term_memory = Archive(history)
    return instance


def old_result():
    return {'role': 'assistant', 'content': '合成行程', 'metadata': {'presentation': snapshot()}}


def test_view_button_complaint_reopens_known_route_without_provider():
    instance = agent([old_result()])
    response = instance._existing_itinerary_routes_response(
        'synthetic-a', '按钮：“查看这条路线”点不开', 'owned', Trace())
    assert response.tool_result['request_kind'] == 'itinerary'
    assert '已查询 1/2 段' in response.message
    assert '尚未查到的路段' in response.message
    assert instance.short_term_memory.reads == [('owned', 'synthetic-a')]


def test_all_after_route_clarification_does_not_repeat_question():
    history = [old_result(), {'role': 'user', 'content': '查看这条路线点不开'},
               {'role': 'assistant', 'content': '你要查看哪条路线？'}]
    response = agent(history)._existing_itinerary_routes_response(
        'synthetic-a', '所有', 'owned', Trace())
    assert response.tool_result['request_kind'] == 'itinerary'
    assert '已重新展示' in response.message
    assert '哪条路线' not in response.message


def test_all_without_route_clarification_and_new_planning_stay_normal():
    instance = agent([old_result(), {'role': 'assistant', 'content': '今天想做什么？'}])
    assert instance._existing_itinerary_routes_response('synthetic-a', '所有', 'owned', Trace()) is None
    assert instance._existing_itinerary_routes_response('synthetic-a', '重新规划从甲到乙路线', 'owned', Trace()) is None


def test_foreign_or_superseded_or_private_snapshot_not_reused():
    assert agent([old_result()])._existing_itinerary_routes_response(
        'synthetic-b', '查看当前所有路线', 'owned', Trace()) is None
    assert agent([old_result(), {'role': 'user', 'content': '改目的地'}])._existing_itinerary_routes_response(
        'synthetic-a', '查看当前所有路线', 'owned', Trace()) is None
    private = old_result()
    private['metadata']['presentation'] = {'schema_version': 1,
        'presentation_status': 'omitted_private_location', 'tool_result': {'request_kind': 'itinerary'}}
    assert agent([private])._existing_itinerary_routes_response(
        'synthetic-a', '查看当前所有路线', 'owned', Trace()) is None
