"""A shared generator must resolve and return each request's own client."""
import threading

from agent.response import ResponseGenerator


def test_two_users_return_their_own_client_even_when_shared_attribute_changes(monkeypatch):
    import llm
    a, b = object(), object()
    a_assigned = threading.Event()
    b_assigned = threading.Event()
    local = threading.local()

    class RacyGenerator(ResponseGenerator):
        def __setattr__(self, name, value):
            super().__setattr__(name, value)
            if name == '_llm_client' and value is a:
                a_assigned.set()
                assert b_assigned.wait(2)
            elif name == '_llm_client' and value is b:
                b_assigned.set()

    monkeypatch.setattr(llm, 'get_llm_client', lambda: local.client)
    generator = RacyGenerator()
    results = {}
    def call(name, client):
        local.client = client
        results[name] = generator._get_llm_client()
    first = threading.Thread(target=call, args=('a', a))
    second = threading.Thread(target=call, args=('b', b))
    first.start()
    assert a_assigned.wait(2)
    second.start()
    first.join(2); second.join(2)
    assert not first.is_alive() and not second.is_alive()
    assert results == {'a': a, 'b': b}


def test_failed_resolution_never_reuses_previous_account_client_and_recovers(monkeypatch):
    import llm
    generator = ResponseGenerator()
    previous = object()
    generator._llm_client = previous
    def failed():
        raise RuntimeError('provider unavailable')
    monkeypatch.setattr(llm, 'get_llm_client', failed)
    assert generator._get_llm_client() is None
    current = object()
    monkeypatch.setattr(llm, 'get_llm_client', lambda: current)
    assert generator._get_llm_client() is current
