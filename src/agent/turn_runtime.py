"""Request-scoped ReAct scheduler. Policies yield bound, trusted capabilities.

Only the model.tool adapter receives model-supplied calls. It retains the
registry's JSON schema, permission checks and provider admission. No user or
model string is evaluated as a Python attribute, function or continuation.
"""
from contextvars import ContextVar
from dataclasses import dataclass
from functools import wraps
from typing import Callable

from agent.run_context import current_run, checkpoint_current_run, mark_waiting_for_user

_active = ContextVar('active_policy', default=None)

LABELS = {
    'memory.history':'读取会话', 'memory.recent':'回退到近期记忆', 'memory.recall':'召回相关记忆', 'profile.read':'读取画像',
    'wiki.read':'检索个人 Wiki', 'graph.read':'检索知识图谱', 'knowledge.search':'检索文档',
    'knowledge.refine':'针对证据缺口补查文档',
    'intent.resolve':'识别本轮目标', 'report.restore':'检查历史报告请求',
    'route.restore':'检查已有路线请求', 'travel.form':'检查出行条件',
    'travel.confirm':'核对并确认所选路线', 'travel.plan':'规划出行', 'energy.form':'收集节能条件', 'energy.plan':'规划家庭节能',
    'advice.plan':'选择建议工具', 'model.tool':'执行获准工具', 'answer.compose':'组织回答',
    'answer.cached':'复用已核验上下文的回答', 'command.run':'处理快捷指令',
    'action.suggest':'选择日常行动', 'location.read':'查询位置', 'graph.answer':'执行图工作流',
    'domain.prepare':'理解任务与可用条件', 'domain.propose':'提出候选行动',
    'domain.repair_candidate':'恢复明确指定的候选', 'domain.execute':'执行领域工具',
    'domain.validate':'核验工具观测', 'domain.revise':'修订候选',
    'domain.finalize':'整理交付结果', 'loop.decide':'判断信息缺口并选择取证行动',
    'loop.replan':'模型依据新观测重新选择行动', 'travel.return':'核验跨城返程',
    'compare.replan':'根据候选差异重新决定比较目标',
    'loop.review':'核对证据覆盖并调整行动',
    'travel.compare':'比较已核验的交通组合', 'energy.review':'校验家庭节能行动优先级',
    'compare.carbon':'比较分段碳排', 'compare.duration':'比较乘行时间',
    'compare.changes':'比较换乘次数', 'compare.fare':'比较跨城票价',
    'compare.walk':'比较步行距离', 'compare.alternative':'查找不同走法',
    'travel.arrival':'核验跨城到达', 'travel.transfer':'查询住宿接驳',
    'travel.evidence':'派发只读取证', 'travel.map':'核验地图地点与路段',
    'report.check':'检查报告交付条件',
}


@dataclass(frozen=True)
class Action:
    name: str
    run: Callable
    # Only expose constants from the registry. Argument values live in the
    # adapter closure and never enter metadata, logs or durable checkpoints.


class PolicyViolation(RuntimeError):
    pass


