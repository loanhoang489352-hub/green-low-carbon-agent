"""Authenticated cold HTTP reads of final public snapshots and comparisons."""
from copy import deepcopy
import hashlib,json,os,sqlite3,subprocess,sys
from pathlib import Path
from urllib.parse import urlencode
import socket
import threading

import pytest

from server.router import RouterRegistry
from server.routers.chat import register_chat_routes
from server.errors import APIError
from tests.test_agent_stage_tasks_loop11 import runtime
from tests.test_itinerary_revision_loop20 import observed_work
from tests.test_public_observations_loop23 import journal_case
from tests.test_public_plan_snapshot_loop25 import snapshot_case
from tests.test_public_plan_comparison_loop26 import final_pair

SINGLE='/api/travel/public-plan'
COMPARE='/api/travel/public-plan-comparison'
_SOCKET_CONNECT=socket.socket.connect


@pytest.mark.parametrize('path',[SINGLE,COMPARE])
def test_registered_public_snapshot_routes_require_authentication(path):
    registry=RouterRegistry();register_chat_routes(registry)
    route=registry.find('GET',path)
    assert route is not None and route.auth_required is True
    assert registry.find('POST',path) is None
    assert registry.find('GET',path+'/extra') is None


class ColdHandler:
    def __init__(self,path,user='synthetic-a'):
        self.path=path;self.current_user={'user_id':user}
    @property
    def agent(self):pytest.fail('public archive accessed agent')
    def send_json(self,value):self.response=value


def query(path,**changes):
    values={'conversation_id':'synthetic-chat'}
    values.update({'run_id':'synthetic-run'} if path==SINGLE else {'left_run_id':'synthetic-run','right_run_id':'right-run'})
    values.update(changes);return urlencode(values)


def invoke(path,raw=None,user='synthetic-a'):
    registry=RouterRegistry();register_chat_routes(registry)
    handler=ColdHandler(path+'?'+(raw if raw is not None else query(path)),user)
    registry.find('GET',path).handler(handler)
    return handler.response


@pytest.fixture
def public_api(final_pair,monkeypatch):
    from server import public_plan_archive as archive
    final_pair.commit_right();monkeypatch.setattr(archive,'state_path',lambda:final_pair.store.path)
    return final_pair


@pytest.mark.parametrize('path',[SINGLE,COMPARE])
def test_routes_match_validated_public_values_without_agent_or_writes(public_api,path,monkeypatch):
    case=public_api;original=sqlite3.connect;trace=[]
    def connect(*args,**kwargs):
        assert kwargs.get('uri') and str(args[0]).endswith('?mode=ro')
        conn=original(*args,**kwargs)
        def authorize(action,*args):
            assert action not in {sqlite3.SQLITE_INSERT,sqlite3.SQLITE_UPDATE,sqlite3.SQLITE_DELETE,
                sqlite3.SQLITE_CREATE_TABLE,sqlite3.SQLITE_CREATE_INDEX,sqlite3.SQLITE_ALTER_TABLE}
            return sqlite3.SQLITE_OK
        conn.set_authorizer(authorize);conn.set_trace_callback(trace.append);return conn
    expected=case.left if path==SINGLE else case.compare()
    with monkeypatch.context() as patch:
        patch.setattr(sqlite3,'connect',connect)
        patch.setattr(case.store,'_connect',lambda:pytest.fail('writer initialized'))
        assert invoke(path)==expected
    assert trace.count('BEGIN')==1 and any('query_only=ON' in sql for sql in trace)


@pytest.mark.parametrize('path',[SINGLE,COMPARE])
@pytest.mark.parametrize('user',[None,'',True,1])
def test_authentication_precedes_bad_query_and_storage(path,user,monkeypatch):
    from server import public_plan_archive as archive
    monkeypatch.setattr(archive,'state_path',lambda:pytest.fail('unauthenticated storage lookup'))
    with pytest.raises(APIError) as error:invoke(path,raw='private-invalid',user=user)
    assert error.value.status==401


@pytest.mark.parametrize('path',[SINGLE,COMPARE])
@pytest.mark.parametrize('malformed',['empty','missing','duplicate','blank','foreign_user','db_path','bad_utf8',
    'double_encoded','invalid_run','invalid_cid','oversize','flag'])
def test_strict_parameters_rejected_before_database(path,malformed,monkeypatch):
    from server import public_plan_archive as archive
    raw=query(path);key='run_id' if path==SINGLE else 'right_run_id'
    if malformed=='empty':raw=''
    elif malformed=='missing':raw='conversation_id=synthetic-chat'
    elif malformed=='duplicate':raw+='&conversation_id=synthetic-chat'
    elif malformed=='blank':raw=query(path,conversation_id='')
    elif malformed=='foreign_user':raw+='&user_id=synthetic-b'
    elif malformed=='db_path':raw+='&db_path=private-synthetic'
    elif malformed=='bad_utf8':raw=raw.replace('synthetic-chat','%FF')
    elif malformed=='double_encoded':raw=raw.replace('synthetic-chat','synthetic%252Fchat')
    elif malformed=='invalid_run':raw=query(path,**{key:'../run'})
    elif malformed=='invalid_cid':raw=query(path,conversation_id='a/b')
    elif malformed=='oversize':raw+='x'*1024
    else:raw+='&flag'
    monkeypatch.setattr(archive,'state_path',lambda:pytest.fail('bad query reached storage'))
    with pytest.raises(APIError) as error:invoke(path,raw=raw)
    assert error.value.status==400 and 'private-synthetic' not in str(error.value)


