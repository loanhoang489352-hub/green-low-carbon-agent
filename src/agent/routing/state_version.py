"""Version metadata is local Python state, never part of the stored task JSON."""
from copy import deepcopy


CONFLICT_MESSAGE = "当前任务已被另一轮更新，本轮旧结果未覆盖任务。请查看最新方案后重试。"


class StateConflict(RuntimeError):
    code = "STATE_CONFLICT"

    def __init__(self):
        super().__init__(CONFLICT_MESSAGE)


class StateSnapshot(dict):
    def __init__(self, value, *, revision, exists, scope):
        if type(revision) is not int or revision < 0 or type(exists) is not bool:
            raise ValueError("invalid state revision")
        super().__init__(value)
        self._revision = revision
        self._exists = exists
        self._store_scope = scope

    @property
    def revision(self):
        return self._revision

    def __deepcopy__(self, memo):
        result = StateSnapshot({}, revision=self._revision, exists=self._exists, scope=self._store_scope)
        memo[id(self)] = result
        result.update(deepcopy(dict(self), memo))
        return result
