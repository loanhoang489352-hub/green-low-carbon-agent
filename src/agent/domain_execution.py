"""Common domain phase boundaries; persistence remains with the owning turn."""
from dataclasses import dataclass
from typing import Any, Protocol

from agent.run_context import checkpoint_current_run, current_run, mark_waiting_for_user
from agent.trace import JobCancelled
from agent.turn_runtime import call, runtime


@dataclass(frozen=True)
class DomainInvocation:
    user_id: str
    conversation_id: str
    message: str
    trace: Any = None
    cancel_event: Any = None
    wiki_context: Any = None


@dataclass(frozen=True)
class DomainValidation:
    status: str
    scope: str
    problems: tuple[str, ...] = ()

    def __post_init__(self):
        if self.status not in ('complete', 'partial', 'waiting_user'):
            raise ValueError('invalid domain validation status')


@dataclass(frozen=True)
class DomainRevision:
    work: Any
    applied: bool

    def __post_init__(self):
        if type(self.applied) is not bool:
            raise TypeError('revision applied must be boolean')


class DomainHandler(Protocol):
    domain: str
    name: str

    def prepare(self, invocation: DomainInvocation) -> Any: ...
    def propose(self, work: Any) -> Any: ...
    def execute(self, work: Any) -> Any: ...
    def validate(self, work: Any) -> DomainValidation: ...
    def revise(self, work: Any, validation: DomainValidation) -> DomainRevision: ...
    def finalize(self, work: Any, validation: DomainValidation) -> Any: ...


def run_domain(handler: DomainHandler, invocation: DomainInvocation):
    scheduler = runtime(invocation.trace)
    return scheduler.drive(_policy(handler, invocation, scheduler))


