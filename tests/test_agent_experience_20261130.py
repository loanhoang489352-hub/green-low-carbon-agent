"""Independent synthetic evidence and regression gates for procedural lessons."""
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

from agent.context_pack import build_context_pack
from agent.experience import ExperienceStore


CODE = 'travel_recheck_recommendation'
HOLDOUTS = ['holdout1', 'holdout2', 'holdout3']
SUCCESSES = ['success1', 'success2', 'success3']


def _source_dbs(tmp_path):
    feedback, runs = tmp_path / 'feedback.db', tmp_path / 'state.db'
    with sqlite3.connect(feedback) as db:
        db.execute('CREATE TABLE message_feedback(id INTEGER PRIMARY KEY,user_id TEXT,conversation_id TEXT,feedback_type TEXT,comment TEXT)')
        db.execute("INSERT INTO message_feedback VALUES(1,'u','c','dislike','private correction')")
    with sqlite3.connect(runs) as db:
        db.execute('CREATE TABLE agent_runs(run_id TEXT,user_id TEXT,conversation_id TEXT,status TEXT)')
        db.execute("INSERT INTO agent_runs VALUES('r','u','c','done')")
        db.execute('CREATE TABLE agent_run_steps(run_id TEXT,category TEXT)')
        db.execute("INSERT INTO agent_run_steps VALUES('r','travel_planning')")
    return feedback, runs


def _junit(path, failed):
    child = '<failure message="wrong recommendation" />' if failed else ''
    path.write_text(f'<testsuite><testcase classname="travel" name="scenario">{child}</testcase></testsuite>', encoding='utf-8')
    return path


def _candidate(tmp_path):
    feedback, runs = _source_dbs(tmp_path)
    report = _junit(tmp_path / 'old.xml', True)
    store = ExperienceStore(tmp_path / 'experience.db')
    result = store.record_triaged_case(
        lesson_code=CODE, case_id='discovery1', feedback_db=feedback, feedback_id=1,
        run_db=runs, run_id='r', user_id='u', conversation_id='c',
        junit_report=report, junit_case='travel::scenario')
    assert result['status'] == 'candidate' and result['version'] == 1
    return store


def _test_evidence(store, tmp_path, case, failed=False, evidence_id=None):
    report = _junit(tmp_path / f'{case}.xml', failed)
    return store.record_test_report(evidence_id=evidence_id or case, lesson_code=CODE,
                                    case_id=case, report_path=report,
                                    case_name='travel::scenario')


def test_triaged_case_links_real_sources_without_private_text(tmp_path):
    store = _candidate(tmp_path)
    with sqlite3.connect(store.path) as db:
        serialized = str(db.execute('SELECT * FROM evidence').fetchall())
    assert 'private correction' not in serialized
    assert str(tmp_path) not in serialized


def test_bad_or_mismatched_sources_cannot_become_candidate(tmp_path):
    feedback, runs = _source_dbs(tmp_path)
    report = _junit(tmp_path / 'passed.xml', False)
    store = ExperienceStore(tmp_path / 'experience.db')
    common = dict(lesson_code=CODE, case_id='case1', feedback_db=feedback, feedback_id=1,
                  run_db=runs, run_id='r', user_id='u', conversation_id='c',
                  junit_report=report, junit_case='travel::scenario')
    with pytest.raises(ValueError, match='negative user correction'):
        store.record_triaged_case(**{**common, 'user_id': 'other'})
    with pytest.raises(ValueError, match='failing discovery test'):
        store.record_triaged_case(**common)


def test_holdout_regression_activate_revoke_and_prior_version(tmp_path, monkeypatch):
    store = _candidate(tmp_path)
    for case in HOLDOUTS + SUCCESSES:
        assert _test_evidence(store, tmp_path, case) == 'pass'
    with pytest.raises(ValueError, match='optimization evidence reused'):
        store.verify(CODE, holdout_ids=['discovery1.test'] + HOLDOUTS[1:], regression_ids=SUCCESSES)
    with pytest.raises(ValueError, match='independent'):
        store.verify(CODE, holdout_ids=HOLDOUTS, regression_ids=['holdout1'] + SUCCESSES[1:])
    store.verify(CODE, holdout_ids=HOLDOUTS, regression_ids=SUCCESSES)
    assert store.recall('travel', '出行') == []
    store.activate(CODE)
    monkeypatch.setenv('AGENT_EXPERIENCE_ENABLED', '1')
    assert store.recall('travel', '出行')[0]['version'] == 1
    assert store.recall('general', '有效订单') == []
    assert store.recall('travel', '无关问题') == []
    pack = build_context_pack(user_id='u', experience=store.recall('travel', '出行'))
    assert any(section['name'] == 'experience' for section in pack.summary()['sections'])
    store.revoke(CODE)
    assert store.recall('travel', '出行') == []


