"""Owned async transport tasks with bounded waiting and honest cancellation."""
import asyncio
import time
from threading import Lock

from agent.llm_wait import get_llm_runtime
from agent.provider_runtime import llm_transport_attempt, provider_timeout
from agent.run_context import current_run


_pending_tasks = set()
_pending_lock = Lock()


async def async_llm_operation(call, seconds):
    timeout = provider_timeout(seconds)
    context = current_run()
    deadline = time.monotonic() + timeout if context is not None else None
    async def invoke():
        remaining = timeout
        if deadline is not None:
            context.checkpoint()
            remaining = min(timeout, deadline - time.monotonic())
            if remaining <= 0:
                context.budget.stop_llm_wait('LLM_WAIT_TIMEOUT')
        with llm_transport_attempt(remaining, deadline=deadline, clock=time.monotonic) as native_timeout:
            return await call(native_timeout)
    if context is None:
        return await invoke()
    _, _, release = get_llm_runtime().reserve_operation(asynchronous=True)
    coroutine = invoke()
    try:
        task = asyncio.create_task(coroutine)
    except BaseException:
        coroutine.close()
        release()
        raise
    with _pending_lock:
        _pending_tasks.add(task)
    def complete(done):
        try:
            done.exception()  # Retrieve late errors without logging provider data.
        except BaseException:
            pass
        finally:
            with _pending_lock:
                _pending_tasks.discard(done)
            release()
    task.add_done_callback(complete)
    try:
        while True:
            context.checkpoint()
            remaining = min(deadline - time.monotonic(), context.budget.remaining_seconds)
            if remaining <= 0:
                context.checkpoint()
                context.budget.stop_llm_wait('LLM_WAIT_TIMEOUT')
            done, _ = await asyncio.wait({task}, timeout=min(.05, remaining))
            context.checkpoint()
            if task in done:
                return task.result()
    except BaseException as error:
        if isinstance(error, asyncio.CancelledError):
            context.budget.mark_cancelled()
            signal = getattr(context.cancel_event, 'set', None)
            if callable(signal):
                signal()
        if not task.done():
            task.cancel()
            try:
                # wait_for can wait forever for cancellation acknowledgement.
                await asyncio.wait({task}, timeout=min(.05, timeout))
            except BaseException:
                pass  # A second cancellation cannot replace the original stop.
        raise