def _policy(handler, invocation, scheduler):
    """Plan the next capability from the previous observation and handler policy."""
    stages = []

    def checkpoint():
        checkpoint_current_run(invocation.user_id, invocation.conversation_id)
        if invocation.cancel_event is not None and invocation.cancel_event.is_set():
            raise JobCancelled()

    def phase(name, *args):
        checkpoint()
        labels = {'repair_candidate': '从本次明确要求恢复候选', 'prepare': '理解任务与可用条件', 'propose': '提出候选行动',
                  'execute': '执行工具并取得观测', 'validate': '核验观测与任务目标',
                  'revise': '根据核验结果修订方案', 'finalize': '整理可交付结果'}
        trace_index = (invocation.trace.start('react', labels[name], {
            'summary': '领域执行循环的真实阶段；不展示模型内部推理。',
            'public_args': {'domain': handler.domain, 'phase': name}})
            if invocation.trace is not None else None)
        try:
            result = getattr(handler, name)(*args)
            checkpoint()
            if name == 'validate' and not isinstance(result, DomainValidation):
                raise TypeError('domain validation must use the shared contract')
            if name in ('revise', 'repair_candidate') and not isinstance(result, DomainRevision):
                raise TypeError('domain revision must use the shared contract')
        except BaseException:
            if trace_index is not None:
                invocation.trace.finish(trace_index, {'summary': '此阶段未完成，已停止或回退。'}, status='error')
            raise
        if trace_index is not None:
            detail = {'summary': '已完成此阶段。', 'public_args': {'domain': handler.domain, 'phase': name}}
            if name == 'validate' and isinstance(result, DomainValidation):
                detail.update(summary='证据核验：' + result.status, validation_status=result.status,
                              problems=list(result.problems))
            status = 'done'
            if isinstance(result, DomainValidation):
                status = 'done' if result.status == 'complete' else result.status
                detail['public_args']['problems'] = list(result.problems)
            if isinstance(result, DomainRevision):
                detail.update(applied=result.applied, summary='修订已应用，将重新核验。' if result.applied else '没有可安全应用的修订。')
                status = 'done' if result.applied else 'skipped'
            invocation.trace.finish(trace_index, detail, status=status)
        stages.append(name)
        return result

    def action(name, *args):
        return call('domain.' + name, phase, name, *args)

    work = yield action('prepare', invocation)
    work = yield action('propose', work)
    history = []
    # Local recovery can only use this turn's data, before acquiring evidence.
    needs_repair = getattr(handler, 'needs_candidate_repair', None)
    if needs_repair and needs_repair(work):
        repair = yield action('repair_candidate', work)
        if repair.applied:
            work = repair.work

    revision = {'status': 'not_requested'}
    policy = getattr(handler, 'revision_requested', None)
    seen = set()
    for attempt in range(1, 4):
        work = yield action('execute', work)
        validation = yield action('validate', work)
        observation = {'attempt': attempt, 'status': validation.status,
                       'scope': validation.scope, 'problems': list(validation.problems)}
        history.append(observation)
        if validation.status != 'partial':
            decision = 'ask_user' if validation.status == 'waiting_user' else 'deliver'
            break
        fingerprint = (validation.scope, tuple(sorted(validation.problems)))
        if attempt == 3 or fingerprint in seen:
            decision = 'revision_limit'
            break
        checkpoint()
        seen.add(fingerprint)
        context = current_run()
        if context is not None and (context.budget.remaining_seconds < 1 or
                                    context.budget.tool_calls >= context.budget.max_tool_calls):
            decision = 'partial_evidence'
            break
        requested = policy(work, validation) if policy is not None else False
        checkpoint()
        if type(requested) is not bool:
            raise TypeError('revision request must be boolean')
        if not requested:
            decision = 'partial_evidence'
            break
        revised = yield action('revise', work, validation)
        revision = {'status': 'applied' if revised.applied else 'not_applied', 'passes': attempt}
        if not revised.applied:
            decision = 'no_safe_revision'
            break
        observation['decision'] = 'revise'
        work = revised.work
    context = current_run()
    result = yield action('finalize', work, validation)
    requirement = getattr(handler, 'next_requirement', lambda _: None)(work)
    if requirement:
        observation['next'] = requirement
        decision = 'ask_user'
    if decision == 'ask_user':
        scheduler.wait((requirement or {}).get('action', 'clarify'))
        if getattr(result, '_public_plan_final', False):
            result._public_plan_final = False
    elif validation.status == 'partial' and context is not None:
        context.completion_status = 'partial'
    observation['decision'] = decision
    if invocation.trace is not None:
        invocation.trace.add('react', '决定本轮如何交付', {
            'summary': {'deliver': '当前核验范围内证据齐备。',
                        'ask_user': {'confirm_stop': '等待确认当前站点，再安排后续地点和住宿。',
                             'verify_stop': '已保留指定地点，等待补充地址或重新核验。',
                             'supply_stop_name': '等待补充当前站点的名称。',
                                     'supply_stops': '等待补充每日地点。',
                                     'choose_hotel': '景点已确认，等待选择住宿。',
                                     'clarify_lodging': '未取得住宿候选，请补充住宿安排。'}.get(
                                         (requirement or {}).get('action'), '等待补齐必要条件后继续。'),
                        'revision_limit': '复核后仍有缺口，保留已核验部分。',
                        'partial_evidence': '证据不完整，标明缺口后交付。',
                        'no_safe_revision': '无法安全修订，保留原有证据。'}[decision],
            'public_args': {'domain': handler.domain, 'attempts': len(history),
                            'decision': decision, 'next': requirement, 'problems': list(validation.problems)}})
    result.personalization_info = {
        **(getattr(result, 'personalization_info', None) or {}),
        'domain_execution': {
            'schema_version': 1, 'domain': handler.domain, 'handler': handler.name,
            'phases': stages, 'observations': history, 'stop_reason': decision,
            'validation': {'status': validation.status, 'scope': validation.scope,
                           'problems': list(validation.problems)},
            'revision': revision,
        },
    }
    return result
