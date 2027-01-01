"""Bounded turn receipts. Never fetch new evidence to describe a finished turn."""
from __future__ import annotations

import logging
import re
import time

log = logging.getLogger(__name__)


def valid_route(pending, user_id, conversation_id):
    if (not isinstance(pending, dict) or pending.get('user_id') != str(user_id)
            or pending.get('conversation_id') != str(conversation_id)):
        return False
    try:
        return 0 <= time.time() - float(pending['saved_at']) <= 1800
    except (TypeError, ValueError, KeyError):
        return False


def check_action(action, state, user_id, conversation_id):
    from agent.routing.task_context import task_message
    if not isinstance(action, dict):
        return
    kind = action.get('type')
    if kind in ('task_resume', 'task_dismiss'):
        domain = action.get('domain')
        if domain not in ('energy', 'travel') or not task_message(
                state, domain, '', user_id=user_id, conversation_id=conversation_id):
            return '这项任务已结束或不属于当前会话。请从当前会话选择待办任务。'
    if kind == 'energy_confirm' and (state.get('energy_plan_stage') != 'draft'
                                    or (action.get('plan_id') and action['plan_id'] != state.get('energy_plan_id'))
                                    or state.get('energy_intake') or state.get('active_domain') != 'energy'):
        return '当前没有可直接确认的节能草案。请先恢复节能任务并核对最新草案。'
    if kind == 'travel_route_confirm' and (state.get('active_domain') != 'travel'
            or not valid_route(state.get('travel_route_pending'), user_id, conversation_id)):
        return '这组路线已过期或不属于当前任务。请先恢复出行任务并核对路线。'


def record_recall(trace, memories):
    if trace is None or not memories:
        return
    summary = next((row for row in memories if isinstance(row, dict)
                    and row.get('type') == 'tier0_summary'), None)
    trace.add('memory', '已读取当前账号的相关记忆', {
        'recall_count': len(memories) - int(bool(summary)),
        'tier0_active': bool(summary),
        'tier0_version': (summary or {}).get('version', 0),
    })


def turn_receipt(trace, state, user_id, conversation_id):
    from agent.routing.task_stack import task_stack_projection
    stack = task_stack_projection(state, user_id=user_id, conversation_id=conversation_id)
    evidence = {'rag_hits': 0, 'graph_hits': 0, 'graph_backend': 'none', 'wiki_pages': 0}
    recall = {'tier0_active': False, 'tier0_version': 0, 'recalled_count': 0}
    for event in trace.to_dict():
        detail = event.get('detail')
        if event.get('status') != 'done' or not isinstance(detail, dict):
            continue
        def count(key):
            value = detail.get(key)
            return value if type(value) is int and value > 0 else 0
        kind = event.get('step')
        if kind == 'memory' and 'recall_count' in detail:
            recall.update(tier0_active=bool(detail.get('tier0_active')),
                          tier0_version=count('tier0_version'), recalled_count=count('recall_count'))
        elif kind == 'rag':
            evidence['rag_hits'] += count('hits')
        elif kind == 'graph' and count('hits'):
            evidence['graph_hits'] += count('hits')
            evidence['graph_backend'] = str(detail.get('backend') or 'v1_lexical')[:40]
        elif kind == 'profile' and 'wiki' in str(event.get('label')).lower():
            evidence['wiki_pages'] += count('pages')
    return {'task_stack': stack, 'memory_recall': recall, 'knowledge_telemetry': evidence}


def capture_saved_turn(user_id, conversation_id, message, response, turn_id, message_count):
    """Only after the archive commit and write permission check. No answer-time recall here."""
    try:
        from memory.consolidation import get_consolidator
        consolidator = get_consolidator()
        consolidator.update_conversation_activity(conversation_id)
        consolidator.set_message_count(conversation_id, count=message_count)
        consolidator.consolidate(user_id, conversation_id)
    except Exception as exc:
        log.warning('memory_consolidation_failed: %s', type(exc).__name__)
    from memory.codex_memory import get_codex_memory_service
    intent = getattr(response, 'intent', '')
    return get_codex_memory_service().capture_turn_memory(
        user_id=user_id, conversation_id=conversation_id, turn_id=turn_id,
        user_message=message, assistant_message=response.message or '',
        domain={'energy_planning': 'energy', 'travel_planning': 'travel'}.get(intent, 'general'),
        intent=str(intent), personalization=response.personalization_info or {}, allow_async_llm=True)


