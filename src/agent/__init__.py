"""Public agent classes load on demand; domain modules stay independent."""

__all__ = ["GreenAgent", "LangGraphAgent"]


def __getattr__(name):
    if name == "GreenAgent":
        from .core import GreenAgent
        value = GreenAgent
    elif name == "LangGraphAgent":
        from .langgraph_agent import LangGraphAgent
        value = LangGraphAgent
    else:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()) | set(__all__))
