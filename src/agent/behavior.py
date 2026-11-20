"""Explicit, target-specific behavior evidence; no inferred psychological scores."""
from collections import defaultdict
import math

VERSION = 'behavior-support-v1'
STAGES = {'无意向', '意向', '准备', '行动', '维持'}
TPB = {'attitude', 'subjective_norm', 'perceived_control', 'intention'}
SHIFT = {'social_influence', 'habit_formation', 'individual_self', 'feelings_cognition', 'tangibility'}
KINDS = TPB | {'stage', 'outcome', 'explanation_preference', 'support_preference', 'feasibility', 'withdrawal'}
SOURCES = {'user_report', 'verified_tool'}


def project_behavior(events, behavior_key, scope, prior=None):
    """Recompute corrections/deduplication before any posterior calculation.

    scope names the context AND observation window. Missing responses, intentions
    and clicks are not outcomes. A caller must explicitly supply a versioned
    prior and evidence stratum; this function never selects policy parameters.
    """
    if not isinstance(behavior_key, str) or not behavior_key or not isinstance(scope, str) or not scope:
        raise ValueError('explicit behavior and observation scope required')
    if not isinstance(events, list) or len(events) > 2000:
        raise ValueError('bounded explicit events required')
    records, superseded = {}, set()
    for event in events:
        if not isinstance(event, dict):
            raise ValueError('event must be an object')
        if event.get('behavior_key') != behavior_key or event.get('scope') != scope:
            continue
        eid = event.get('event_id')
        if not isinstance(eid, str) or not 1 <= len(eid) <= 128 or event.get('kind') not in KINDS:
            raise ValueError('invalid explicit event identity or kind')
        if event.get('source') not in SOURCES:
            raise ValueError('explicit observation source required')
        if eid in records:
            if records[eid] != event:
                raise ValueError('event identity reused with different content')
            continue
        if event.get('supersedes'):
            old = records.get(event['supersedes'])
            if not old or old.get('opportunity_id') != event.get('opportunity_id') or (event['kind'] != 'withdrawal' and old['kind'] != event['kind']):
                raise ValueError('correction must reference a prior matching observation')
            superseded.add(event['supersedes'])
        if event['kind'] == 'withdrawal' and not event.get('supersedes'):
            raise ValueError('withdrawal needs an observation reference')
        records[eid] = dict(event)
    active = [e for eid, e in records.items() if eid not in superseded and e['kind'] != 'withdrawal' and e.get('confirmed') is True]
    result = {'schema_version': VERSION, 'behavior_key': behavior_key, 'scope': scope,
              'ttm': {'stage': 'unknown'}, 'tpb': {}, 'elm': {'preference': 'layered', 'processing_route': 'unknown'},
              'shift': [], 'feasibility': 'unknown', 'outcomes': {}, 'posterior': {'status': 'not_configured'}}
    # Conflicting explicit observations stay unresolved rather than selecting
    # an arbitrary last utterance or silently replacing confirmed evidence.
    for kind in TPB | {'stage', 'explanation_preference', 'support_preference', 'feasibility'}:
        rows = [e for e in active if e['kind'] == kind]
        values = {e.get('value') for e in rows if isinstance(e.get('value'), str) and len(e['value']) <= 500}
        value = next(iter(values)) if len(values) == 1 else None
        if kind in TPB:
            result['tpb'][kind] = {'status': 'explicit' if value else 'conflict' if values else 'unknown', 'value': value}
        elif kind == 'stage' and value in STAGES:
            result['ttm'] = {'stage': value, 'status': 'explicit_target_self_report'}
        elif kind == 'explanation_preference' and value in {'brief', 'detailed', 'layered'}:
            result['elm']['preference'] = value
        elif kind == 'support_preference':
            result['shift'] = sorted(values & SHIFT)
        elif kind == 'feasibility' and value in {'feasible', 'infeasible', 'unknown'}:
            # Objective feasibility is tool evidence, separate from TPB control.
            if all(e['source'] == 'verified_tool' for e in rows):
                result['feasibility'] = value
    for source in SOURCES:
        trials = defaultdict(set)
        for e in active:
            if e['kind'] != 'outcome' or e['source'] != source:
                continue
            oid = e.get('opportunity_id')
            if not isinstance(oid, str) or not oid or type(e.get('value')) is not bool:
                raise ValueError('outcome requires an independent opportunity and boolean result')
            trials[oid].add(e['value'])
        result['outcomes'][source] = {'successes': sum(v == {True} for v in trials.values()),
                                      'failures': sum(v == {False} for v in trials.values()),
                                      'conflicts': sum(len(v) > 1 for v in trials.values())}
    if prior is not None:
        if not isinstance(prior, dict) or prior.get('target') != 'eligible_opportunity_completion' or not isinstance(prior.get('version'), str) or not prior['version'] or prior.get('source') not in SOURCES:
            raise ValueError('versioned prior target and observation source required')
        a, b = prior.get('alpha'), prior.get('beta')
        if any(type(v) not in (int, float) or not math.isfinite(v) or v <= 0 for v in (a, b)):
            raise ValueError('positive finite Beta prior required')
        counts = result['outcomes'][prior['source']]
        alpha, beta = a + counts['successes'], b + counts['failures']
        if not math.isfinite(alpha + beta):
            raise ValueError('posterior parameters overflow')
        total = alpha + beta
        mean = alpha / total
        result['posterior'] = {'status': 'computed', 'algorithm': 'beta_bernoulli', 'prior_version': prior['version'],
                               'source': prior['source'], 'alpha': alpha, 'beta': beta, 'mean': mean,
                               'variance': mean * (1 - mean) / (total + 1),
                               'interpretation': 'conditional completion estimate, not treatment effect'}
    return result


def behavior_guardrails():
    """Theory-derived response constraints, with no new scores or rankings."""
    return ('\n行为支持约束：TTM阶段必须针对本次具体行为，旧全局画像不是该行为已确认阶段；'
            'TPB中态度、他人期望、控制感和行动意向只依据明确自述，工具可行性与控制感分别说明。'
            'ELM采用先结论再可展开证据和限制，不能按长短或点击断言用户的心理加工路径。'
            'SHIFT可提供自愿的小行动、提示和可复算反馈，不编造群体规范、不羞辱或强迫。'
            '贝叶斯行为估计只读有来源、目标和时间窗的独立结果；缺回复或接受建议不等于完成/失败，'
            '没有审定先验或真实结果时不报告概率，不把估计写成干预因果收益。')
