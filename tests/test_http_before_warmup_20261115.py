import ast
from pathlib import Path
import threading
import pytest
from server.agent_warmup import start_warmup


def test_blocked_getter_does_not_block_starter():
    entered,release,returned=threading.Event(),threading.Event(),threading.Event()
    workers=[]
    def getter():
        entered.set();release.wait(4)
    def starter():
        workers.append(start_warmup(getter,enabled='true'));returned.set()
    calling=threading.Thread(target=starter,daemon=True);calling.start()
    try:
        assert entered.wait(1)
        assert returned.wait(1),'HTTP startup blocked on model getter'
        assert workers[0].is_alive() and workers[0].daemon
    finally:
        release.set();calling.join(1)
        for worker in workers:worker.join(1)


@pytest.mark.parametrize('value',['0','false','no','off',False])
def test_disabled_skips_initialization(value):
    def forbidden():pytest.fail('warmup disabled')
    assert start_warmup(forbidden,enabled=value) is None


def test_failure_is_contained_and_private_message_not_logged(caplog):
    def failure():raise RuntimeError('PRIVATE_SYNTHETIC_DO_NOT_LOG')
    worker=start_warmup(failure,enabled=True);worker.join(1)
    assert not worker.is_alive()
    assert 'RuntimeError' in caplog.text
    assert 'PRIVATE_SYNTHETIC_DO_NOT_LOG' not in caplog.text


def test_run_server_binds_http_and_handlers_before_warmup():
    source=(Path(__file__).resolve().parents[1]/'src/main.py').read_text(encoding='utf-8')
    function=next(n for n in ast.parse(source).body if isinstance(n,ast.FunctionDef) and n.name=='run_server')
    calls=[n for n in ast.walk(function) if isinstance(n,ast.Call)]
    def line(name):
        return next(n.lineno for n in calls if (isinstance(n.func,ast.Name) and n.func.id==name) or (isinstance(n.func,ast.Attribute) and n.func.attr==name))
    assert line('ThreadingHTTPServer') < line('install_signal_handlers') < line('start_warmup') < line('serve_forever')
    assert not any(isinstance(n.func,ast.Name) and n.func.id=='get_agent' for n in calls)


def test_loopback_http_responds_while_warmup_is_blocked():
    from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
    import urllib.request
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200);self.end_headers();self.wfile.write(b'listener-ready')
        def log_message(self,*args):pass
    release=threading.Event()
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    serving=threading.Thread(target=server.serve_forever,daemon=True);serving.start()
    warming=start_warmup(lambda:release.wait(4),enabled=True)
    try:
        with urllib.request.urlopen('http://127.0.0.1:'+str(server.server_port),timeout=1) as response:
            assert response.status==200 and response.read()==b'listener-ready'
        assert warming.is_alive()
    finally:
        release.set();warming.join(1);server.shutdown();server.server_close();serving.join(1)

@pytest.mark.parametrize('mode', ['local', 'no_key', 'remote', 'unavailable', 'disabled'])
def test_graph_warmup_stays_local_and_optional(monkeypatch, caplog, mode):
    calls = []
    monkeypatch.setenv('NEO4J_USER', 'synthetic')
    monkeypatch.setenv('NEO4J_PASSWORD', '' if mode == 'no_key' else 'synthetic')
    monkeypatch.setenv('NEO4J_HTTP_URL', 'https://example.test' if mode == 'remote' else 'http://localhost:7474')
    def lookup(query, limit):
        calls.append((query, limit))
        if mode == 'unavailable':
            raise RuntimeError('private-graph-details')
        return {}
    monkeypatch.setattr('knowledge.neo4j_projection.retrieve_graph_knowledge', lookup)
    worker = start_warmup(lambda: calls.append('ready'), enabled=mode != 'disabled')
    if worker:
        worker.join(2)
        assert not worker.is_alive()
    expected = [] if mode == 'disabled' else ['ready']
    if mode in ('local', 'unavailable'):
        expected.append(('公交 地铁 步行 高铁 骑行', 2))
    assert calls == expected
    assert 'private-graph-details' not in caplog.text