@pytest.mark.parametrize('path',[SINGLE,COMPARE])
@pytest.mark.parametrize('changes',[{'conversation_id':'foreign'},{'user':'synthetic-b'},{'missing':True}])
def test_unknown_and_foreign_have_identical_fixed_not_found(public_api,path,changes):
    values={k:v for k,v in changes.items() if k=='conversation_id'}
    if changes.get('missing'):values['run_id' if path==SINGLE else 'right_run_id']='missing'
    with pytest.raises(APIError) as error:invoke(path,raw=query(path,**values),user=changes.get('user','synthetic-a'))
    assert error.value.status==404 and error.value.message=='未找到该公共行程版本记录。'


def test_owned_missing_final_comparison_does_not_invent_state_absence(public_api):
    case=public_api;case.journal.start('no-final','synthetic-a','synthetic-chat')
    value=invoke(COMPARE,query(COMPARE,right_run_id='no-final'))
    assert value['comparison_status']=='missing_final_snapshot' and value['days']==[]
    assert value['right']['run_status']=='running' and 'not_absence_of_state' in value['missing_snapshot_semantics']
    with pytest.raises(APIError) as error:invoke(SINGLE,query(SINGLE,run_id='no-final'))
    assert error.value.status==404


def test_real_core_day_edit_is_readable_by_both_http_handlers_without_another_turn(runtime):
    from agent.run_journal import RunJournal
    first=runtime.agent.chat_enhanced('synthetic-a','杭州两日游',start_new=True,command_id='e'*32)
    second=runtime.agent.chat_enhanced('synthetic-a','第2天改成博物馆',conversation_id=first.conversation_id,command_id='f'*32)
    counts=len(runtime.model.calls),len(runtime.provider.requests)
    left=first.personalization_info['run']['run_id'];right=second.personalization_info['run']['run_id']
    journal=RunJournal(runtime.agent._dialogue_store)
    assert invoke(SINGLE,query(SINGLE,conversation_id=first.conversation_id,run_id=left))==journal.public_plan('synthetic-a',first.conversation_id,left)
    compared=invoke(COMPARE,query(COMPARE,conversation_id=first.conversation_id,left_run_id=left,right_run_id=right))
    assert compared==journal.compare_public_plans('synthetic-a',first.conversation_id,left,right)
    assert compared['comparison_status']=='same_task' and compared['task_version_equal'] is False
    assert counts==(len(runtime.model.calls),len(runtime.provider.requests))


@pytest.mark.parametrize('path',[SINGLE,COMPARE])
def test_storage_corruption_maps_to_read_error_without_private_diagnostics(public_api,path):
    with sqlite3.connect(public_api.store.path) as conn:
        conn.execute("UPDATE agent_public_plan_snapshots SET payload_json='private-synthetic'")
    with pytest.raises(APIError) as error:invoke(path)
    assert error.value.status==503
    assert '读取' in str(error.value) and '保存' not in str(error.value) and '发布' not in str(error.value)
    assert 'private-synthetic' not in str(error.value)


def test_missing_and_legacy_database_no_creation_or_schema_migration(tmp_path,monkeypatch):
    from server import public_plan_archive as archive
    missing=tmp_path/'not-created/state.db';monkeypatch.setattr(archive,'state_path',lambda:missing)
    for path in (SINGLE,COMPARE):
        with pytest.raises(APIError) as error:invoke(path)
        assert error.value.status==404 and not missing.parent.exists()
    old=tmp_path/'old.db'
    with sqlite3.connect(old) as conn:conn.execute('CREATE TABLE legacy(value TEXT)')
    before=old.read_bytes();monkeypatch.setattr(archive,'state_path',lambda:old)
    for path in (SINGLE,COMPARE):
        with pytest.raises(APIError) as error:invoke(path)
        assert error.value.status==404
    assert old.read_bytes()==before


