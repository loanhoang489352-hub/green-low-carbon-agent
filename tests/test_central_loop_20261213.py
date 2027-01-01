"""Central loop stage 1: action contract, harness, deciders, loop and chat integration."""
import json
from types import SimpleNamespace

import pytest

from agent.loop import (ACTIONS, CentralLoop, Decision, Harness, LoopRejected, ModelDecider,
                        RuleDecider, openai_tools)
from agent.loop.actions import ACTION_BY_MODEL_NAME, MODEL_NAMES
from agent.trace import JobCancelled, Trace
from agent.turn_runtime import PolicyViolation, runtime
from tests.test_chat_context_trace import agent  # noqa: F401  (shared fixture)


# ---------- action contract ----------

def test_model_function_names_have_no_dots_and_map_back():
    assert all('.' not in name for name in MODEL_NAMES.values())
    assert ACTION_BY_MODEL_NAME[MODEL_NAMES['graph.read']] == 'graph.read'
    tools = openai_tools(['memory.recall', 'graph.read'])
    assert [tool['function']['name'] for tool in tools] == ['memory_recall', 'graph_read']
    assert tools[0]['function']['parameters']['required'] == ['query']
    assert {name for name, action in ACTIONS.items() if action.model_selectable} == {
        'memory.recall', 'graph.read', 'wiki.read', 'knowledge.refine'}


# ---------- harness ----------

def test_harness_rejects_unregistered_and_non_selectable_actions():
    harness = Harness()
    with pytest.raises(LoopRejected):
        harness.admit(Decision('travel.plan', {}, 'model'))
    with pytest.raises(LoopRejected):
        harness.admit(Decision('knowledge.search', {'query': 'x'}, 'model'))
    assert harness.admit(Decision('knowledge.search', {'query': 'x', 'top_k': 5}, 'rules'))
    assert harness.admit(Decision('graph.read', {'query': 'x'}, 'model'))


@pytest.mark.parametrize('arguments', [
    {'query': ''}, {'query': 'x' * 2001}, {'query': 'x', 'top_k': 6}, {'query': 'x', 'limit': 0},
    {'query': 'x', 'extra': 1}, {'query': 5}, {'query': 'x', 'top_k': True}, {},
])
def test_harness_rejects_invalid_arguments(arguments):
    with pytest.raises(LoopRejected):
        Harness().admit(Decision('knowledge.search', arguments, 'rules'))


def test_harness_bounds_model_queries_duplicates_and_required_actions():
    harness = Harness()
    with pytest.raises(LoopRejected):
        harness.admit(Decision('graph.read', {'query': 'x' * 201}, 'model'))
    first = harness.admit(Decision('memory.recall', {'query': 'q', 'limit': 5}, 'model'))
    with pytest.raises(LoopRejected):
        harness.admit(Decision('memory.recall', {'query': 'q', 'limit': 5}, 'model'), [first])
    with pytest.raises(LoopRejected):
        harness.admit(Decision('knowledge.search', {'query': 'q'}, 'model'), [first],
                      required=('knowledge.search',))


def test_harness_caps_total_and_model_actions():
    harness = Harness(max_actions=2, max_model_actions=1)
    first = harness.admit(Decision('graph.read', {'query': 'a'}, 'model'))
    with pytest.raises(LoopRejected):
        harness.admit(Decision('memory.recall', {'query': 'b'}, 'model'), [first])
    second = harness.admit(Decision('wiki.read', {'query': 'c'}, 'rules'), [first])
    with pytest.raises(LoopRejected):
        harness.admit(Decision('graph.read', {'query': 'd'}, 'rules'), [first, second])


# ---------- rule decider ----------

def test_rule_plan_matches_the_pre_loop_pipeline():
    names = lambda plan: [item.action for item in plan]  # noqa: E731
    assert names(RuleDecider.plan('问题', domain='general', rag_ready=True)) == [
        'wiki.read', 'knowledge.search', 'graph.read', 'memory.recall']
    assert names(RuleDecider.plan('问题', domain='general', skip_rag=True)) == ['memory.recall']
    assert names(RuleDecider.plan('问题', domain='general', rag_ready=False)) == [
        'wiki.read', 'graph.read', 'memory.recall']
    assert names(RuleDecider.plan('问题', domain='travel')) == ['wiki.read']
    assert names(RuleDecider.plan('问题', domain='travel', wiki_allowed=False)) == []
    assert RuleDecider.plan('问题', domain='energy') == []


