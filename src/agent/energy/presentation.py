"""Minimal display-only household plan; identities, raw profile and private paths omitted."""
import math
from copy import deepcopy
from .response import action_estimate
from .variants import quantified_fields


def _annual(action: dict, field: str):
    raw = action.get(field)
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(raw):
        return None
    return float(raw) if field in quantified_fields(action) else None


def utility_rows(plan, limit=8):
    """Numeric attributes for the in-chat preference mixer; unknown stays None, never invented."""
    try:
        from agent.decision.scorer import ACTION_COMFORT_SCORES
    except Exception:
        ACTION_COMFORT_SCORES = {}
    rows = []
    for index, action in enumerate(plan.actions[:limit]):
        data = action.to_dict()
        aid = str(data.get('id') or f'a{index}')
        difficulty = data.get('difficulty')
        difficulty = int(difficulty) if isinstance(difficulty, (int, float)) and not isinstance(difficulty, bool) else 2
        comfort_norm = float(ACTION_COMFORT_SCORES.get(
            aid,
            0.92 if any(k in aid for k in ('filter', 'standby', 'led', 'fridge', 'washer')) else 0.55,
        ))
        rows.append({
            'id': aid, 'title': str(data.get('title') or '节能行动'),
            'cny': _annual(data, 'estimated_saving_cny'), 'co2': _annual(data, 'estimated_saving_co2_kg'),
            'comfort_norm': round(comfort_norm, 3),
            'effort_norm': round(max(0.25, min(0.95, 1.15 - 0.25 * difficulty)), 3),
            'soft_penalized': bool(comfort_norm < 0.55),
        })
    return rows


def energy_presentation(plan, profile, *, task=None, plan_stage='draft', plan_id=None):
    variants = plan.to_dict()['variant_plans']
    actions={a.id:a for a in plan.actions}
    focus={'comfort':'保持舒适','easy':'少折腾','money':'省钱','environment':'减碳'}.get(profile.priority,'容易开始')
    scoring = getattr(plan, 'scoring_summary', None) or {}
    raw_weights = scoring.get('weights') if isinstance(scoring, dict) else None
    urows = utility_rows(plan)
    eff_stage = plan_stage if plan_stage in ('intake', 'draft', 'confirmed', 'post_action') else 'draft'
    eff_status = 'active' if eff_stage in ('confirmed', 'post_action') else 'draft'
    eff_plan_id = plan_id or getattr(plan, 'id', None)
    result={'request_kind':'energy','energy':{'schema_version':1,'priority':profile.priority,
        'plan_stage': eff_stage, 'plan_status': eff_status,
        **({'plan_id': str(eff_plan_id)} if eff_plan_id else {}),
        'title':'家庭节能行动方案 · '+focus+'优先','variants':{},
        'default_variant':'recommended',
        'basis':f'按已确认的{profile.family_size}人家庭及登记设备筛选，已避开已完成和明确排除的措施。',
        'estimate_note':'收益为年度参考或情景估算，措施可能重叠；不代表实测、净收益或保证收益。',
        'utility_rows': urows,
        'comfort_preserved_count': sum(1 for r in urows if r.get('soft_penalized')),
        **({'weights': {k: float(v) for k, v in raw_weights.items() if k in ('cost', 'carbon', 'comfort', 'effort') and isinstance(v, (int, float))}} if isinstance(raw_weights, dict) else {})}}
    if task:
        result['energy'].update(task_id=task.get('task_id'),task_version=task.get('version'))
    variants={'recommended':{'title':'本次推荐','description':'先从这些行动中选一项尝试',
        'rationale':'已结合本轮明确偏好和设备适用条件确定先后顺序。',
        'distinction_note':'其他按钮用于比较不同重点；调整整体偏好后会重新制定方案。',
        'actions':[a.to_dict() for a in plan.actions[:3]]},**variants}
    for key,variant in variants.items():
        result['energy']['variants'][key]={k:deepcopy(variant[k]) for k in ('title','description','rationale','distinction_note')}
        result['energy']['variants'][key]['actions']=[{
            'id':a['id'],'title':a['title'],'description':a['description'],'fit_reason':a.get('fit_reason',''),
            'estimate_label':action_estimate(actions[a['id']]),'source_ref':a.get('source_ref',''),
            'missing_information':deepcopy(a.get('missing_information') or [])} for a in variant['actions'] if a['id'] in actions]
    return result
