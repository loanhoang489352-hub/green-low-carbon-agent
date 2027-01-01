"""One bounded worker owns creation, pull and cleanup of an SDK stream."""
from queue import Queue, Empty, Full
from threading import Event, Lock
import sys
import time

from agent.llm_wait import get_llm_runtime, wait_llm_signal
from agent.provider_runtime import llm_transport_attempt, provider_timeout
from agent.run_context import current_run, RunScopeError


class _AbandonedStream(BaseException):
    pass


class BoundedSDKStream:
    def __init__(self, create, timeout):
        self.context = current_run()
        self.create, self.timeout = create, timeout
        self._open_deadline = time.monotonic() + timeout
        self.requests = Queue(maxsize=1)
        self.ready, self.abandoned = Event(), Event()
        self._reply_lock, self._pull_lock = Lock(), Lock()
        self._reply = None
        self._closed = False
        self._exhausted = False
        self.work = get_llm_runtime().submit(self._run, stream=True)

    def _check(self):
        self.context.checkpoint()
        if self.abandoned.is_set():
            raise _AbandonedStream()

    def _send(self, kind, value=None):
        with self._reply_lock:
            self._reply = kind, value
            self.ready.set()

    def _run(self):
        stream = None
        failure = None
        try:
            self._check()
            remaining = min(self.timeout, self._open_deadline - time.monotonic())
            if remaining <= 0:
                self.context.budget.stop_llm_wait('LLM_WAIT_TIMEOUT')
            with llm_transport_attempt(remaining, deadline=self._open_deadline, clock=time.monotonic) as timeout:
                stream = self.create(timeout)
            self._check()
            iterator = iter(stream)
            self._check()
            self._send('opened')
            while True:
                self._check()
                try:
                    self.requests.get(timeout=min(.05, self.context.budget.remaining_seconds))
                except Empty:
                    continue
                self._check()
                try:
                    value = next(iterator)
                except StopIteration:
                    self._send('eof')
                    break
                self._check()
                self._send('chunk', value)
        except BaseException as error:
            failure = error
        finally:
            close = getattr(stream, 'close', None)
            if callable(close):
                try:
                    close()
                except Exception:
                    pass  # Preserve the existing soft SDK cleanup contract.
                except BaseException as error:
                    failure = failure or error
            if failure is not None:
                self._send('error', failure)
            elif not self.ready.is_set():
                self._send('closed')
        if failure is not None:
            raise failure

    def _receive(self, *, deadline=None):
        if current_run() is not self.context:
            raise RunScopeError('stream belongs to another execution')
        wait_llm_signal(self.ready, self.timeout, self.context, deadline=deadline)
        with self._reply_lock:
            reply = self._reply
            self._reply = None
            self.ready.clear()
        if reply[0] == 'error':
            raise reply[1]
        return reply

    def opened(self):
        kind, _ = self._receive(deadline=self._open_deadline)
        if kind != 'opened':
            raise RunScopeError('stream did not open')
        return self

    def __iter__(self):
        return self

    def __next__(self):
        if self._closed or self._exhausted:
            raise StopIteration
        if not self._pull_lock.acquire(blocking=False):
            raise RunScopeError('stream already has a pending consumer')
        try:
            if self._closed or self._exhausted:
                raise StopIteration
            if current_run() is not self.context:
                raise RunScopeError('stream belongs to another execution')
            self.context.checkpoint()
            self.requests.put_nowait('next')
            kind, value = self._receive()
            if kind == 'chunk':
                return value
            # Content EOF is permanent; close still waits for real SDK cleanup.
            self._exhausted = True
            raise StopIteration
        except StopIteration:
            raise
        except BaseException:
            try:
                self.close()
            except BaseException:
                pass
            raise
        finally:
            self._pull_lock.release()

    def close(self):
        with self._reply_lock:
            if self._closed:
                return
            self._closed = True
            self.abandoned.set()
        try:
            self.requests.put_nowait('close')
        except Full:
            pass
        interrupted = sys.exc_info()[0] is not None
        try:
            self.context.checkpoint()
        except BaseException:
            # Cleanup may outlive a stopped owner; it must not replace it.
            self.work.finished.wait(min(.05, self.timeout))
            return
        if interrupted:
            if not self.work.finished.wait(min(.05, self.timeout)):
                self.context.budget.stop_llm_wait('LLM_WAIT_TIMEOUT')
            return
        try:
            self.work.wait(min(self.timeout, self.context.budget.remaining_seconds))
        except _AbandonedStream:
            pass


def open_sdk_stream(create, seconds):
    timeout = provider_timeout(seconds)
    if current_run() is None:
        with llm_transport_attempt(timeout) as native_timeout:
            return create(native_timeout)
    stream = BoundedSDKStream(create, timeout)
    try:
        return stream.opened()
    except BaseException:
        try:
            stream.close()
        except BaseException:
            pass
        raise
