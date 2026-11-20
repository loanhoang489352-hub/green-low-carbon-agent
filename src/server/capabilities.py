"""Project already observed dependency states without initializing dependencies.

The caller must supply observations. Configuration alone is not a successful
provider probe. This module does no I/O and never imports main or model clients.
"""
from enum import Enum


class CapabilityState(str, Enum):
    READY = "ready"
    STARTING = "starting"
    FAILED = "failed"
    DISABLED = "disabled"
    UNKNOWN = "unknown"


def _state(value):
    if not isinstance(value, (str, CapabilityState)):
        raise ValueError("capability state must be a supported state string")
    try:
        return CapabilityState(value)
    except ValueError:
        # Never echo untrusted input such as a provider exception or a URL.
        raise ValueError("unsupported capability state") from None


def build_capability_report(*, process_alive, agent_state, storage_state,
                            retrieval_state=CapabilityState.UNKNOWN,
                            travel_tools_state=CapabilityState.UNKNOWN,
                            energy_rules_state=CapabilityState.UNKNOWN,
                            energy_storage_state=None):
    """Return a safe snapshot. No missing observation is inferred as ready."""
    if type(process_alive) is not bool:
        raise ValueError("process_alive must be a boolean")
    dependencies = {
        "agent": _state(agent_state),
        "storage": _state(storage_state),
        "retrieval": _state(retrieval_state),
        "travel_tools": _state(travel_tools_state),
        "energy_rules": _state(energy_rules_state),
        "energy_storage": _state(storage_state if energy_storage_state is None else energy_storage_state),
    }

    def capability(required):
        if not process_alive:
            return {"ready": False, "degraded": False, "reason": "process_not_running"}
        for name in required:
            state = dependencies[name]
            if state != CapabilityState.READY:
                return {"ready": False, "degraded": False,
                        "reason": name + "_" + state.value}
        degraded = dependencies["retrieval"] != CapabilityState.READY
        return {"ready": True, "degraded": degraded,
                "reason": "retrieval_" + dependencies["retrieval"].value if degraded else "ready"}

    return {
        "schema_version": 1,
        "probe_kind": "observed_capabilities",
        "process_alive": process_alive,
        "dependencies": {name: state.value for name, state in dependencies.items()},
        "capabilities": {
            "chat": capability(("agent", "storage")),
            "travel": capability(("agent", "storage", "travel_tools")),
            "energy": capability(("agent", "storage", "energy_storage", "energy_rules")),
        },
    }