# ---------- model decider ----------

class FakeClient:
    def __init__(self, tool_calls=None, error=None, raises=None):
        self.tool_calls = tool_calls or []
        self.error = error
        self.raises = raises
        self.calls = []

    def chat(self, messages, **kwargs):
        self.calls.append((messages, kwargs))
        if self.raises is not None:
            raise self.raises
        return SimpleNamespace(tool_calls=self.tool_calls, error=self.error, content='')


def test_model_decider_returns_only_admitted_choices():
    client = FakeClient(tool_calls=[
        {'id': '1', 'name': 'memory_recall', 'arguments': json.dumps({'query': '通勤', 'limit': 3})},
        {'id': '2', 'name': 'graph_read', 'arguments': {'query': '碳排放'}}])
    decisions = ModelDecider(lambda: client).propose(
        '问题', optional=['memory.recall', 'graph.read', 'wiki.read'])
    assert [(item.action, item.origin, item.arguments) for item in decisions] == [
        ('memory.recall', 'model', {'query': '通勤', 'limit': 3}),
        ('graph.read', 'model', {'query': '碳排放'})]
    messages, kwargs = client.calls[0]
    assert kwargs['max_retries'] == 0 and kwargs['timeout'] <= 8
    assert [tool['function']['name'] for tool in kwargs['tools']] == ['memory_recall', 'graph_read', 'wiki_read']
    # The decision prompt carries the user's words only: no identity, no keys.
    assert all(set(message) == {'role', 'content'} for message in messages)


def test_model_decider_drops_everything_invalid():
    calls = [
        {'id': '1', 'name': 'travel_plan', 'arguments': '{}'},
        {'id': '2', 'name': 'knowledge_search', 'arguments': '{}'},
        {'id': '3', 'name': 'graph_read', 'arguments': 'not json'},
        {'id': '4', 'name': 'graph_read', 'arguments': '{"query":""}'},
        {'id': '5', 'name': 'graph_read', 'arguments': '[1]'},
        'not a dict',
    ]
    assert ModelDecider(lambda: FakeClient(tool_calls=calls)).propose('问题', optional=['graph.read']) == []


def test_model_decider_deduplicates_and_caps():
    calls = [
        {'id': '1', 'name': 'graph_read', 'arguments': '{"query":"a"}'},
        {'id': '2', 'name': 'graph_read', 'arguments': '{"query":"a"}'},
        {'id': '3', 'name': 'memory_recall', 'arguments': '{"query":"b"}'},
        {'id': '4', 'name': 'wiki_read', 'arguments': '{"query":"c"}'}]
    decisions = ModelDecider(lambda: FakeClient(tool_calls=calls)).propose(
        '问题', optional=['graph.read', 'memory.recall', 'wiki.read'])
    assert [item.action for item in decisions] == ['graph.read', 'memory.recall']


def test_model_decider_reports_no_decision_on_failure():
    assert ModelDecider(lambda: FakeClient(raises=RuntimeError('boom'))).propose('问题', optional=['graph.read']) is None
    assert ModelDecider(lambda: FakeClient(error='timeout')).propose('问题', optional=['graph.read']) is None
    assert ModelDecider(lambda: FakeClient()).propose('问题', optional=['graph.read']) == []
    client = FakeClient(tool_calls=[{'id': '1', 'name': 'graph_read', 'arguments': '{"query":"a"}'}])
    assert ModelDecider(lambda: client).propose('问题', optional=[]) == []
    assert client.calls == []


def test_model_decider_does_not_call_the_model_without_budget():
    from agent.run_context import RunContext, activate_run, current_run
    client = FakeClient(tool_calls=[{'id': '1', 'name': 'graph_read', 'arguments': '{"query":"a"}'}])
    decider = ModelDecider(lambda: client)
    with activate_run(RunContext('alice', 'c1')):
        current_run().budget.timeout_seconds = 5
        assert decider.propose('问题', optional=['graph.read']) is None
        current_run().budget.timeout_seconds = 120
        current_run().budget.max_model_calls = 1
        assert decider.propose('问题', optional=['graph.read']) is None
    assert client.calls == []


# ---------- loop ----------

def drive(loop, adapters, **kwargs):
    scheduler = runtime(loop.trace)
    loop.attach(scheduler)
    return scheduler, scheduler.drive(loop.gather(adapters, **kwargs))


