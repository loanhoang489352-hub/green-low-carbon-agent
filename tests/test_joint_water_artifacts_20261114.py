from copy import deepcopy
import hashlib,json,sqlite3,threading
from contextlib import closing
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from concurrent.futures import ThreadPoolExecutor
import pytest
from agent.energy import joint_water_artifacts as s
from test_joint_water_contract_20261114 import inputs


@pytest.fixture
def db(tmp_path):
    path=tmp_path/'households.db'
    with sqlite3.connect(path) as c:
        c.execute('CREATE TABLE household_profiles(user_id TEXT PRIMARY KEY,delegation_level INTEGER)')
        c.execute('CREATE TABLE household_plans(plan_id TEXT PRIMARY KEY,user_id TEXT,plan_json TEXT,status TEXT)')
        c.execute('INSERT INTO household_profiles VALUES (?,?)',('user-a',1))
        c.execute('INSERT INTO household_plans VALUES (?,?,?,?)',('plan-1','user-a',json.dumps({'id':'plan-1','user_id':'user-a','blocked':False}),'draft'))
    return path


def body(db):
    b,i,_=inputs()
    return {'request_id':'request-1',**s.plan_reference(db,'user-a','plan-1'),'baseline':b,'intervention':i}


def level(db,value):
    with sqlite3.connect(db) as c:c.execute('UPDATE household_profiles SET delegation_level=?',(value,))


def rows(db):
    with sqlite3.connect(db) as c:
        if not s._table_exists(c):return []
        return c.execute('SELECT * FROM energy_joint_water_artifacts').fetchall()


def test_persist_replay_cold_read_and_legacy_unchanged(db):
    with sqlite3.connect(db) as c:before=c.execute('SELECT * FROM household_plans').fetchall()
    request=body(db);original=deepcopy(request);first=s.create_artifact(db,'user-a',request)
    assert first['persisted'] and not first['replayed'] and request==original
    artifact=first['artifact'];assert artifact['artifact_version']==1
    assert artifact['calculation']['bindings']=={'artifact_id':artifact['artifact_id'],'artifact_version':1,
        'source_plan_id':'plan-1','source_plan_snapshot_sha256':request['plan_revision_sha256']}
    assert artifact['calculation']['metrics']['water_m3']['combined_saving']==3
    assert artifact['calculation']['inputs']=={'flow_lpm_before':9,'minutes_before':8,
        'household_shower_count':100,'flow_lpm_after':6,'minutes_after':7,
        'flow_unit':'L/min','duration_unit':'min','count_unit':'household_events'}
    assert artifact['plan_total'] is None and artifact['verified_savings'] is None
    second=s.create_artifact(db,'user-a',request)
    assert second['replayed'] and second['artifact']==artifact and len(rows(db))==1
    assert s.read_artifact(db,'user-a',artifact['artifact_id'])=={'artifact':artifact,'current_plan_revision':True}
    with sqlite3.connect(db) as c:assert before==c.execute('SELECT * FROM household_plans').fetchall()


@pytest.mark.parametrize('value,confirm,persist',[(0,False,True),(1,False,True),(2,False,False),(2,True,True),(3,False,False),(3,True,False)])
def test_permissions_and_preview_do_not_create_schema(db,value,confirm,persist):
    level(db,value);request=body(db);request['confirm']=confirm
    result=s.create_artifact(db,'user-a',request)
    assert result['persisted']==persist and bool(rows(db))==persist
    with sqlite3.connect(db) as c:assert s._table_exists(c)==persist


def test_permission_two_confirmation_persists_exact_payload(db):
    level(db,2);request=body(db)
    assert not s.create_artifact(db,'user-a',request)['persisted']
    request['confirm']=True
    assert s.create_artifact(db,'user-a',request)['persisted']
    level(db,3)
    assert s.create_artifact(db,'user-a',request)['replayed'] and len(rows(db))==1


def test_same_request_different_payload_conflicts(db):
    request=body(db);s.create_artifact(db,'user-a',request)
    request['intervention']['minutes_after']=6
    with pytest.raises(s.JointWaterError,match='CONFLICT'):s.create_artifact(db,'user-a',request)
    assert len(rows(db))==1


def test_changed_plan_is_historical_and_cannot_accept_old_reference(db):
    request=body(db);artifact=s.create_artifact(db,'user-a',request)['artifact']
    with sqlite3.connect(db) as c:c.execute("UPDATE household_plans SET plan_json=plan_json || ' '")
    assert s.read_artifact(db,'user-a',artifact['artifact_id'])['current_plan_revision'] is False
    with pytest.raises(s.JointWaterError,match='CONFLICT'):s.create_artifact(db,'user-a',request)
    assert len(rows(db))==1


