"""Common domain phase boundaries; persistence remains with the owning turn."""
from dataclasses import dataclass
from typing import Any, Protocol

from agent.run_context import checkpoint_current_run, current_run, mark_waiting_for_user
from agent.trace import JobCancelled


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
    """One explicit domain revision at most, under the same owning RunContext."""
    stages = []

    def checkpoint():
        checkpoint_current_run(invocation.user_id, invocation.conversation_id)
        if invocation.cancel_event is not None and invocation.cancel_event.is_set():
            raise JobCancelled()

    def phase(name, *args):
        checkpoint()
        result = getattr(handler, name)(*args)
        checkpoint()
        stages.append(name)
        return result

    work = phase('prepare', invocation)
    work = phase('propose', work)
    work = phase('execute', work)
    validation = phase('validate', work)
    if not isinstance(validation, DomainValidation):
        raise TypeError('domain validation must use the shared contract')
    revision = {'status': 'not_requested'}
    policy = getattr(handler, 'revision_requested', None)
    if validation.status == 'partial' and policy is not None:
        checkpoint()
        requested = policy(work, validation)
        checkpoint()
        if type(requested) is not bool:
            raise TypeError('revision request must be boolean')
        if requested:
            revised = phase('revise', work, validation)
            if not isinstance(revised, DomainRevision):
                raise TypeError('domain revision must use the shared contract')
            work = revised.work
            revision = {'status': 'applied' if revised.applied else 'not_applied', 'passes': 1}
            if revised.applied:
                work = phase('execute', work)
                validation = phase('validate', work)
                if not isinstance(validation, DomainValidation):
                    raise TypeError('domain validation must use the shared contract')
    context = current_run()
    if validation.status == 'partial' and context is not None:
        context.completion_status = 'partial'
    result = phase('finalize', work, validation)
    result.personalization_info = {
        **(getattr(result, 'personalization_info', None) or {}),
        'domain_execution': {
            'schema_version': 1, 'domain': handler.domain, 'handler': handler.name,
            'phases': stages,
            'validation': {'status': validation.status, 'scope': validation.scope,
                           'problems': list(validation.problems)},
            'revision': revision,
        },
    }
    if validation.status == 'waiting_user':
        mark_waiting_for_user(invocation.user_id, invocation.conversation_id)
    return result