def test_new_version_keeps_old_verified_version_for_rollback(tmp_path, monkeypatch):
    store = _candidate(tmp_path)
    for case in HOLDOUTS + SUCCESSES:
        _test_evidence(store, tmp_path, case)
    store.verify(CODE, holdout_ids=HOLDOUTS, regression_ids=SUCCESSES)
    store.activate(CODE)
    for kind in ('correction', 'run', 'test'):
        if kind == 'test':
            _test_evidence(store, tmp_path, 'discovery2', True, f'discovery2.{kind}')
        else:
            store.record(evidence_id=f'discovery2.{kind}', kind=kind, lesson_code=CODE,
                         outcome='fail', source_id=f'source2.{kind}', case_id='discovery2')
    assert store.propose(CODE, [f'discovery2.{kind}' for kind in ('correction', 'run', 'test')])['version'] == 2
    later_holdouts = [f'laterholdout{i}' for i in range(3)]
    later_successes = [f'latersuccess{i}' for i in range(3)]
    for case in later_holdouts + later_successes:
        _test_evidence(store, tmp_path, case)
    store.verify(CODE, holdout_ids=later_holdouts, regression_ids=later_successes)
    store.activate(CODE)
    monkeypatch.setenv('AGENT_EXPERIENCE_ENABLED', '1')
    assert store.recall('travel', '出行')[0]['version'] == 2
    store.activate(CODE, 1)
    assert store.recall('travel', '出行')[0]['version'] == 1
    monkeypatch.delenv('AGENT_EXPERIENCE_ENABLED')
    assert store.recall('travel', '出行') == []


def test_multi_case_pattern_only_becomes_prompt_skill_review_candidate(tmp_path):
    store = ExperienceStore(tmp_path / 'experience.db')
    discovery = []
    for case in ('mistake1', 'mistake2', 'mistake3'):
        for kind in ('correction', 'test', 'run'):
            evidence_id = f'{case}.{kind}'
            if kind == 'test':
                _test_evidence(store, tmp_path, case, True, evidence_id)
            else:
                store.record(evidence_id=evidence_id, kind=kind, lesson_code=CODE,
                             outcome='fail', source_id=evidence_id, case_id=case)
            discovery.append(evidence_id)
    store.propose(CODE, discovery)
    for case in HOLDOUTS + SUCCESSES:
        _test_evidence(store, tmp_path, case)
    store.verify(CODE, holdout_ids=HOLDOUTS, regression_ids=SUCCESSES)
    assert store.promotion_readiness(CODE)['status'] == 'not_ready'
    store.activate(CODE)
    assert store.promotion_readiness(CODE) == {
        'status': 'ready_for_manual_review', 'discovery_cases': 3}


def test_same_case_cannot_be_reused_as_independent_holdout(tmp_path):
    store = _candidate(tmp_path)
    store.record(evidence_id='fakeholdout', kind='test', lesson_code=CODE,
                 outcome='pass', source_id='another-test', case_id='discovery1')
    for case in ('holdout2', 'holdout3', 'regression1', 'regression2', 'regression3'):
        store.record(evidence_id=case, kind='test', lesson_code=CODE,
                     outcome='pass', source_id=case, case_id=case)
    with pytest.raises(ValueError, match='independent'):
        store.verify(CODE, holdout_ids=['fakeholdout', 'holdout2', 'holdout3'],
                     regression_ids=['regression1', 'regression2', 'regression3'])