@pytest.mark.parametrize('value',[4,-1,'unknown',1.5])
def test_invalid_saved_delegation_fails_closed(db,value):
    level(db,value)
    with pytest.raises(s.JointWaterError,match='DEPENDENCY_DOWN'):s.create_artifact(db,'user-a',body(db))
    assert rows(db)==[]


@pytest.mark.parametrize('variant',['missing','revoked','nan','different_device','changed_count'])
def test_invalid_estimate_is_never_persisted(db,variant):
    request=body(db)
    if variant=='missing':del request['baseline']['minutes_before']
    if variant=='revoked':request['baseline']['input_evidence']['minutes_before']['state']='revoked'
    if variant=='nan':request['intervention']['minutes_after']=float('nan')
    if variant=='different_device':request['intervention']['instance_id']='other'
    if variant=='changed_count':request['intervention']['household_shower_count']=99
    if variant=='nan':
        with pytest.raises(s.JointWaterError,match='BAD_REQUEST'):s.create_artifact(db,'user-a',request)
    else:assert not s.create_artifact(db,'user-a',request)['persisted']
    assert rows(db)==[]


def test_concurrent_duplicate_is_one_immutable_artifact(db):
    request=body(db);barrier=threading.Barrier(2)
    def create():barrier.wait(3);return s.create_artifact(db,'user-a',request)
    with ThreadPoolExecutor(2) as pool:values=list(pool.map(lambda _:create(),range(2)))
    assert values[0]['artifact']==values[1]['artifact'] and len(rows(db))==1
    assert sum(v['replayed'] for v in values)==1


def test_missing_database_is_not_created(tmp_path):
    path=tmp_path/'missing.db'
    with pytest.raises(s.JointWaterError,match='DEPENDENCY_DOWN'):s.plan_reference(path,'user-a','plan-1')
    assert not path.exists()


@pytest.mark.parametrize('broken',['json','foreign_json','blocked','missing_table'])
def test_corrupt_or_unusable_plan_fixed_failure(db,broken):
    with sqlite3.connect(db) as c:
        if broken=='missing_table':c.execute('DROP TABLE household_plans')
        elif broken=='blocked':c.execute("UPDATE household_plans SET status='blocked'")
        else:c.execute('UPDATE household_plans SET plan_json=?',('bad' if broken=='json' else '{}',))
    with pytest.raises(s.JointWaterError):s.plan_reference(db,'user-a','plan-1')


def test_auth_routes_real_loopback_http(db,monkeypatch):
    from server.router import RouterRegistry,with_auth
    from server.errors import APIError
    from server.routers.joint_water import register
    import paths
    monkeypatch.setattr(paths,'HOUSEHOLDS_DB',db)
    registry=RouterRegistry();register(registry)
    assert len(registry.list_routes())==3 and all(r.auth_required for r in registry.list_routes())
    class Auth:
        def verify_token(self,headers,data):
            token=headers.get('Authorization');return {'user_id':token[7:]} if token in ('Bearer user-a','Bearer user-b') else None
    wrapped={}
    for route in registry.list_routes():
        fn=with_auth(route.handler);fn._account_mgr=Auth();wrapped[(route.method,route.path)]=fn
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def send_json(self,value,status=200):
            text=json.dumps(value,allow_nan=False).encode();self.send_response(status);self.send_header('Cache-Control','no-store');self.send_header('Content-Length',str(len(text)));self.end_headers();self.wfile.write(text)
        def do_GET(self):self.dispatch()
        def do_POST(self):self.dispatch()
        def dispatch(self):
            route=registry.find(self.command,self.path.split('?')[0]);size=int(self.headers.get('Content-Length','0'));data=json.loads(self.rfile.read(size)) if size else {}
            try:wrapped[(route.method,route.path)](self,data)
            except APIError as error:self.send_json({'code':error.code},error.status)
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    def request(method,path,data=None,user='user-a'):
        req=Request(f'http://127.0.0.1:{server.server_port}'+path,data=json.dumps(data).encode() if data is not None else None,method=method,headers={'Authorization':'Bearer '+user})
        try:response=urlopen(req,timeout=3)
        except HTTPError as error:response=error
        with closing(response):return response.status,json.loads(response.read()),response.headers
    try:
        assert request('GET','/api/energy/joint-water/reference?plan_id=plan-1',user='invalid')[0]==401
        assert request('GET','/api/energy/joint-water/reference?plan_id=plan-1',user='user-b')[0]==404
        assert request('GET','/api/energy/joint-water/reference?plan_id=plan-1')[0]==200
        data=body(db);data['user_id']='user-b';status,value,headers=request('POST','/api/energy/joint-water',data)
        assert status==200 and value['persisted'] and headers['Cache-Control']=='no-store'
        identity=value['artifact']['artifact_id']
        assert request('GET','/api/energy/joint-water?artifact_id='+identity)[0]==200
        assert request('GET','/api/energy/joint-water?artifact_id='+identity,user='user-b')[0]==404
        assert request('POST','/api/energy/joint-water',data)[1]['replayed']
        data['intervention']['minutes_after']=6
        assert request('POST','/api/energy/joint-water',data)[0]==409
        assert request('GET','/api/energy/joint-water')[0]==400
    finally:server.shutdown();server.server_close();thread.join(3)


