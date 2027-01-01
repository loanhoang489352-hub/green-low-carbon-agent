"""Recover a failed read-only route in its owning active conversation only."""
import re

from agent.routing.demand import Demand
from agent.travel.request import parse_travel_request


def recovery_demand(state, text, *, user_id, conversation_id):
    task = (state.get('task_envelopes') or {}).get('travel') or {}
    from agent.routing.task_stack import top_resumable_domain
    if (top_resumable_domain(state) != 'travel' or task.get('status') not in ('active', 'paused')
            or task.get('user_id') != str(user_id)
            or task.get('conversation_id') != str(conversation_id)):
        return None
    retry = state.get('travel_retry') or {}
    if (retry.get('task_id') != task.get('task_id')
            or retry.get('task_version') != task.get('version')
            or retry.get('user_id') != str(user_id)
            or retry.get('conversation_id') != str(conversation_id)):
        return None
    request = str(retry.get('message') or '')
    parsed = parse_travel_request(request)
    if parsed.kind != 'route' or parsed.origin_kind != 'place' or not parsed.destination:
        return None
    text = str(text or '').strip()
    awaiting = retry.pop('awaiting_confirmation', False)
    if re.fullmatch(r'稍后(?:重试|查询)(?:路线|路线查询)?[。！!\s]*', text):
        return Demand(domain='travel', act='clarify', intent='unknown', relation='continue',
                      message=text, evidence=text[:300], rule='owned_route_retry_deferred',
                      question=f'已保留本次路线：{parsed.origin} → {parsed.destination}。准备好时回复“重试路线查询”，我再查询。')
    retry_now = re.fullmatch(r'(?:请|帮我)?(?:现在|再|重新)?(?:重试|查询|查一下|查一次|重查|重新查询)(?:一下|一次)?(?:刚才的|这条|路线|路线查询|出行路线|刚才的路线)?[。！!\s]*', text)
    confirm = task.get('status') == 'active' and awaiting and re.fullmatch(r'(?:是|是的|好的|好|可以|确认|重试吧)[。！!\s]*', text)
    if retry_now or confirm:
        return Demand(domain='travel', act='plan', intent='travel_planning',
                      relation='resume', message=request, evidence=text[:300], rule='owned_route_retry')
    if re.fullmatch(r'(?:当前|现在)?(?:存在)?(?:上下文(?:丢失|有问题)|你忘了(?:起终点|刚才的路线)?)[。！!\s]*', text):
        retry['awaiting_confirmation'] = True
        return Demand(domain='travel', act='clarify', intent='unknown', relation='continue',
                      message=text, evidence=text[:300], rule='owned_route_recovery_prompt',
                      question=f'这条路线仍保留在本次对话中：{parsed.origin} → {parsed.destination}。上次查询未成功。是否重试这条路线？可回复“是”或“取消”。')
    return None


def remember_route_failure(state, message, output, *, user_id, conversation_id):
    """Keep the executed request, never GPS or a successful route payload."""
    state.pop('travel_retry', None)
    task = (state.get('task_envelopes') or {}).get('travel') or {}
    request = parse_travel_request(message)
    if (not isinstance(output, dict) or 'routes' not in output or output.get('routes')
            or request.kind != 'route' or request.origin_kind != 'place' or not request.destination
            or task.get('status') != 'active' or not task.get('task_id')):
        return
    state['travel_retry'] = {'task_id': task['task_id'], 'user_id': str(user_id),
                            'task_version': task.get('version'),
                            'conversation_id': str(conversation_id), 'message': message,
                            'awaiting_confirmation': False}
