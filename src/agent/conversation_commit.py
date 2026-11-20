"""A request-local owner prevents nested branches committing the same turn."""
from contextlib import contextmanager
from contextvars import ContextVar

_owner = ContextVar('conversation_commit_owner', default=None)


@contextmanager
def defer_conversation_writes(user_id, conversation_id):
    token = _owner.set((str(user_id), str(conversation_id)))
    try:
        yield
    finally:
        _owner.reset(token)


def conversation_writes_deferred(user_id, conversation_id):
    return _owner.get() == (str(user_id), str(conversation_id))
