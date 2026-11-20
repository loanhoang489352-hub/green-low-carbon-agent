"""Serialize an account's complete turn within the current single app process.

Keep different accounts independent. This is not a multi-process database CAS.
"""
from functools import wraps
from inspect import signature
import os
from pathlib import Path
from threading import Lock, RLock
from weakref import WeakValueDictionary

_guard = Lock()
_locks = WeakValueDictionary()


def serialized_user_turn(function):
    parameters = signature(function)
    @wraps(function)
    def wrapped(agent, user_id, *args, **kwargs):
        from agent.routing.demand import DialogueStateStore
        store = getattr(agent, '_dialogue_store', None)
        path = getattr(store, 'path', None) or DialogueStateStore().path
        key = (os.path.normcase(str(Path(path).resolve())), str(user_id))
        with _guard:
            lock = _locks.get(key)
            if lock is None:
                lock = RLock()
                _locks[key] = lock
        # Retain a strong reference through waiting and submission. Never hold
        # the registry guard while waiting for another account's turn.
        cancel_event = parameters.bind_partial(agent, user_id, *args, **kwargs).arguments.get('cancel_event')
        while not lock.acquire(timeout=0.1):
            if cancel_event is not None and cancel_event.is_set():
                from agent.trace import JobCancelled
                raise JobCancelled()
        try:
            return function(agent, user_id, *args, **kwargs)
        finally:
            lock.release()
    return wrapped