def test_loop_runs_required_then_the_model_chosen_subset():
    trace, calls = Trace(), []

    def knowledge(query, top_k=5):
        calls.append(('knowledge', query, top_k))
        return ['doc']

    def memory(query, limit=5):
        calls.append(('memory', query, limit))
        return []

    def graph(query):
        calls.append(('graph', query))
        return {'status': 'ok', 'hits': [{'title': 't'}]}

    rule_optional = [Decision('memory.recall', {'query': '问题', 'limit': 5}),
                     Decision('graph.read', {'query': '问题'})]
    decider = SimpleNamespace(propose=lambda message, **kwargs: [
        Decision('memory.recall', {'query': 'm', 'limit': 2}, 'model')])
    loop = CentralLoop(goal={'domain': 'general'}, trace=trace, decider=decider)
    scheduler, evidence = drive(loop, {'knowledge.search': knowledge, 'memory.recall': memory, 'graph.read': graph},
                                message='问题',
                                required=[Decision('knowledge.search', {'query': '问题', 'top_k': 5})],
                                optional=rule_optional)
    assert calls == [('knowledge', '问题', 5), ('memory', 'm', 2)]
    assert evidence['knowledge.search'] == ['doc'] and evidence['memory.recall'] == []
    assert loop.outcomes == {'knowledge.search': 'done', 'memory.recall': 'skipped'}
    assert [node['action'] for node in scheduler.events] == ['knowledge.search', 'loop.decide', 'memory.recall']
    assert [entry['action'] for entry in loop.ledger] == ['knowledge.search', 'loop.decide', 'memory.recall']
    labels = [step['label'] for step in trace.to_dict()]
    assert '判断目标与信息缺口' in labels and '更新本轮计划' in labels
    assert loop.report()['decider'] == 'model' and loop.report()['iterations'] == 2


@pytest.mark.parametrize('decider', [None, SimpleNamespace(propose=lambda message, **kwargs: None)])
def test_loop_keeps_the_rule_plan_without_a_model_decision(decider):
    calls = []
    optional = [Decision('graph.read', {'query': '问题'})]
    loop = CentralLoop(goal={'domain': 'general'}, decider=decider)
    drive(loop, {'graph.read': lambda query: calls.append(query) or {'status': 'no_terms', 'hits': []}},
          message='问题', required=[], optional=optional)
    assert calls == ['问题']
    assert loop.outcomes == {'graph.read': 'skipped'}
    assert loop.report()['decider'] == 'rules'


def test_loop_continues_after_a_failed_action():
    def broken(query, top_k=5):
        raise RuntimeError('down')

    def memory(query, limit=5):
        return [{'content': 'x'}]

    loop = CentralLoop(goal={})
    _, evidence = drive(loop, {'knowledge.search': broken, 'memory.recall': memory}, message='q',
                       required=[Decision('knowledge.search', {'query': 'q'}),
                                 Decision('memory.recall', {'query': 'q', 'limit': 5})])
    assert evidence['knowledge.search'] is None and evidence['memory.recall'] == [{'content': 'x'}]
    assert loop.outcomes == {'knowledge.search': 'failed', 'memory.recall': 'done'}


@pytest.mark.parametrize('error', [JobCancelled(), PolicyViolation('x')])
def test_loop_does_not_swallow_stop_signals(error):
    def raiser(**kwargs):
        raise error

    loop = CentralLoop(goal={})
    with pytest.raises(type(error)):
        drive(loop, {'knowledge.search': raiser}, message='q',
              required=[Decision('knowledge.search', {'query': 'q'})])


def test_loop_marks_missing_adapter_unavailable_and_stops_at_iteration_cap():
    loop = CentralLoop(goal={})
    _, evidence = drive(loop, {}, message='q', required=[Decision('graph.read', {'query': 'q'})])
    assert loop.outcomes == {'graph.read': 'unavailable'} and evidence == {}

    calls = []
    required = [Decision('knowledge.search', {'query': f'q{index}', 'top_k': 1}) for index in range(7)]
    loop = CentralLoop(goal={}, harness=Harness(max_actions=10))
    drive(loop, {'knowledge.search': lambda query, top_k=5: calls.append(query) or []}, message='q',
          required=required)
    assert len(calls) == CentralLoop.MAX_ITERATIONS


