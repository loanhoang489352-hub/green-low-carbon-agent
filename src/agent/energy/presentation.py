"""Minimal display-only household plan; identities, raw profile and private paths omitted."""
from copy import deepcopy
from .response import action_estimate


def energy_presentation(plan, profile, *, task=None):
    variants = plan.to_dict()['variant_plans']
    actions={a.id:a for a in plan.actions}
    focus={'comfort':'保持舒适','easy':'少折腾','money':'省钱','environment':'减碳'}.get(profile.priority,'容易开始')
    result={'request_kind':'energy','energy':{'schema_version':1,'priority':profile.priority,
        'title':'家庭节能行动方案 · '+focus+'优先','variants':{},
        'default_variant':'recommended',
        'basis':f'按已确认的{profile.family_size}人家庭及登记设备筛选，已避开已完成和明确排除的措施。',
        'estimate_note':'收益为年度参考或情景估算，措施可能重叠；不代表实测、净收益或保证收益。'}}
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