def test_manual_pass_claim_cannot_satisfy_verification(tmp_path):
    store = _candidate(tmp_path)
    for case in HOLDOUTS + SUCCESSES:
        store.record(evidence_id=case, kind='test', lesson_code=CODE, outcome='pass',
                     source_id=case, case_id=case)
    with pytest.raises(ValueError, match='JUnit provenance'):
        store.verify(CODE, holdout_ids=HOLDOUTS, regression_ids=SUCCESSES)


def test_manual_failure_claim_cannot_become_candidate(tmp_path):
    store = ExperienceStore(tmp_path / 'experience.db')
    for kind in ('correction', 'run', 'test'):
        store.record(evidence_id=f'bad.{kind}', kind=kind, lesson_code=CODE,
                     outcome='fail', source_id=f'bad.{kind}', case_id='bad')
    with pytest.raises(ValueError, match='JUnit provenance'):
        store.propose(CODE, [f'bad.{kind}' for kind in ('correction', 'run', 'test')])


def test_legacy_evidence_schema_migrates_under_concurrent_writes(tmp_path):
    path = tmp_path / 'legacy.db'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE evidence (id TEXT PRIMARY KEY, kind TEXT, lesson_code TEXT, '
                   'domain TEXT, step TEXT, outcome TEXT, source_digest TEXT, case_digest TEXT, '
                   'created_at TEXT DEFAULT CURRENT_TIMESTAMP)')
    store = ExperienceStore(path)

    def write(index):
        store.record(evidence_id=f'legacy.{index}', kind='correction', lesson_code=CODE,
                     outcome='fail', source_id=f'source.{index}', case_id=f'case.{index}')

    with ThreadPoolExecutor(max_workers=12) as workers:
        list(workers.map(write, range(24)))
    with sqlite3.connect(path) as db:
        assert db.execute('SELECT COUNT(*) FROM evidence').fetchone()[0] == 24
        assert {row[0] for row in db.execute('SELECT DISTINCT provenance FROM evidence')} == {'manual'}


@pytest.mark.parametrize('eligible', [True, False])
def test_react_route_tool_output_is_checked_before_delivery(monkeypatch, eligible):
    from types import SimpleNamespace
    from agent.core import GreenAgent
    from agent.context_pack import ContextPack
    from agent.trace import Trace
    import agent.tool_dispatcher as dispatcher
    import agent.tools as agent_tools
    import llm
    import user_profile.wiki_context as wiki

    agent = GreenAgent.__new__(GreenAgent)
    agent.profile_manager = SimpleNamespace(get_profile=lambda _: {'user_id': 'u'})
    agent.rag_enabled = False
    agent.intent_recognizer = SimpleNamespace(recognize=lambda _: SimpleNamespace())
    agent._live_search_section = lambda *args: ''
    agent._react_system_prompt = lambda: 'system'
    agent._recent_conversation_history = lambda _: []
    agent._tool_context_for_turn = lambda *args, **kwargs: {}
    agent._context_pack_for_turn = lambda *args, **kwargs: ContextPack((), ())
    monkeypatch.setattr(wiki, 'prepare_wiki_context', lambda *args: {})
    monkeypatch.setattr(llm, 'get_llm_client', lambda: object())
    monkeypatch.setattr(agent_tools, 'get_registry', lambda: SimpleNamespace(list_all=lambda: []))
    routes = [
        {'type': '公交+地铁', 'distance_km': 8, 'duration_min': 25, 'score': .8,
         'recommendation_eligible': eligible},
        {'type': '骑行', 'distance_km': 7, 'duration_min': 22, 'score': .9,
         'recommendation_eligible': False},
    ]
    out = {'origin': '西单', 'destination': '国贸', 'routes': routes,
           'recommended': routes[1], 'weather': {}, 'weights': {}}
    monkeypatch.setattr(dispatcher, 'run_react_loop', lambda *args, **kwargs: {
        'success': True, 'content': '模型编造的数值999kg', 'steps': 1,
        'tool_calls': [{'name': 'travel_planning', 'success': True, 'output': out}]})
    result = agent.chat_react('u', '从西单到国贸怎么走', 'c', trace=Trace(), user_city='北京')
    assert '999kg' not in result.message
    if eligible:
        assert result.tool_result['recommended']['type'] == '公交+地铁'
    else:
        assert result.tool_result is None and '未通过校验' in result.message