def test_evaluate_reports_the_decision_and_remaining_problems():
    trace = Trace()
    loop = CentralLoop(goal={}, trace=trace)
    loop.evaluate('ask_user', SimpleNamespace(personalization_info={
        'domain_execution': {'validation': {'status': 'waiting_user', 'problems': ['missing_origin']}}}))
    step = trace.to_dict()[-1]
    assert step['status'] == 'waiting_user'
    assert step['detail']['public_args']['decision'] == 'ask_user'
    assert step['detail']['public_args']['problems'] == ['missing_origin']


# ---------- chat_enhanced integration ----------

def _prepare_general_turn(agent, monkeypatch, calls):
    import knowledge.neo4j_projection as graph
    import llm
    import user_profile.wiki_context as wiki_context

    def chat(messages, **kwargs):
        calls.append(('model', 'tools' in kwargs))
        if 'tools' in kwargs:
            return SimpleNamespace(content='', error=None, tool_calls=[
                {'id': '1', 'name': 'memory_recall', 'arguments': '{"query":"预算","limit":2}'}])
        return SimpleNamespace(content='回答', error=None, tool_calls=[])

    monkeypatch.setattr(llm, 'get_llm_client', lambda user_id: SimpleNamespace(chat=chat))
    agent.dynamic_updater = SimpleNamespace(analyze_message=lambda *args, **kwargs: {})
    agent._apply_dynamic_updates = lambda *args: {}
    agent._get_recent_memories = lambda *args: []
    agent._recall_memories = lambda query, user_id, limit=5: (
        calls.append(('memory', query, limit)) or [{'type': 'memory', 'content': '预算123元', 'importance': .8}])
    agent.rag_enabled = True
    agent.rag_engine = SimpleNamespace(
        retrieve=lambda query, top_k=5: calls.append(('knowledge', query, top_k)) or [])
    monkeypatch.setattr(wiki_context, 'prepare_wiki_context',
                        lambda *args, **kwargs: calls.append(('wiki',)) or {'enabled': True, 'sources': [], 'fingerprint': 'f'})
    monkeypatch.setattr(graph, 'retrieve_graph_knowledge',
                        lambda query: calls.append(('graph', query)) or {'status': 'no_terms', 'hits': [], 'query': {}})
    agent._live_search_section = lambda *args, **kwargs: ''
    agent._generate_personalized_response = lambda *args, **kwargs: {
        'message': '回答', 'suggestions': [], 'cacheable': False}
    agent.recommendation_engine = SimpleNamespace(generate_recommendations=lambda *args, **kwargs: [])
    agent.use_llm = True


def test_chat_general_branch_rechecks_missing_docs_after_personal_memory(agent, monkeypatch):  # noqa: F811
    monkeypatch.setenv('GREEN_AGENT_LOOP_DECIDER', 'model')
    calls = []
    _prepare_general_turn(agent, monkeypatch, calls)
    response = agent.chat_enhanced('alice', '什么是碳排放')
    assert [call[0] for call in calls if call[0] != 'model'] == ['knowledge', 'memory', 'knowledge']
    assert ('knowledge', '碳排放', 3) in calls
    assert ('memory', '预算', 2) in calls
    report = response.personalization_info['runtime']['loop']
    assert report['decider'] == 'model'
    assert report['evidence'] == {'knowledge.search': 'skipped', 'memory.recall': 'done',
                                  'knowledge.refine': 'skipped'}
    assert report['reviews'] == [{'action': 'knowledge.refine', 'reason': 'missing_document'}]
    labels = [step['label'] for step in response.trace]
    assert '判断目标与信息缺口' in labels and '更新本轮计划' in labels and '评估目标完成度' in labels


def test_chat_general_branch_rules_mode_runs_the_whole_plan(agent, monkeypatch):  # noqa: F811
    monkeypatch.setenv('GREEN_AGENT_LOOP_DECIDER', 'rules')
    monkeypatch.setenv('GREEN_AGENT_LOOP_PARALLEL_GATHER', '0')
    calls = []
    _prepare_general_turn(agent, monkeypatch, calls)
    response = agent.chat_enhanced('alice', '什么是碳排放')
    # Required evidence first, then the optional actions in rule order.
    assert [call[0] for call in calls if call[0] != 'model'] == ['knowledge', 'wiki', 'graph', 'memory']
    assert not any(call == ('model', True) for call in calls)
    assert response.personalization_info['runtime']['loop']['decider'] == 'rules'