def policy_question(query):
    return bool(re.search('电价|电网|电力排放|峰谷|阶梯|补贴|国补|政策|因子|碳普惠|国标|能效标准|排放标准', query))


def ontology_evidence(query, profile, limit=5):
    """A source label or authority tier alone does not verify applicability or currency."""
    if not policy_question(query):
        return None
    try:
        from knowledge.enterprise_ontology import query_ontology_reasoning
        result = query_ontology_reasoning(
            query, region=str((profile.get('basic_info') or {}).get('region') or ''),
            stage=str((profile.get('eco_profile') or {}).get('behavior_stage') or ''), limit=limit)
        hits = []
        for path in (result.get('paths') or [])[:limit]:
            if not path.get('source_ref') or not path.get('summary'):
                continue
            title = ' → '.join(str(path[key]) for key in ('source_name', 'target_name') if path.get(key))
            hits.append({'title': title or '本体关系', 'content': path['summary'], 'summary': path['summary'],
                         'source_ref': path['source_ref'], 'source': path['source_ref'],
                         'authority_tier': path.get('authority_tier') or 'unknown',
                         'evidence_status': 'unverified', 'ontology_v2': True})
        if hits:
            return {'status': 'ok', 'backend': result.get('backend') or 'ontology_v2',
                    'ontology_v2': True, 'hits': hits, 'query': {'v2_paths': len(hits)}}
    except Exception as exc:
        log.debug('ontology_lookup_unavailable: %s', type(exc).__name__)
    return None


def trace_ontology(trace, result):
    trace.add('graph', '已查询政策本体', {
        'summary': '仅作为带来源的核对线索，尚未验证时效与适用范围。',
        'backend': result['backend'], 'hits': len(result['hits']),
        'evidence_status': 'unverified', 'answer_use': 'background_only'})

def has_second_request(message):
    return bool(re.search(r'顺便|另外|同时|然后|帮我(?:查|做|算|规划|安排)|请(?:查|做|算|规划|安排)|怎么走|如何|推荐|给我'
                          r'|[，。；,;\n]\s*(?:这次|这趟|本次|本趟|此次|今天|明天|临时|暂时)|[？?]', message))


def visible_history(user_id, history):
    """Apply withdrawal rules before summarization, including a resumed fragment."""
    if not history or not user_id:
        return history
    try:
        from memory.codex_memory import get_codex_memory_service
        return get_codex_memory_service().filter_history(user_id, history)
    except Exception as exc:
        log.warning('history_visibility_unavailable: %s', type(exc).__name__)
        return []


def remember_requested(user_id, conversation_id, fact, permitted):
    from memory.codex_memory import get_codex_memory_service, memory_owner
    if not memory_owner(user_id) or not permitted:
        return '当前没有长期记忆写入权限。这条信息仅保留在本次聊天中。'
    try:
        receipt = get_codex_memory_service().remember_explicit(
            user_id=user_id, fact=fact, source_ref=f'conversation:{conversation_id}:explicit')
        if receipt.get('saved'):
            return '已保存到长期记忆。你可以在“记忆”里查看、纠正或遗忘。'
    except Exception as exc:
        log.warning('explicit_memory_failed: %s', type(exc).__name__)
    return '这条信息未能保存到长期记忆。请稍后重试。'


def personal_history_only(query):
    """Keep recall of private facts out of public evidence lookups."""
    return bool(history_subject(query) and not policy_question(query)
                and not re.search('最新|实时|联网|搜索|上网|查一下|查一查|查询|另外|顺便|同时|推荐|规划|如何|怎么', query))


def history_subject(query):
    if not re.search('上次|之前|以前|上个月|半年前|上周|刚才|刚刚|前面|上轮|上一轮|还记得|说过|说的|提过', query):
        return ''
    if not re.search('我|咱们|我们', query) or not re.search('什么|多少|几|哪|吗|还记得|回顾|总结|[？?]', query):
        return ''
    return re.sub(r'上次|之前|以前|上个月|半年前|上周|刚才|刚刚|前面|上轮|上一轮|还记得|提过|说过|说的|是什么|是多少|多少|什么|几|我|你|吗|的|[？?，。 ]', '', query)[:80]