class TurnRuntime:
    def __init__(self, trace=None):
        self.trace = trace
        self.events = []
        self.stack = []
        self.domain = 'general'
        self.next_input = None
        self.closed = False
        # Optional central loop; it observes every action and evaluates at the end.
        self.loop = None

    def plan(self, domain, steps):
        self.domain = domain if domain in ('travel','energy','general') else 'general'
        if self.trace is not None:
            self.trace.add('react', '本轮计划', {
                'summary': ' → '.join(LABELS[s] for s in steps),
                'public_args': {'domain': self.domain, 'plan': list(steps)}})

    def plan_for(self, demand, state):
        if demand.act in ('cancel','clarify','greet'):
            self.domain = demand.domain
            return
        if demand.domain == 'travel':
            if demand.rule in ('travel_route_confirm_action', 'natural_route_confirm'):
                steps = ['travel.confirm']
            elif demand.rule in ('itinerary_candidate_choice', 'itinerary_hotel_choice'):
                steps = ['travel.plan','domain.validate','report.check']
            else:
                steps = ['travel.form','travel.plan','domain.validate','report.check']
        elif demand.domain == 'energy':
            steps = ['energy.form'] if state.get('energy_intake') else ['energy.plan','domain.validate']
        elif demand.daily_action:
            steps = ['action.suggest']
        elif demand.act == 'advise':
            steps = ['advice.plan']
        else:
            steps = ['knowledge.search','answer.compose']
        self.plan(demand.domain, steps)

    def invoke(self, action):
        if type(action) is not Action or action.name not in LABELS or not callable(action.run):
            raise PolicyViolation('unregistered action')
        if self.closed or len(self.events) >= 64 or len(self.stack) >= 8:
            raise PolicyViolation('turn limit reached')
        if self.next_input and action.name not in ('domain.finalize','report.check'):
            raise PolicyViolation('input required before further actions')
        if action.name.startswith('compare.') and (
                not self.stack or self.events[self.stack[-1]-1]['action'] != 'travel.compare'):
            raise PolicyViolation('comparison outside validated alternatives')
        if action.name in ('travel.map','travel.transfer','travel.arrival','travel.return','travel.compare','travel.evidence'):
            if not any(self.events[i-1]['action'] in ('domain.execute','domain.finalize') for i in self.stack):
                raise PolicyViolation('domain tool outside execution')
        checkpoint_current_run()
        node = {'seq':len(self.events)+1, 'action':action.name,
                'parent': self.stack[-1] if self.stack else None, 'outcome':'running'}
        self.events.append(node)
        self.stack.append(node['seq'])
        try:
            value = action.run()
            checkpoint_current_run()
            node['outcome'] = 'ok'
            if action.name == 'domain.validate':
                node['outcome'] = value.status
            elif action.name == 'model.tool':
                node['outcome'] = 'ok' if value.get('success') else 'failed'
            elif action.name.startswith('compare.'):
                node['outcome'] = 'candidate' if value else 'insufficient'
            elif action.name == 'energy.review':
                node['outcome'] = 'applied' if value else 'kept'
            elif action.name == 'report.check':
                node['outcome'] = 'allowed' if value else 'blocked'
            elif action.name == 'travel.form':
                node['outcome'] = 'waiting_user' if value is not None else 'ready'
            elif action.name in ('report.restore','route.restore') and value is None:
                node['outcome'] = 'not_requested'
            elif action.name in ('knowledge.search','knowledge.refine','memory.recall','travel.compare') and isinstance(value,list):
                node['count'] = len(value)
            return value
        except BaseException:
            node['outcome'] = 'failed'
            raise
        finally:
            if self.loop is not None:
                self.loop.record(action.name, node['outcome'])
            self.stack.pop()

    def drive(self, policy):
        # Send only the last observation to the owning suspended policy.
        # Failed tools may have explicit fallback handlers; admission errors
        # must never get converted into empty evidence by those handlers.
        from agent.provider_runtime import RUN_STOP_ERRORS
        from agent.trace import JobCancelled
        token = _active.set(self)
        try:
            action = next(policy)
            while True:
                try:
                    value = self.invoke(action)
                except (PolicyViolation, JobCancelled, *RUN_STOP_ERRORS):
                    raise
                except Exception as error:
                    action = policy.throw(error)
                else:
                    action = policy.send(value)
        except StopIteration as stop:
            return stop.value
        finally:
            try:
                policy.close()
            finally:
                _active.reset(token)

    def wait(self, field):
        self.next_input = field if field in {
            'days','origin','trip_date','lodging','trip_style','confirm_stop','verify_stop','supply_stop_name',
            'choose_hotel','clarify_lodging','supply_stops','energy','clarify'} else 'clarify'
        context = current_run()
        if context is not None:
            mark_waiting_for_user(context.user_id, context.conversation_id)

    def finish(self, response):
        info = getattr(response, 'personalization_info', None) or {}
        queue = info.get('travel_intake_queue') or []
        context = current_run()
        if queue:
            self.wait(queue[0])
        elif info.get('energy_intake_active') or info.get('should_intake') and info.get('intake_queue'):
            self.wait('energy')
        elif not self.next_input and context and context.completion_status == 'waiting_user':
            self.wait('clarify')
        decision = (info.get('domain_execution') or {}).get('stop_reason') or 'deliver'
        if self.next_input:
            decision = 'ask_user'
        elif (info.get('model') or {}).get('success') is False:
            decision = 'failed'
        self.closed = True
        if self.loop is not None:
            self.loop.evaluate(decision, response)
        report = {'version':1, 'domain': self.domain, 'steps': [dict(n) for n in self.events],
                  'decision':decision, 'next_input': self.next_input}
        if self.loop is not None:
            report['loop'] = self.loop.report()
        if self.trace is not None:
            self.trace.add('react', '本轮行动记录', {
                'summary': ('已暂停，收到补充后从当前任务继续。' if self.next_input else
                            '已结束本轮调度，详见各步骤的执行结果。'),
                'public_args': {'outcome':decision, 'next_input':self.next_input,
                                'actions':[f"{n['seq']}. {LABELS[n['action']]} · {n['outcome']}" for n in self.events]}},
                status='waiting_user' if self.next_input else 'error' if decision=='failed' else 'done')
        return report


def runtime(trace=None):
    owner = current_run()
    if owner is None:
        return _active.get() or TurnRuntime(trace)
    if owner.runtime is None:
        owner.runtime = TurnRuntime(trace)
    return owner.runtime


def drive(function):
    @wraps(function)
    def dispatch(*args, **kwargs):
        return runtime(kwargs.get('trace')).drive(function(*args, **kwargs))
    return dispatch


def call(name, function, *args, **kwargs):
    return Action(name, lambda: function(*args, **kwargs))


def invoke(name, function, *args, **kwargs):
    return runtime().invoke(call(name, function, *args, **kwargs))


def domain_tool(name, function, *args, **kwargs):
    """Standalone adapter tests have no policy. Live turns must pass admission."""
    if current_run() is None and _active.get() is None:
        return function(*args, **kwargs)
    return invoke(name, function, *args, **kwargs)


def report_ready(response):
    """Only the server's validated, confirmed itinerary may offer final HTML."""
    from agent.travel.selection import first_pending_stop
    execution = (response.personalization_info or {}).get('domain_execution') or {}
    validation = execution.get('validation') or {}
    journey = response.tool_result.get('itinerary') or {}
    coverage = journey.get('coverage') or {}
    return bool(
        execution.get('stop_reason') == 'deliver'
        and validation.get('status') == 'complete' and not validation.get('problems')
        and not journey.get('choice_stage') and not journey.get('missing_fields')
        and journey.get('days') and coverage.get('partial') is False
        and coverage.get('places_verified', 0) > 0
        and not first_pending_stop(journey)
        and (not journey.get('hotel_choice_required') or (journey.get('selected_hotel') or {}).get('id'))
    )
