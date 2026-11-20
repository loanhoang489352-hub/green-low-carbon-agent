"""Health observes RAG without constructing it or fetching the full collection."""
import sys
from types import ModuleType, SimpleNamespace
import pytest
from server import health


def install(monkeypatch, instance):
    module = ModuleType('rag.rag_engine')
    module._rag_engine_instance = instance
    def forbidden(*args, **kwargs):
        pytest.fail('health must not initialize RAG')
    module.get_rag_engine = forbidden
    monkeypatch.setitem(sys.modules, 'rag.rag_engine', module)


def test_unimported_does_not_load(monkeypatch):
    monkeypatch.delitem(sys.modules, 'rag.rag_engine', raising=False)
    result = health._check_vector_store()
    assert 'rag.rag_engine' not in sys.modules
    assert result['status'] == 'ok'
    assert 'not initialized' in result['detail']


def test_cold_singleton_not_constructed(monkeypatch):
    install(monkeypatch, None)
    assert 'not initialized' in health._check_vector_store()['detail']


def test_store_not_configured(monkeypatch):
    install(monkeypatch, SimpleNamespace(_vector_store=None))
    assert 'not configured' in health._check_vector_store()['detail']


def test_existing_store_count(monkeypatch):
    install(monkeypatch, SimpleNamespace(_vector_store=SimpleNamespace(count=lambda: 7)))
    result = health._check_vector_store()
    assert result['status'] == 'ok'
    assert 'count=7' in result['detail']


def test_missing_count_never_fetches_collection(monkeypatch):
    def forbidden():
        pytest.fail('must not fetch collection')
    install(monkeypatch, SimpleNamespace(_vector_store=SimpleNamespace(_collection=SimpleNamespace(get=forbidden))))
    result = health._check_vector_store()
    assert result['status'] == 'degraded'


def test_count_error_is_degraded(monkeypatch):
    def broken():
        raise RuntimeError('unavailable')
    install(monkeypatch, SimpleNamespace(_vector_store=SimpleNamespace(count=broken)))
    assert health._check_vector_store()['status'] == 'degraded'
