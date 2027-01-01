"""Deciders choose which evidence actions a turn needs; the harness admits them."""
import json

from agent.loop.actions import ACTION_BY_MODEL_NAME, openai_tools
from agent.loop.harness import Decision, Harness, LoopRejected

SYSTEM_PROMPT = (
    '你是绿色低碳智能体的执行调度器。本轮已经识别出用户目标，你的唯一任务是判断还需要哪些只读取证行动。'
    '已先做必要检索。根据检索状态和本轮问题选零到两个不同的工具，按信息缺口排序。'
    '若第一个能独立回答缺口，备用工具设after_empty为true。两个独立子问题请分别取证。'
    '通用概念无需查用户资料。缺少本轮关键词的资料时，优先用原文短语补查。'
    '不要输出方案，不要向用户提问，不要重复选择同一个函数。'
)


class RuleDecider:
    """Deterministic evidence plan, item for item equal to the pre-loop pipeline."""

    @staticmethod
    def plan(message, *, domain, skip_rag=False, rag_ready=False, wiki_allowed=True):
        import os as _os
        import re as _re
        query = str(message)[:2000]
        if domain == 'travel':
            return [Decision('wiki.read', {'query': query})] if wiki_allowed else []
        if domain != 'general':
            return []
        # Wave 8 D5-A: Pure appliance/how-to factual FAQ with zero personal pronouns prunes wiki & memory
        _prune_on = _os.getenv('GREEN_AGENT_QA_PRUNE_PERSONAL', '1').strip().lower() not in ('0', 'false', 'off')
        _is_pure_faq = bool(
            _prune_on
            and not skip_rag
            and _re.search(r'几度|多少度|最省电|省电吗|费电吗|怎么调|怎么设|开几度|设几度', query)
            and not _re.search(r'我|我家|家里|本人|我的|上次|刚才|记住|偏好|喜欢', query)
        )
        plan = []
        if not skip_rag:
            if wiki_allowed and not _is_pure_faq:
                plan.append(Decision('wiki.read', {'query': query}))
            if rag_ready:
                plan.append(Decision('knowledge.search', {'query': query, 'top_k': 5}))
            plan.append(Decision('graph.read', {'query': query}))
        if not _is_pure_faq:
            plan.append(Decision('memory.recall', {'query': query, 'limit': 5}))
        return plan


class ModelDecider:
    """Lets the model pick which of the optional evidence actions to keep.

    Returns the admitted decisions when the model decided, or None when it
    could not decide (transport, provider error, exhausted budget). A None
    result means "use the rule plan". Requests that fail validation are dropped
    and never executed.
    """

    def __init__(self, client_factory, *, harness=None, timeout=8.0,
                 min_remaining_seconds=20.0, model_reserve=2):
        self.client_factory = client_factory
        self.harness = harness or Harness()
        self.timeout = float(timeout)
        self.min_remaining_seconds = float(min_remaining_seconds)
        self.model_reserve = int(model_reserve)

    def replan_comparison(self, options, observation):
        """Only choose an already available comparison. No text can become a route."""
        from agent.provider_runtime import RUN_STOP_ERRORS
        from agent.run_context import current_run
        from agent.model_admission import reserve_model_call
        from observability.trace import new_trace_id
        owner = current_run()
        if (not owner or owner.budget.remaining_seconds < self.min_remaining_seconds
                or owner.budget.model_calls + self.model_reserve > owner.budget.max_model_calls
                or len(set(options)) < 2 or set(options) - {'fare','walk','alternative'}):
            return None
        try:
            with reserve_model_call():
                reply = self.client_factory().chat([
                    {'role':'system','content':'实际比较后只剩一组走法。按已观察的候选差异和原偏好重新选一个目标。'
                     'fare 为跨城低票价，walk 为少步行，alternative 为替换一段。仅输出允许列表中的一个英文词。'},
                    {'role':'user','content':json.dumps(dict(allowed=options, **observation),ensure_ascii=False)}
                ], timeout=min(self.timeout,5), max_retries=0, temperature=0, max_tokens=24, trace_id=new_trace_id())
        except RUN_STOP_ERRORS:
            raise
        except Exception:
            return None
        choice = str(getattr(reply,'content','')).strip()
        return choice if not getattr(reply,'error',None) and choice in options else None

    def propose(self, message, *, optional, taken=(), required=(), observation=None, phase='initial'):
        self.proposal_status = 'unavailable'
        optional = [name for name in optional if name]
        if not optional:
            return []
        from agent.run_context import admit_model, current_run
        budget = current_run().budget if current_run() is not None else None
        if budget is not None and (budget.remaining_seconds < self.min_remaining_seconds
                                   or budget.model_calls + self.model_reserve > budget.max_model_calls):
            return None
        from agent.provider_runtime import RUN_STOP_ERRORS
        from agent.trace import JobCancelled
        from observability.trace import new_trace_id
        prompt = SYSTEM_PROMPT
        if phase == 'replan':
            prompt = ('已完成第一项补查。根据新的实际观测重新决定下一步。只允许一个工具，'
                      'query 仅用提供的一个主题原词。若资料充分或继续查无益，仅输出 STOP。'
                      '图谱候选只引导回查，不作已验证事实。')
        elif phase == 'multi':
            prompt += '多主题任务先选择一项最有用的工具，取得观测后再决定下一项。'
        messages = [
            {'role': 'system', 'content': prompt + ('\n检索统计 ' + json.dumps(
                observation, ensure_ascii=False, separators=(',', ':')) if observation else '')},
            {'role': 'user', 'content': ('可用主题 ' if phase == 'replan' else '用户本轮原话：') + str(message)[:500]},
        ]
        try:
            admit_model()
            response = self.client_factory().chat(
                messages, tools=openai_tools(optional), tool_choice='auto',
                trace_id=new_trace_id(), timeout=self.timeout, max_retries=0,
                max_tokens={'multi':144, 'replan':112}.get(phase, 256), temperature=0)
        except (JobCancelled, *RUN_STOP_ERRORS):
            raise
        except Exception:
            return None
        if getattr(response, 'error', None):
            return None
        decisions = []
        calls = getattr(response, 'tool_calls', None) or []
        if not isinstance(calls, (tuple, list)):
            return None
        if phase == 'replan' and (len(calls) > 1 or not calls and
                str(getattr(response, 'content', '')).strip() != 'STOP'):
            return None
        for index, call in enumerate(calls[:8]):
            if not isinstance(call, dict):
                continue
            if not isinstance(call.get('name'), str):
                continue
            name = ACTION_BY_MODEL_NAME.get(call['name'])
            if name is None or name not in optional:
                continue
            raw = call.get('arguments')
            try:
                arguments = json.loads(raw) if isinstance(raw, str) else raw
            except (TypeError, ValueError, RecursionError):
                continue
            if not isinstance(arguments, dict):
                continue
            arguments = arguments.copy()
            condition = arguments.pop('after_empty', False)
            # Only the second proposed call can depend on the first. Filtering
            # malformed or forbidden calls must never silently rewire a branch.
            if condition and (index != 1 or len(decisions) != 1):
                continue
            try:
                decisions.append(self.harness.admit(
                    Decision(name, arguments, 'model', after_empty=condition),
                    list(taken) + decisions, required=required))
            except LoopRejected:
                continue
        self.proposal_status = 'accepted' if len(decisions) == len(calls) else 'filtered'
        return decisions
