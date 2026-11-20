"""Live local HTTP capability snapshots over an isolated legacy-source candidate."""
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
import sqlite3
import threading

import pytest

from tests.test_capability_observation_20261031 import local_schemas, observed


@pytest.fixture
def http_probe(local_schemas, observed, monkeypatch):
    from server import app
    from server.router import RouterRegistry
    from server.routers.system import register_system_routes
    registry=RouterRegistry();register_system_routes(registry)
    monkeypatch.setattr(app,'get_registry',lambda:registry)
    monkeypatch.setenv('RATE_LIMIT_ENABLED','false')
    class Handler(app.create_handler()):
        @property
        def agent(self):
            pytest.fail('capability/ready HTTP requested an agent or model')
        def log_message(self,*args):pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    def get(path='/api/agent/capabilities'):
        connection=HTTPConnection('127.0.0.1',server.server_port,timeout=3)
        try:
            connection.request('GET',path);response=connection.getresponse()
            return response.status,dict(response.getheaders()),json.loads(response.read())
        finally:connection.close()
    try:yield get
    finally:server.shutdown();server.server_close();thread.join(timeout=3)


def test_same_url_reports_current_initialization_states_and_disables_cache(http_probe,observed):
    def report():
        status,headers,value=http_probe()
        assert status==200 and 'no-store' in headers['Cache-Control']
        assert value['external_provider_checks']=='not_performed'
        assert value['dependencies']['travel_tools']=='unknown'
        assert value['capabilities']['travel']['ready'] is False
        return value
    assert report()['dependencies']['agent']=='unknown'
    first=observed.begin();value=report()
    assert value['dependencies']['agent']=='starting' and not value['capabilities']['chat']['ready']
    assert observed.failed(first);assert report()['dependencies']['agent']=='failed'
    second=observed.begin();assert not observed.ready(first,retrieval_state='ready')
    assert report()['dependencies']['agent']=='starting'
    assert observed.ready(second,retrieval_state='failed')
    value=report();assert value['capabilities']['chat']=={'ready':True,'degraded':True,'reason':'retrieval_failed'}
    status,headers,ready=http_probe('/api/ready')
    assert status==200 and ready['ready'] is True and ready['scope']=='accounts_database_reachable'
    assert ready['capabilities_url']=='/api/agent/capabilities'


def test_schema_failure_does_not_publish_rows_paths_or_exception_details(http_probe,local_schemas,observed):
    generation=observed.begin();observed.ready(generation,retrieval_state='unknown')
    with sqlite3.connect(local_schemas['households']) as conn:conn.execute('DROP TABLE household_plans')
    status,headers,value=http_probe()
    assert status==200 and not value['capabilities']['energy']['ready']
    assert value['schema_checks']['households']=={'state':'failed','reason':'required_schema_missing'}
    assert set(value)=={'schema_version','probe_kind','process_alive','dependencies','capabilities',
                        'schema_checks','initialization_generation','observation_scope','external_provider_checks'}
    encoded=json.dumps(value)
    assert str(local_schemas['households']) not in encoded and 'password_hash' not in encoded
    assert 'no-store' in headers['Cache-Control']
