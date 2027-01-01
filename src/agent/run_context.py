"""One execution identity and cooperative budget across domain call boundaries.

This is request-local state, not a durable run store or a database transaction.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import wraps
from inspect import signature
from threading import Event
from uuid import uuid4
from asyncio import CancelledError

from agent.tool_runtime import RunBudget
from agent.trace import JobCancelled


class RunScopeError(ValueError):
    """A nested operation attempted to change the current execution owner."""


@dataclass
class RunContext:
    user_id: str
    conversation_id: str | None = None
    cancel_event: object = field(default_factory=Event)
    budget: RunBudget = field(default_factory=RunBudget)
    run_id: str = field(default_factory=lambda: uuid4().hex)
    status: str = field(default="created", init=False)
    journal: object = field(default=None, init=False, repr=False)
    runtime: object = field(default=None, init=False, repr=False)
    journal_incomplete: bool = field(default=False, init=False)
    completion_status: str = field(default="done", init=False)
    command_completion: dict | None = field(default=None, init=False, repr=False)

    def __post_init__(self):
        self.user_id = str(self.user_id)
        if self.conversation_id is not None:
            self.conversation_id = str(self.conversation_id)
        if self.budget.cancel_event is not None and self.budget.cancel_event is not self.cancel_event:
            raise RunScopeError("run cancellation source must be consistent")
        self.budget.cancel_event = self.cancel_event

    def assert_owner(self, user_id, conversation_id=None):
        if str(user_id) != self.user_id:
            raise RunScopeError("operation belongs to another execution owner")
        if (conversation_id is not None and self.conversation_id is not None
                and str(conversation_id) != self.conversation_id):
            raise RunScopeError("operation belongs to another execution conversation")

    def bind_conversation(self, user_id, conversation_id):
        self.assert_owner(user_id, conversation_id)
        self.conversation_id = str(conversation_id)

    def checkpoint(self):
        self.budget.check_time()
        if self.status not in ('created', 'running'):
            raise RunScopeError("execution is no longer running")
        if self.journal_incomplete:
            from agent.run_journal import RunJournalUnavailable
            raise RunJournalUnavailable()
        if self.journal is not None:
            try:
                self.journal.check_cancellation(self.run_id, self.user_id, self.conversation_id)
            except JobCancelled:
                self.budget.mark_cancelled()
                signal = getattr(self.cancel_event, 'set', None)
                if callable(signal): signal()
                raise

    def record_step(self, entry):
        if self.journal is not None:
            try:
                self.journal.step(self.run_id, self.user_id, self.conversation_id, entry)
            except Exception:
                self.journal_incomplete = True

    def finish_journal(self, error_code=None):
        if self.journal is not None:
            completion = {}
            if self.status in ('done', 'partial', 'waiting_user'):
                completion['before_commit'] = self.budget.check_time
                from agent.commands import current_command_completion
                command = current_command_completion(self)
                if command is not None:
                    completion['command'] = command
            self.journal.finish(self.run_id, self.user_id, self.conversation_id,
                                status=self.status, budget=self.budget.summary(), error_code=error_code, **completion)

    def summary(self):
        return {"run_id": self.run_id, "status": self.status, "budget": self.budget.summary(),
                "instrumentation": "integrated_domain_admissions_not_all_provider_requests",
                "persistence": ("journal_unavailable" if self.journal_incomplete else
                                "sqlite_journal" if self.journal is not None else "request_local")}


_current_run = ContextVar("green_agent_run", default=None)


def current_run():
    return _current_run.get()


@contextmanager
def activate_run(context):
    existing = current_run()
    if existing is not None:
        if existing is not context:
            raise RunScopeError("nested execution must reuse the current run")
        context.checkpoint()
        yield context
        return
    if context.status != "created":
        raise RunScopeError("completed execution cannot be reactivated")
    token = _current_run.set(context)
    context.status = "running"
    try:
        context.checkpoint()
        yield context
        context.checkpoint()
        context.status = context.completion_status
        context.finish_journal()
    except (JobCancelled, CancelledError):
        context.budget.mark_cancelled()
        signal = getattr(context.cancel_event, 'set', None)
        if callable(signal):
            signal()
        context.status = "cancelled"
        try:
            context.finish_journal("CANCELLED")
        except Exception:
            context.journal_incomplete = True
        raise
    except BaseException as error:
        from agent.routing.state_version import StateConflict
        context.status = "conflicted" if isinstance(error, StateConflict) else "failed"
        try:
            context.finish_journal(getattr(error, "code", "ERROR"))
        except Exception:
            context.journal_incomplete = True
        raise
    finally:
        try:
            close_reader = getattr(context.journal, 'close_reader', None)
            if close_reader:
                close_reader()
        finally:
            _current_run.reset(token)


def checkpoint_current_run(user_id=None, conversation_id=None):
    context = current_run()
    if context is not None:
        if user_id is not None:
            context.assert_owner(user_id, conversation_id)
        context.checkpoint()


def bind_run_conversation(user_id, conversation_id):
    context = current_run()
    if context is not None:
        context.bind_conversation(user_id, conversation_id)


def mark_waiting_for_user(user_id, conversation_id):
    """Mark an explicit input request; the outer reply commit governs sealing."""
    context = current_run()
    if context is None:
        return False
    context.assert_owner(user_id, conversation_id)
    context.checkpoint()
    if context.completion_status == 'done':
        context.completion_status = 'waiting_user'
    return context.completion_status == 'waiting_user'


def bind_run_journal(state_store, trace=None):
    context = current_run()
    if context is None or context.journal is not None:
        return
    from agent.run_journal import RunJournal
    journal = RunJournal(state_store)
    journal.start(context.run_id, context.user_id, context.conversation_id)
    context.journal = journal
    journal.bind_reader()
    from agent.commands import bind_current_command
    bind_current_command(context)
    if trace is not None:
        for entry in trace.steps:
            context.record_step(entry)
    context.checkpoint()


def record_current_step(entry):
    context = current_run()
    if context is not None:
        context.record_step(entry)


def admit_model():
    context = current_run()
    if context is not None:
        context.checkpoint()
        context.budget.before_model()


def admit_tool():
    context = current_run()
    if context is not None:
        context.checkpoint()
        context.budget.before_tool()


def _incomplete_itinerary(result, info, context):
    journey = (getattr(result, 'tool_result', None) or {}).get('itinerary') or {}
    if (journey.get('coverage') or {}).get('partial') is not True:
        return False
    # Public coverage is intentionally incomplete while the user is picking
    # stops. The persisted, explicit waiting signal is separate from that fact.
    execution = info.get('domain_execution') or {}
    validation = execution.get('validation') or {}
    runtime = info.get('runtime') or {}
    required = 'confirm_stop' if journey.get('choice_stage') == 'stop' else 'choose_hotel'
    if (context.completion_status != 'waiting_user' or execution.get('domain') != 'travel'
            or execution.get('stop_reason') != 'ask_user' or validation.get('status') != 'waiting_user'
            or runtime.get('decision') != 'ask_user' or runtime.get('next_input') != required):
        return True
    from agent.travel.itinerary_plan_check import expected_choice_wait
    return not expected_choice_wait(journey, validation.get('problems'))


def scoped_agent_run(function):
    parameters = signature(function)

    @wraps(function)
    def wrapped(*args, **kwargs):
        bound = parameters.bind(*args, **kwargs)
        user_id = bound.arguments["user_id"]
        conversation_id = None if bound.arguments.get("start_new") else bound.arguments.get("conversation_id")
        existing = current_run()
        if existing is not None:
            existing.assert_owner(user_id, conversation_id)
            existing.checkpoint()
            return function(*args, **kwargs)
        cancellation = bound.arguments.get("cancel_event")
        context = RunContext(user_id, conversation_id,
                             cancel_event=cancellation if cancellation is not None else Event())
        with activate_run(context):
            result = function(*args, **kwargs)
            info = getattr(result, "personalization_info", None) or {}
            if (info.get("conversation_commit", {}).get("saved") is False
                    or (context.completion_status == "waiting_user"
                        and info.get("conversation_commit", {}).get("saved") is not True)
                    or info.get("profile_commit", {}).get("status") == "failed"
                    or info.get("plan_commit", {}).get("status") == "failed"
                    or info.get("model", {}).get("success") is False
                    or _incomplete_itinerary(result, info, context)):
                context.completion_status = "partial"
            from agent.commands import stage_current_command_result
            stage_current_command_result(bound.arguments.get('self'), result, context)
        if hasattr(result, "personalization_info"):
            result.personalization_info = {**(result.personalization_info or {}), "run": context.summary()}
        return result

    return wrapped
