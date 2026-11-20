import copy
import pytest
from agent.behavior import project_behavior, behavior_guardrails

PRIOR = {'alpha': 1.0, 'beta': 1.0, 'version': 'synthetic-only-v1', 'source': 'user_report', 'target': 'eligible_opportunity_completion'}


def event(eid, kind='outcome', value=True, **extra):
    return {'event_id': eid, 'behavior_key': 'commute_transit', 'scope': 'workdays/2026-W46',
            'source': 'user_report', 'confirmed': True, 'opportunity_id': 'commute-1', 'kind': kind, 'value': value, **extra}


def project(events, prior=None):
    return project_behavior(events, 'commute_transit', 'workdays/2026-W46', prior)


def test_bayesian_updates_explicit_trials_and_separates_sources():
    rows = [event('a'), event('b', value=False, opportunity_id='commute-2'), event('c', source='verified_tool', opportunity_id='commute-3')]
    r = project(rows, PRIOR)
    assert r['posterior']['alpha'] == 2 and r['posterior']['beta'] == 2
    assert r['posterior']['mean'] == .5
    assert r['outcomes']['verified_tool']['successes'] == 1


def test_no_silent_prior_and_missing_not_failure():
    r = project([event('i', 'intention', '想尝试'), event('s', 'stage', '准备')])
    assert r['posterior']['status'] == 'not_configured'
    assert r['outcomes']['user_report']['failures'] == 0
    assert r['ttm']['stage'] == '准备'


def test_replay_and_same_opportunity_not_independent_trials():
    rows = [event('a'), event('a'), event('b')]
    before = copy.deepcopy(rows)
    assert project(rows, PRIOR)['posterior']['alpha'] == 2
    assert rows == before


def test_correction_withdrawal_and_conflicting_outcomes_recompute():
    rows = [event('a'), event('b', value=False, supersedes='a')]
    assert project(rows, PRIOR)['posterior']['beta'] == 2
    rows.append(event('c', 'withdrawal', None, supersedes='b'))
    assert project(rows, PRIOR)['posterior']['alpha'] == 1
    assert project(rows, PRIOR)['posterior']['beta'] == 1
    r = project([event('a'), event('b', value=False)], PRIOR)
    assert r['outcomes']['user_report']['conflicts'] == 1
    assert r['posterior']['alpha'] == r['posterior']['beta'] == 1


def test_targets_windows_stage_and_subjective_objective_control_separate():
    rows = [event('x', 'stage', '维持', behavior_key='energy'), event('y', 'stage', '行动', scope='other-window'),
            event('c', 'perceived_control', '担心换乘'), event('f', 'feasibility', 'feasible', source='verified_tool')]
    r = project(rows)
    assert r['ttm']['stage'] == 'unknown'
    assert r['tpb']['perceived_control']['value'] == '担心换乘'
    assert r['feasibility'] == 'feasible'


def test_elm_and_shift_do_not_infer_processing_or_social_norm():
    r = project([event('e', 'explanation_preference', 'detailed'), event('s', 'support_preference', 'habit_formation')])
    assert r['elm'] == {'preference': 'detailed', 'processing_route': 'unknown'}
    assert r['shift'] == ['habit_formation']
    assert r['tpb']['subjective_norm']['status'] == 'unknown'


@pytest.mark.parametrize('value', [0, -1, True, float('nan'), float('inf'), '1', None])
def test_invalid_priors_rejected(value):
    with pytest.raises(ValueError):
        project([], {**PRIOR, 'alpha': value})


@pytest.mark.parametrize('rows', [[event('a'), event('a', value=False)], [event('c', supersedes='absent')],
                                 [event('x', 'withdrawal', None)], [event('a', value='yes')]])
def test_invalid_event_contracts_rejected(rows):
    with pytest.raises(ValueError):
        project(rows, PRIOR)


def test_explicit_confirmation_required():
    assert project([event('a', confirmed=False)], PRIOR)['posterior']['alpha'] == 1


def test_actual_prompt_paths_include_all_framework_boundaries():
    from llm import build_system_prompt
    from llm.client import build_chat_prompt
    from agent.system_prompt import build_react_system_prompt
    for prompt in [build_system_prompt({}), build_react_system_prompt([]), build_chat_prompt('synthetic')[0]['content']]:
        assert behavior_guardrails() in prompt
        assert all(name in prompt for name in ['TTM', 'TPB', 'ELM', 'SHIFT', '贝叶斯'])