def test_plan_check_and_insert_hold_the_same_writer_transaction(db,monkeypatch):
    request=body(db);entered=threading.Event();release=threading.Event();original=s._plan
    def paused(conn,user,plan):
        result=original(conn,user,plan);assert conn.in_transaction
        entered.set();assert release.wait(3);return result
    monkeypatch.setattr(s,'_plan',paused)
    with ThreadPoolExecutor(1) as pool:
        future=pool.submit(s.create_artifact,db,'user-a',request)
        assert entered.wait(2)
        with sqlite3.connect(db,timeout=.05) as c:
            with pytest.raises(sqlite3.OperationalError,match='locked'):
                c.execute("UPDATE household_plans SET plan_json=plan_json || ' '")
        release.set();result=future.result(3)
    assert result['persisted'] and len(rows(db))==1


def test_insert_failure_rolls_back_and_does_not_touch_plan(db,monkeypatch):
    request=body(db);original=s._conn
    class Failing(sqlite3.Connection):
        def execute(self,sql,params=()):
            if sql.startswith('INSERT INTO energy_joint_water_artifacts'):raise sqlite3.OperationalError('synthetic insert failure')
            return super().execute(sql,params)
    def conn(path,readonly=False):
        c=sqlite3.connect(path,factory=Failing);c.row_factory=sqlite3.Row;return c
    monkeypatch.setattr(s,'_conn',conn)
    with pytest.raises(s.JointWaterError,match='DEPENDENCY_DOWN'):s.create_artifact(db,'user-a',request)
    monkeypatch.setattr(s,'_conn',original)
    assert rows(db)==[] and s.plan_reference(db,'user-a','plan-1')['plan_revision_sha256']==request['plan_revision_sha256']
    with sqlite3.connect(db) as c:assert not s._table_exists(c)


@pytest.mark.parametrize('corruption',['invalid_json','private_extra','other_identity'])
def test_corrupt_receipt_never_returned_or_rewritten(db,corruption):
    request=body(db);artifact=s.create_artifact(db,'user-a',request)['artifact']
    value='bad' if corruption=='invalid_json' else json.dumps({**artifact,**({'private_note':'private-secret'} if corruption=='private_extra' else {'artifact_id':'other'})})
    with sqlite3.connect(db) as c:c.execute('UPDATE energy_joint_water_artifacts SET result_json=?',(value,))
    with pytest.raises(s.JointWaterError,match='DEPENDENCY_DOWN'):s.read_artifact(db,'user-a',artifact['artifact_id'])
    with pytest.raises(s.JointWaterError,match='DEPENDENCY_DOWN'):s.create_artifact(db,'user-a',request)
    with sqlite3.connect(db) as c:assert c.execute('SELECT result_json FROM energy_joint_water_artifacts').fetchone()[0]==value


def test_kernel_receives_real_source_plan_and_public_binding_has_unambiguous_version(db,monkeypatch):
    original=s.evaluate_shower_joint_effect;seen=[]
    def observed(b,i,bindings):seen.append(deepcopy(bindings));return original(b,i,bindings)
    monkeypatch.setattr(s,'evaluate_shower_joint_effect',observed)
    artifact=s.create_artifact(db,'user-a',body(db))['artifact']
    assert seen==[{'plan_id':'plan-1','artifact_version':1}]
    assert 'plan_version' not in json.dumps(artifact)
    assert set(artifact['calculation']['bindings'])=={'artifact_id','artifact_version','source_plan_id','source_plan_snapshot_sha256'}
    assert artifact['source_plan_reference']['plan_id']=='plan-1'
    assert 'bindings' not in artifact['source_plan_reference']
