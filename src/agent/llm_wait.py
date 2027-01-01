"""Bound caller waiting without pretending to cancel a blocking SDK worker."""
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from threading import BoundedSemaphore, Event, Lock
import time

from agent.run_context import checkpoint_current_run, current_run
from agent.provider_runtime import llm_transport_attempt, provider_timeout
from agent.tool_runtime import RuntimeLimit


_MESSAGES = {
    'LLM_WAIT_TIMEOUT': '本轮模型等待已超时，已启动的操作可能仍在运行，请勿立即重复提交。',
    'LLM_CAPACITY': '模型执行容量已占满，本次模型请求未启动。',
}


def public_wait_error(error):
    """Only fixed public categories; never echo a provider exception string."""
    if isinstance(error, RuntimeLimit) and error.code in _MESSAGES:
        return {'code': error.code, 'message': _MESSAGES[error.code],
                'may_still_run': error.may_still_run is True}
    return None


class BoundedLLMRuntime:
    def __init__(self, max_workers=4):
        self._slots = BoundedSemaphore(max_workers)
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix='agent-llm')

    def execute(self, call, timeout, *, deadline=None):
        if deadline is None:
            deadline = time.monotonic() + timeout
        return self.submit(call, deadline=deadline).wait(timeout, deadline=deadline)

    def reserve_operation(self, *, stream=False, asynchronous=False):
        if stream and asynchronous:
            raise ValueError('one operation must have one resource kind')
        context = current_run()
        context.checkpoint()
        if not self._slots.acquire(blocking=False):
            context.budget.stop_llm_wait('LLM_CAPACITY')
            context.checkpoint()
        try:
            context.budget.begin_llm_operation(stream=stream, asynchronous=asynchronous)
        except BaseException:
            self._slots.release()
            raise
        finished = Event()
        release_lock = Lock()
        released = False
        def complete(_future=None):
            nonlocal released
            with release_lock:
                if released:
                    return
                released = True
            try:
                context.budget.finish_llm_operation(stream=stream, asynchronous=asynchronous)
            finally:
                self._slots.release()
                finished.set()
        return context, finished, complete

    def submit(self, call, *, stream=False, deadline=None):
        context, finished, complete = self.reserve_operation(stream=stream)
        try:
            copied = copy_context()
            def invoke():
                # Only synchronous requests share a single admission/wait deadline.
                # Streams retain their existing per-pull waiting contract.
                if deadline is not None:
                    context.checkpoint()
                    if time.monotonic() >= deadline:
                        context.budget.stop_llm_wait('LLM_WAIT_TIMEOUT')
                return call()
            future = self._pool.submit(copied.run, invoke)
        except BaseException:
            complete(None)
            raise
        future.add_done_callback(complete)
        return LLMWork(future, finished, context)

    def shutdown(self, *, wait=True):
        self._pool.shutdown(wait=wait, cancel_futures=False)


def wait_llm_signal(signal, timeout, context, *, deadline=None):
    deadline = min(deadline, time.monotonic() + timeout) if deadline is not None else time.monotonic() + timeout
    while True:
        context.checkpoint()
        remaining = min(deadline - time.monotonic(), context.budget.remaining_seconds)
        if remaining <= 0:
            context.checkpoint()
            context.budget.stop_llm_wait('LLM_WAIT_TIMEOUT')
        if signal.wait(min(.05, remaining)):
            context.checkpoint()
            return


class LLMWork:
    def __init__(self, future, finished, context):
        self.future, self.finished, self.context = future, finished, context

    def wait(self, timeout, *, deadline=None):
        wait_llm_signal(self.finished, timeout, self.context, deadline=deadline)
        # Native TimeoutError stays distinct from waiting timeout.
        return self.future.result()


import os as _os
_runtime = BoundedLLMRuntime(max_workers=max(4, min(int(_os.environ.get("LLM_MAX_WORKERS", "8") or 8), 32)))


def get_llm_runtime():
    return _runtime


def sync_llm_operation(call, seconds):
    timeout = provider_timeout(seconds)
    context = current_run()
    deadline = time.monotonic() + timeout if context is not None else None
    def invoke():
        remaining = timeout
        if deadline is not None:
            context.checkpoint()
            remaining = min(timeout, deadline - time.monotonic())
            if remaining <= 0:
                context.budget.stop_llm_wait('LLM_WAIT_TIMEOUT')
        with llm_transport_attempt(remaining, deadline=deadline, clock=time.monotonic) as native_timeout:
            return call(native_timeout)
    if context is None:
        return invoke()
    return _runtime.execute(invoke, timeout, deadline=deadline)
