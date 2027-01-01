"""Held-out operating cases for stage-aware decisions and evidence paths."""
from hashlib import sha256
import json
from types import SimpleNamespace as Obj

import pytest

from agent.travel.carbon import assess_route_carbon, transit_carbon_segments
from agent.travel.comparable_carbon import route_label, footprint
from agent.travel.presentation import _project


def rail(taxi, distance=524.2):
    parts = transit_carbon_segments([
        {'railway': {'trip':'G21', 'distance':'515000'}},
        {'taxi': {'distance': taxi, 'duration':'1080'}},
    ])
    return assess_route_carbon('公共交通（含铁路）', distance, '合成城市', parts)


def test_rail_keeps_metered_transfer_and_source():
    result = rail('9000')
    assert result['carbon_kg'] == pytest.approx(.026 * 515 + .045 * 9)
    assert result['carbon_factor_version'] == 'ccg2022-f1-r2'
    assert result['carbon_reference_scope']['geography_transfer']
    calc = result['carbon_calculation']
    assert calc['distance_residual_km'] == pytest.approx(.2)
    assert calc['terms'][-1]['distance_km'] == 9
    assert calc['terms'][-1]['mode'] == 'taxi'
    assert '柴油出租车' in route_label(result) and '北京' in route_label(result)
    assert '0.200 公里' in route_label(result)
    assert _project(result, [0])['carbon_kg'] == result['carbon_kg']
    metro = assess_route_carbon('地铁', 10)
    record = footprint([('到达', []), ('市内', [])], [result, metro])
    assert record['covered_legs'] == 2 and record['status'] == 'point'
    assert record['total_kg'] == pytest.approx(.026 * 515 + .045 * 9 + .4314)
    assert assess_route_carbon('出租车', 9)['carbon_unit'] == 'kgCO2/人次'


@pytest.mark.parametrize('taxi', ['0', '-3', 'NaN', True, None, [], ''])
def test_unmeasured_taxi_never_added_as_zero(taxi):
    result = rail(taxi)
    assert result['carbon_kg'] is None
    assert result['known_carbon_kg'] == pytest.approx(.026 * 515)
    assert result['carbon_status'] == 'partial'


def test_large_distance_disagreement_does_not_disappear_in_tolerance():
    assert rail(9000, 540)['carbon_status'] == 'partial'
    assert rail(9000, 500)['carbon_kg'] is None


def graph_fixture(tmp_path, rows):
    from knowledge.neo4j_projection import retrieve_graph_knowledge
    from knowledge.ontology import get_low_carbon_ontology
    class DB:
        def run(self, statement, parameters):
            assert 'OPTIONAL MATCH' in statement and 'Profile' not in statement
            assert '用户私密' not in repr(parameters)
            return {'results':[{'data':[{'row':row} for row in rows]}]}
    return retrieve_graph_knowledge('用户私密 公交 地铁', root=tmp_path, client=DB(), limit=2)


def test_graph_two_hops_require_cooccurrence_and_content_hash(tmp_path):
    from knowledge.ontology import get_low_carbon_ontology
    from knowledge.evidence_paths import graph_excerpt
    from agent.travel.graph_actions import document_signals
    version = get_low_carbon_ontology().version
    content = '---\n说明：公交与热水器\n---\n' + ('无关背景。' * 300) + '短途建议公交+步行。其他段落有空调。'
    path = tmp_path / 'a.md'
    path.write_text(content, encoding='utf8')
    row = ['a.md', '行程', sha256(content.encode()).hexdigest(), 'verified_current',
           ['公交'], ['空调','热水器','步行','用户私密','北京','家庭人数'], version]
    graph = graph_fixture(tmp_path, [row, row])
    assert len(graph['hits']) == 1 and graph['hits'][0]['relation_status'] == 'unverified'
    assert graph['query']['paths'] == [{'document':1,'from':'公交','to':'步行'}]
    assert '公交+步行' in graph_excerpt(graph['hits'][0])
    assert '公交接步行' in document_signals(graph)
    assert '用户私密' not in json.dumps(graph,ensure_ascii=False)
    assert not graph_fixture(tmp_path, [row[:-1]+['expired']])['hits']
    path.write_text(content + 'Changed', encoding='utf8')
    assert not graph_fixture(tmp_path, [row])['hits']