def test_cold_subprocess_routes_do_not_initialize_models_agent_or_data(public_api,tmp_path):
    script='''import sys,importlib.abc,json
from pathlib import Path
class Deny(importlib.abc.MetaPathFinder):
 def find_spec(self,name,*args):
  if name in ('main','agent.core','agent.langgraph_agent') or name.split('.')[0] in ('llm','rag','chromadb','sentence_transformers'):
   raise AssertionError('unexpected model import')
sys.meta_path.insert(0,Deny())
from server import public_plan_archive as archive
archive.state_path=lambda:Path(sys.argv[1])
from server.router import RouterRegistry
from server.routers.chat import register_chat_routes
r=RouterRegistry();register_chat_routes(r)
class Handler:
 current_user={'user_id':'synthetic-a'}
 @property
 def agent(self):raise AssertionError('agent accessed')
 def send_json(self,value):self.value=value
h=Handler();h.path='/api/travel/public-plan?conversation_id=synthetic-chat&run_id=synthetic-run'
r.find('GET','/api/travel/public-plan').handler(h)
assert h.value['stage']=='state_committed'
print('cold-public-archive')
'''
    missing=tmp_path/'not-created-data'
    env=dict(os.environ,PYTHONPATH=str(Path(__file__).resolve().parents[1]/'src'),DATA_DIR=str(missing),
             TMP=str(tmp_path),TEMP=str(tmp_path),PYTHONDONTWRITEBYTECODE='1')
    result=subprocess.run([sys.executable,'-c',script,str(public_api.store.path)],cwd=tmp_path,env=env,text=True,capture_output=True,timeout=20)
    assert result.returncode==0,result.stderr
    assert result.stdout.strip()=='cold-public-archive' and not missing.exists()


def test_real_http_original_dispatcher_real_session_tokens_and_no_plan_writes(public_api,tmp_path,monkeypatch):
    from http.client import HTTPConnection
    from http.server import ThreadingHTTPServer
    from server import app
    import paths
    monkeypatch.setattr(paths,'DATA_DIR',tmp_path)
    monkeypatch.setattr(paths,'ACCOUNTS_DB',tmp_path/'auth.db')
    from auth import account_manager as accounts
    monkeypatch.setattr(accounts,'DB_PATH',str(paths.ACCOUNTS_DB));monkeypatch.setattr(accounts.AccountManager,'_initialized',False)
    monkeypatch.setenv('REGISTRATION_OPEN','true');monkeypatch.delenv('INVITE_CODE',raising=False)
    mgr=accounts.AccountManager();tokens={}
    for name,user in [('synthetic_api_a','synthetic-a'),('synthetic_api_b','synthetic-b')]:
        result=mgr.register(name,'synthetic-pass-123');assert result['success']
        assert mgr.link_user_profile(result['account_id'],user)
        tokens[user]=mgr.login(name,'synthetic-pass-123')['session_id']
    registry=RouterRegistry();register_chat_routes(registry)
    monkeypatch.setattr(app,'get_registry',lambda:registry)
    monkeypatch.setenv('AUTH_ENABLED','true');monkeypatch.setenv('PUBLIC_GATEWAY','true')
    monkeypatch.setenv('PUBLIC_CHAT_TRANSPORT','polling');monkeypatch.setenv('RATE_LIMIT_ENABLED','false')
    def localhost_connect(sock,address):
        assert address[0]=='127.0.0.1','test attempted external transport'
        return _SOCKET_CONNECT(sock,address)
    monkeypatch.setattr(socket.socket,'connect',localhost_connect)
    class Handler(app.create_handler()):
        _auth_account_mgr=mgr
        @property
        def agent(self):raise AssertionError('HTTP read initialized agent')
        def log_message(self,*args):pass
    original=sqlite3.connect;writes=[]
    def connect(database,*args,**kwargs):
        conn=original(database,*args,**kwargs)
        if kwargs.get('uri') and 'state.db' in str(database):
            def authorize(action,*args):
                if action in {sqlite3.SQLITE_INSERT,sqlite3.SQLITE_UPDATE,sqlite3.SQLITE_DELETE,
                    sqlite3.SQLITE_CREATE_TABLE,sqlite3.SQLITE_CREATE_INDEX,sqlite3.SQLITE_ALTER_TABLE}:
                    writes.append(action);return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK
            conn.set_authorizer(authorize)
        return conn
    monkeypatch.setattr(sqlite3,'connect',connect)
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    def request(path,token=None,method='GET'):
        conn=HTTPConnection('127.0.0.1',server.server_port,timeout=5)
        try:
            conn.request(method,path,headers={'Authorization':'Bearer '+token} if token else {})
            response=conn.getresponse();return response.status,json.loads(response.read()),dict(response.getheaders())
        finally:conn.close()
    try:
        url=SINGLE+'?'+query(SINGLE)
        assert request(url)[0]==401
        assert request(url,'invalid-synthetic-session')[0]==401
        assert request(url,tokens['synthetic-b'])[0]==404
        status,value,headers=request(url,tokens['synthetic-a'])
        assert status==200 and value==public_api.left and 'no-store' in headers['Cache-Control']
        status,value,_=request(COMPARE+'?'+query(COMPARE),tokens['synthetic-a'])
        assert status==200 and value['public_projection_equal'] is True
        assert request(url+'&user_id=synthetic-b',tokens['synthetic-a'])[0]==400
        assert request(url,tokens['synthetic-a'],method='POST')[0]==404
        with original(public_api.store.path) as writer:writer.execute("UPDATE agent_public_plan_snapshots SET payload_sha256='private-synthetic'")
        status,value,_=request(url,tokens['synthetic-a'])
        assert status==503 and 'private-synthetic' not in json.dumps(value)
        assert not writes
    finally:
        server.shutdown();server.server_close();thread.join(timeout=3)
