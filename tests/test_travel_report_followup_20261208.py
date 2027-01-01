"""Synthetic checks for owned report follow-up without a provider call."""
from agent.core import GreenAgent
from agent.travel.presentation import presentation_snapshot


class Trace:
    def __init__(self):
        self.events = []

    def add(self, *args, **kwargs):
        self.events.append((args, kwargs))

    def to_dict(self):
        return []


class Archive:
    def __init__(self, messages):
        self.messages = messages
        self.reads = []

    def get_archived_history(self, conversation_id, *, user_id):
        self.reads.append((conversation_id, user_id))
        if (conversation_id, user_id) != ('owned', 'synthetic-a'):
            raise LookupError('unavailable')
        return self.messages


def route():
    item = {'type': '地铁', 'score': 1.0, 'distance_km': 4.0,
            'duration_min': 20, 'cost_yuan': 3.0, 'carbon_kg': 0.2}
    return {'request_kind': 'route', 'origin': '合成起点', 'destination': '合成终点',
            'routes': [item], 'recommended': dict(item)}


def agent_with(messages):
    agent = GreenAgent.__new__(GreenAgent)
    agent.short_term_memory = Archive(messages)
    return agent


def source(result=None, status=None):
    if status:
        snap = {'schema_version': 1, 'presentation_status': status,
                'tool_result': {'request_kind': 'route', 'routes': []}}
    else:
        snap = presentation_snapshot({'intent': 'travel_planning', 'tool_result': result or route()})
    return {'role': 'assistant', 'content': '合成旧路线', 'metadata': {'presentation': snap}}


def test_followup_reuses_latest_owned_validated_route():
    agent = agent_with([source()])
    response = agent._existing_travel_report_response('synthetic-a', '请给我 HTML 报告', 'owned', Trace())
    assert response.tool_result['request_kind'] == 'route'
    assert len(response.tool_result['routes']) == 1
    assert '未重新查询' in response.message
    assert agent.short_term_memory.reads == [('owned', 'synthetic-a')]


def test_followup_does_not_cross_account_or_conversation():
    agent = agent_with([source()])
    for user, conversation in [('synthetic-b', 'owned'), ('synthetic-a', 'other')]:
        response = agent._existing_travel_report_response(user, '下载上次出行报告', conversation, Trace())
        assert response.tool_result is None
        assert '没有可恢复' in response.message


def test_followup_rejects_private_and_oversize_snapshots():
    for status in ('omitted_private_location', 'omitted_size_limit'):
        response = agent_with([source(status=status)])._existing_travel_report_response(
            'synthetic-a', '下载上次出行报告', 'owned', Trace())
        assert response.tool_result is None


def test_followup_does_not_reuse_unvalidated_or_superseded_route():
    invalid = route(); invalid['recommended'] = {'type': '自驾'}
    messages = [source(invalid)]
    response = agent_with(messages)._existing_travel_report_response(
        'synthetic-a', '下载上次出行报告', 'owned', Trace())
    assert response.tool_result is None
    messages = [source(), {'role': 'user', 'content': '改目的地'}]
    response = agent_with(messages)._existing_travel_report_response(
        'synthetic-a', '下载上次出行报告', 'owned', Trace())
    assert response.tool_result is None


def test_new_route_or_unrelated_question_uses_normal_planner():
    agent = agent_with([source()])
    assert agent._existing_travel_report_response(
        'synthetic-a', '请改目的地再生成报告', 'owned', Trace()) is None
    assert agent._existing_travel_report_response(
        'synthetic-a', '讲解碳排报告标准', 'owned', Trace()) is None
    assert agent.short_term_memory.reads == []


def test_private_incomplete_snapshot_explains_stage_without_reviving_old_report():
    entry = source(status='omitted_private_location')
    entry['metadata']['personalization'] = {'travel_stage':'choosing'}
    answer = agent_with([source(),entry])._existing_travel_report_response(
        'synthetic-a','为什么没有刚才的行程报告','owned',Trace())
    assert answer.tool_result is None
    assert '尚未形成' in answer.message and '实时位置未保存' in answer.message
