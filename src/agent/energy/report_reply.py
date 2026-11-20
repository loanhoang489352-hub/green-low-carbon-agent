"""Validate report handoff against the current account, without resuming a session."""
import re

_REPLY = re.compile(r'\A关于家庭节能方案 (plan-[A-Za-z0-9_-]{1,80})\r?\n问题：([^\r\n]{1,2000})\r?\n我的回答：([\s\S]{1,4000})\Z')


def resolve_report_reply(user_id, message, *, load_owned=None):
    """None for ordinary chat; invalid result never leaks another plan's data.

    Caller text and titles remain untrusted data; only DB ownership is a gate.
    The returned answer is the user's statement, never the question's examples.
    """
    if not str(message).startswith('关于家庭节能方案 '):
        return None
    matched = _REPLY.fullmatch(str(message).strip())
    if not matched:
        return {'valid': False, 'error': '方案反馈格式不完整，请从你的方案页重新提交，或直接描述需要调整的内容。'}
    plan_id, question, answer = matched.groups()
    if load_owned is None:
        from .household_store import load_owned_plan
        load_owned = load_owned_plan
    plan = load_owned(user_id, plan_id)
    if plan is None:
        return {'valid': False, 'error': '当前账号无法读取这份方案，请登录生成方案的账号，或直接开始新的家庭节能规划。'}
    return {'valid': True, 'plan_id': plan_id, 'question': question, 'answer': answer.strip(),
            'actions': [str(getattr(action, 'title', ''))[:160] for action in plan.actions[:6]]}


def apply_report_answer(manager, user_id, reply, *, hints=None):
    """Only answer text supplies a value; question examples are never facts."""
    if manager is None or not reply or not reply.get('valid'):
        return []
    patterns = {'shower_flow_lpm': r'花洒|每分钟.*升',
                'shower_minutes': r'淋浴.*(?:几|多少)分钟',
                'showers_per_person_week': r'每(?:人每)?周.*(?:几|多少)次',
                'family_size': r'几口人|家庭人数|家里.*几个人',
                'monthly_electricity_bill': r'每月电费|月电费',
                'home_size_sqm': r'房子.*(?:平米|平方)|住房面积',
                'water_price_per_m3': r'水价.*(?:吨|立方)',
                'appliances': r'正在使用哪些电器'}
    fields = [field for field, pattern in patterns.items() if re.search(pattern, reply['question'])]
    if len(fields) != 1:
        return []
    from .intake import strict_intake_answer, intake_reply_control
    from .personalization import resolve_profile, remember_confirmed, remember_intake_status
    from .household_store import load_profile, save_profile
    from .delegation import get_delegation_level
    if get_delegation_level(user_id) == 3:
        return []
    field = fields[0]
    value = strict_intake_answer(field, reply['answer'], hints)
    profile, _ = resolve_profile(user_id, manager.get_profile(user_id, refresh=True), load_profile(user_id))
    if value is not None:
        setattr(profile, field, value)
        saved = remember_confirmed(manager, user_id, profile, {field: value}, source_text=reply['answer'])
    elif intake_reply_control(field, reply['answer']) == 'unknown':
        saved = remember_intake_status(manager, user_id, profile, [field], 'unknown')
    else:
        return []
    if saved:
        current, _ = resolve_profile(user_id, manager.get_profile(user_id, refresh=True), load_profile(user_id))
        save_profile(user_id, current)
    return [field] if saved else []
