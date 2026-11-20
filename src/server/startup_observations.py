"""Non-blocking snapshots of initialization already performed by main.

Never import main/get_agent here. Public observations contain only state codes.
"""
from threading import Lock

from server.capabilities import CapabilityState


class StartupObservations:
    def __init__(self):
        self._lock = Lock()
        self._generation = 0
        self._agent = CapabilityState.UNKNOWN
        self._retrieval = CapabilityState.UNKNOWN

    def begin(self):
        with self._lock:
            self._generation += 1
            self._agent = CapabilityState.STARTING
            self._retrieval = CapabilityState.UNKNOWN
            return self._generation

    def ready(self, generation, *, retrieval_state=CapabilityState.UNKNOWN):
        retrieval = CapabilityState(retrieval_state)
        with self._lock:
            if generation != self._generation or self._agent != CapabilityState.STARTING:
                return False
            self._agent = CapabilityState.READY
            self._retrieval = retrieval
            return True

    def failed(self, generation):
        with self._lock:
            if generation != self._generation or self._agent != CapabilityState.STARTING:
                return False
            self._agent = CapabilityState.FAILED
            self._retrieval = CapabilityState.UNKNOWN
            return True

    def snapshot(self):
        with self._lock:
            return {"generation": self._generation, "agent": self._agent.value,
                    "retrieval": self._retrieval.value}


_observations = StartupObservations()


def get_startup_observations():
    return _observations