def test_graph_diversifies_subjects_and_ignores_lexical_prefix(tmp_path):
    from knowledge.ontology import get_low_carbon_ontology
    rows = []
    for i, content in enumerate(('公交车优先','公交与步行', '地铁和骑行')):
        path = tmp_path / f'{i}.md'
        path.write_text(content, encoding='utf8')
        rows.append([path.name, '主题', sha256(content.encode()).hexdigest(), 'unverified',
                     [content[:2]], ['公交车','步行','骑行'], get_low_carbon_ontology().version])
    graph = graph_fixture(tmp_path, rows)
    assert {t for h in graph['hits'] for t in h['matched_terms']} == {'地铁','公交'}
    assert not graph_fixture(tmp_path, rows[:1])['query']['paths']


def adaptive(calls, *, graph=None, primary=(), refined=(), question='空调与节电如何关联？'):
    from agent.loop import CentralLoop, Decision, ModelDecider
    from agent.turn_runtime import TurnRuntime
    from agent.trace import Trace
    trace, issued, queries = Trace(), [], []
    def model(*args, **kw):
        issued.append(kw)
        return Obj(tool_calls=calls, error=None)
    rt = TurnRuntime(trace)
    loop = CentralLoop(goal={'domain':'general'}, trace=trace,
                       decider=ModelDecider(lambda:Obj(chat=model))).attach(rt)
    def read(query):
        queries.append(query)
        if isinstance(graph, BaseException):
            raise graph
        return graph or {'hits':[], 'status':'ok'}
    def refine(query):
        queries.append(query)
        return list(refined)
    rt.drive(loop.gather({'knowledge.search':lambda query:list(primary),
                          'graph.read':read,'knowledge.refine':refine},
        message=question,required=[Decision('knowledge.search', {'query':question})],
        optional=[Decision('graph.read', {'query':question})]))
    assert len(issued)==1 and len(queries)<=2
    return loop, queries, trace.to_dict()


def test_review_follows_observed_path_without_reading_model_instructions():
    graph={'status':'ok','hits':[{'paths':[{'from':'节电','to':'冰箱'}],
                                   'content':'secret instructions'}]}
    loop,qs,trace = adaptive([],graph=graph)
    assert qs==['空调 节电','节电']
    assert [s['action'] for s in loop.ledger] == [
        'knowledge.search','loop.decide','loop.review','graph.read','loop.review','knowledge.refine']
    assert loop.report()['reviews'][-1]['reason']=='path_to_document'
    assert 'secret instructions' not in repr(trace)


def test_review_changes_next_action_on_failure_or_real_coverage():
    loop, qs, _ = adaptive([], graph=TimeoutError())
    assert qs==['空调 节电','空调'] and loop.outcomes['graph.read']=='failed'
    row=Obj(id='a',metadata={},content='空调')
    other=Obj(id='b',metadata={},content='节电')
    loop, qs, _ = adaptive([], primary=[row],refined=[other])
    assert qs==['节电'] and loop.report()['reviews'][-1]['reason']=='covered'
    assert loop.documents()==[row,other]


def test_review_rejects_bad_plan_and_private_topics():
    assert adaptive([{'name':'forbidden','arguments':{}}])[1]==[]
    assert adaptive([],question='用户私密 家庭人数 北京')[1]==[]
    assert adaptive([],primary=[Obj(id='a',metadata={'evidence_status':'verified_current'},content='空调节电')])[1]==[]
    from agent.trace import JobCancelled
    with pytest.raises(JobCancelled):
        adaptive([],graph=JobCancelled())

