"""Held-out evidence and contingency decisions. No network calls."""
from types import SimpleNamespace as Obj
import json

import pytest

from agent.loop import CentralLoop, Decision, ModelDecider
from agent.turn_runtime import TurnRuntime
from agent.trace import Trace, JobCancelled
from agent.travel.objectives import followups
from agent.travel.proposal import parse_proposal, install_proposal
from agent.travel.strategies import compare
from tests.test_domain_actions_20261213 import sample


def doc(key, grade='unverified'):
    return Obj(id=key, metadata={'evidence_status': grade}, content='PRIVATE_DOC_TEXT')


Q = '碳标签和产品碳足迹有什么区别？'
REFINE = {'name':'knowledge_refine', 'arguments':{'query':'产品碳足迹'}}
SPARE = {'name':'graph_read', 'arguments':{'query':'碳标签', 'after_empty':True}}


def gather(primary, actions, fine=(), *, graph=None, query=Q):
    client_calls, executed = [], []
    def chat(messages, **params):
        client_calls.append((messages, params))
        return Obj(tool_calls=actions, error=None)
    def source(name, result):
        def lookup(query):
            executed.append(name)
            if isinstance(result, BaseException):
                raise result
            return result
        return lookup
    trace = Trace()
    rt = TurnRuntime(trace)
    loop = CentralLoop(goal={'domain':'general'}, trace=trace,
                       decider=ModelDecider(lambda: Obj(chat=chat))).attach(rt)
    rt.drive(loop.gather({'knowledge.search':source('base', primary),
                          'knowledge.refine':source('refine', fine),
                          'graph.read':source('graph', graph or {'status':'ok','hits':[{}]})},
                         message=query, required=[Decision('knowledge.search', {'query':query})],
                         optional=[Decision('graph.read', {'query':query})]))
    return loop, client_calls, executed, trace.to_dict()


def test_observe_before_one_decision_and_reuse_confirmed_grade():
    loop, calls, executed, trace = gather([doc('a','verified_current')],[REFINE])
    assert executed == ['base']
    assert len(calls) == 1
    assert loop.report()['first_search']['verified_current'] == 1
    assert 'verified_current' in calls[0][0][0]['content']
    assert 'PRIVATE_DOC_TEXT' not in json.dumps(calls)
    assert 'knowledge_refine' not in [t['function']['name'] for t in calls[0][1]['tools']]
    assert [s['action'] for s in loop.ledger] == ['knowledge.search','loop.decide']
    assert Q not in json.dumps(trace, ensure_ascii=False)


@pytest.mark.parametrize('secondary,branch', [([], 'execute'), (RuntimeError('fail'),'execute'),
                                               ([doc('b','source_linked')], 'skip')])
def test_observation_switches_second_tool_without_extra_model_call(secondary,branch):
    loop, calls, executed, trace = gather([], [REFINE, SPARE], secondary)
    assert len(calls) == 1
    assert executed == ['base','refine'] + (['graph'] if branch == 'execute' else [])
    assert loop.report()['branches'][-1] == {'action':'graph.read', 'decision':branch}
    assert loop.report()['iterations'] == len(executed)
    assert any(step['label']=='根据检索结果调整计划' for step in trace)


def test_keep_distinct_chunks_without_upgrading_evidence_or_exceeding_budget():
    rows = [doc(str(i)) for i in range(5)]
    loop, _, _, _ = gather(rows,[REFINE], [rows[0],doc('new','verified_historical'),doc('other')])
    docs = loop.documents()
    assert len(docs)==len(set(r.id for r in docs))==5
    assert docs[0].id=='0'
    assert next(r for r in docs if r.id=='new').metadata['evidence_status']=='verified_historical'


@pytest.mark.parametrize('phrase', ['北京', Q, Q[:-1], ' ', '产品\n碳足迹'])
def test_no_query_invention_or_orphan_condition(phrase):
    _,_,calls,_ = gather([], [{'name':'knowledge_refine','arguments':{'query':phrase}},SPARE])
    assert calls == ['base']


def test_broken_adapter_is_not_retried_and_cancellation_is_never_evidence():
    loop,_,calls,_ = gather(RuntimeError('offline'), [REFINE])
    assert calls == ['base'] and loop.outcomes['knowledge.search']=='failed'
    with pytest.raises(JobCancelled):
        gather([], [REFINE,SPARE], JobCancelled())


def test_conditional_first_and_repeated_different_arguments_are_denied():
    _,_,calls,_ = gather([], [SPARE, REFINE, {'name':'knowledge_refine','arguments':{'query':'碳标签'}}])
    assert calls == ['base','refine']


def test_graph_without_hits_is_empty():
    loop,_,calls,_ = gather([], [{'name':'graph_read','arguments':{'query':'碳标签'}},
                                {'name':'knowledge_refine','arguments':{'query':'碳标签','after_empty':True}}],
                             graph={'status':'ok','hits':[]})
    assert calls == ['base','graph','refine']
    assert loop.outcomes['graph.read']=='skipped'


def test_travel_only_activates_contingency_when_one_result(monkeypatch):
    monkeypatch.setenv('GREEN_AGENT_LOOP_DECIDER','model')
    monkeypatch.setenv('GREEN_AGENT_CENTRAL_LOOP','1')
    model = dict(duration_days=1,base_city='杭州')
    payload = dict(schema_version=1,days=[dict(day=1,city='杭州',stops=[dict(name='西湖')])],
                   compare_by=['duration'],if_single='fare')
    install_proposal(model,parse_proposal(payload,model))
    trace = Trace()
    assert len(compare(sample(),model,trace=trace)) == 2
    checks = trace.to_dict()[-1]['detail']['public_args']['checks']
    assert [c['action'] for c in checks if c['origin']=='model_if_single']==['fare']
    assert not any(f=='fare' for f,_ in followups(model,set(),intercity=False))
    monkeypatch.setenv('GREEN_AGENT_LOOP_DECIDER','rules')
    assert all(origin=='fallback' for _,origin in followups(model,set(),intercity=True))
    for value in ('duration','report.check',{},['walk']):
        assert 'if_single' not in parse_proposal(dict(payload,if_single=value),model)


def test_invalid_intervening_call_cannot_retarget_fallback():
    _, _, executed, _ = gather([], [REFINE, {'name': 'invalid', 'arguments': {}}, SPARE])
    assert executed == ['base', 'refine']

