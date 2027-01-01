"""Request-local HTTP boundaries without URLs, payloads or provider configuration."""
from contextlib import contextmanager
from asyncio import CancelledError
from functools import wraps
import math
import time

from agent.run_context import checkpoint_current_run, current_run, RunScopeError
from agent.run_journal import RunJournalUnavailable
from agent.tool_runtime import RuntimeLimit
from agent.trace import JobCancelled


RUN_STOP_ERRORS = (RuntimeLimit, RunScopeError, RunJournalUnavailable)


def provider_timeout(seconds):
    seconds = float(seconds)
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError('provider timeout must be finite and positive')
    checkpoint_current_run()
    context = current_run()
    return min(seconds, context.budget.remaining_seconds) if context is not None else seconds


@contextmanager
def provider_attempt(seconds):
    """Bound a hooked HTTP attempt; an in-flight socket is not force-aborted."""
    timeout = provider_timeout(seconds)
    context = current_run()
    if context is not None:
        context.budget.before_provider()
    try:
        yield timeout
    except (JobCancelled, CancelledError, KeyboardInterrupt, SystemExit):
        raise
    except BaseException:
        # Fatal stops take precedence over a transport fallback or late result.
        checkpoint_current_run()
        raise
    else:
        checkpoint_current_run()


@contextmanager
def llm_transport_attempt(seconds, *, deadline=None, clock=None):
    timeout = provider_timeout(seconds)
    context = current_run()
    if deadline is not None:
        if not math.isfinite(deadline) or not callable(clock):
            raise ValueError('operation deadline requires a finite value and its clock')
        if context is None:
            raise RunScopeError('operation deadline requires an active run')
        # Durable cancellation checks above can block. Charge that elapsed time
        # before counting a native attempt, using the caller's deadline clock.
        timeout = min(timeout, deadline - clock())
        if timeout <= 0:
            context.budget.stop_llm_wait('LLM_WAIT_TIMEOUT')
    if context is not None:
        context.budget.before_llm_transport()
    try:
        yield timeout
    except (JobCancelled, CancelledError, KeyboardInterrupt, SystemExit):
        raise
    except BaseException:
        checkpoint_current_run()
        raise
    else:
        checkpoint_current_run()


def checked_llm_call(function):
    @wraps(function)
    def guarded(*args, **kwargs):
        checkpoint_current_run()
        try:
            result = function(*args, **kwargs)
        except (JobCancelled, CancelledError, KeyboardInterrupt, SystemExit):
            raise
        except BaseException:
            checkpoint_current_run()
            raise
        else:
            checkpoint_current_run()
            return result
    return guarded


def checked_async_llm_call(function):
    @wraps(function)
    async def guarded(*args, **kwargs):
        checkpoint_current_run()
        try:
            result = await function(*args, **kwargs)
        except (JobCancelled, CancelledError, KeyboardInterrupt, SystemExit):
            raise  # An observed control exception retains its original identity.
        except BaseException:
            checkpoint_current_run()
            raise
        else:
            checkpoint_current_run()
            return result
    return guarded


def provider_pause(seconds, *, cancel_event=None):
    seconds = float(seconds)
    if not math.isfinite(seconds) or seconds < 0:
        raise ValueError('provider pause must be finite and nonnegative')
    checkpoint_current_run()
    context = current_run()
    if context is not None:
        seconds = min(seconds, context.budget.remaining_seconds)
    event = cancel_event if cancel_event is not None else context.cancel_event if context is not None else None
    if event is not None and event.is_set():
        raise JobCancelled()
    if context is not None and context.journal is not None:
        end = context.budget.clock() + seconds
        while True:
            context.checkpoint()
            remaining = end - context.budget.clock()
            if remaining <= 0:
                return
            interval = min(.05, remaining)
            if event is not None and callable(getattr(event, 'wait', None)):
                if event.wait(interval):
                    context.checkpoint()
                    raise JobCancelled()
            else:
                time.sleep(interval)
    if event is not None and callable(getattr(event, 'wait', None)):
        if event.wait(seconds):
            checkpoint_current_run()
            raise JobCancelled()
    elif seconds:
        time.sleep(seconds)
    checkpoint_current_run()


async def async_provider_pause(seconds):
    import asyncio
    seconds = float(seconds)
    if not math.isfinite(seconds) or seconds < 0:
        raise ValueError('provider pause must be finite and nonnegative')
    checkpoint_current_run()
    context = current_run()
    if context is None:
        await asyncio.sleep(seconds)
        return
    end = context.budget.clock() + min(seconds, context.budget.remaining_seconds)
    while True:
        checkpoint_current_run()
        remaining = end - context.budget.clock()
        if remaining <= 0:
            return
        await asyncio.sleep(min(.05, remaining, context.budget.remaining_seconds))
