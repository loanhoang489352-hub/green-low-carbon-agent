"""Warmup must preload the reranker so cold retrieve() keeps精排 instead of skipping."""
from server import agent_warmup


class _Reranker:
    def __init__(self):
        self.is_loaded = False
        self.loaded = False

    def load(self):
        self.loaded = True
        self.is_loaded = True
        return True


class _Rag:
    def __init__(self, reranker):
        self._reranker = reranker

    @property
    def reranker(self):
        return self._reranker


class _Agent:
    def __init__(self, reranker):
        self.rag_engine = _Rag(reranker)


def test_warmup_preloads_reranker():
    rr = _Reranker()
    agent = _Agent(rr)
    thread = agent_warmup.start_warmup(lambda: agent, enabled=True)
    thread.join(5)
    assert rr.loaded and rr.is_loaded


def test_warmup_tolerates_missing_rag_engine():
    class _Bare:
        pass

    thread = agent_warmup.start_warmup(lambda: _Bare(), enabled=True)
    thread.join(5)  # no exception, no reranker attempt


def test_warmup_disabled_returns_none():
    assert agent_warmup.start_warmup(lambda: None, enabled='0') is None
