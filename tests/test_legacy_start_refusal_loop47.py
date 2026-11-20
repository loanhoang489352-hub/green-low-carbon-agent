"""Legacy entry refuses durable protocol state before any startup side effect."""
import ast
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from types import SimpleNamespace

import pytest

from server import execution_downgrade as protocol
from tests.test_execution_downgrade_loop45 import sample_row,PROTOCOLS


class StartupReached(RuntimeError):pass


def all_schemas(path):
    # Actual writer DDL exported by the root harness, never runtime code in the legacy target.
    with sqlite3.connect(path) as conn:
        conn.executescript(Path(os.environ['LOOP47_SYNTHETIC_SCHEMA']).read_text(encoding='utf-8'))


@pytest.fixture(autouse=True)
def source_scope():
    assert Path(protocol.__file__).resolve()==Path(os.environ['LOOP47_EXPECTED_ROOT'])/'src/server/execution_downgrade.py'


def database(path):
    with sqlite3.connect(path) as conn:
        conn.execute('CREATE TABLE agent_run_cancellations(run_id TEXT,user_id TEXT,conversation_id TEXT,requested_at TEXT)')
        conn.execute('INSERT INTO agent_run_cancellations VALUES(?,?,?,?)',('synthetic-run','synthetic-user','synthetic-chat','synthetic-time'))


def entry(name,monkeypatch,path):
    main=Path(os.environ['LOOP47_TARGET_MAIN']).resolve()
    tree=ast.parse(main.read_text(encoding='utf-8'))
    node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name==name)
    statements=[]
    def reached(*args,**kwargs):statements.append('startup');raise StartupReached('synthetic-startup-side-effect')
    import paths
    monkeypatch.setattr(paths,'DATA_DIR',path.parent)
    monkeypatch.setitem(sys.modules,'observability',SimpleNamespace(setup_logging=reached))
    values={'os':os,'print':lambda *args,**kwargs:None,'get_agent':reached}
    exec(compile(ast.Module(body=[node],type_ignores=[]),str(main),'exec'),values)
    return values[name],statements


def test_existing_protocol_data_must_be_refused(tmp_path):
    path=tmp_path/'dialogue_state.db';database(path)
    reject=getattr(protocol,'reject_incompatible_legacy_start',None)
    assert callable(reject),'legacy startup refusal is not implemented'
    with pytest.raises(RuntimeError,match='LEGACY_EXECUTION_PROTOCOL_BLOCKED'):reject(path)


@pytest.mark.parametrize('name',['run_server','run_cli'])
def test_real_legacy_main_body_refuses_before_startup(name,tmp_path,monkeypatch):
    path=tmp_path/'dialogue_state.db';database(path);before=path.read_bytes()
    function,statements=entry(name,monkeypatch,path)
    with pytest.raises(RuntimeError,match='LEGACY_EXECUTION_PROTOCOL_BLOCKED'):function()
    assert not statements and path.read_bytes()==before


@pytest.mark.parametrize('name',['run_server','run_cli'])
@pytest.mark.parametrize('table',list(PROTOCOLS.values()))
def test_each_real_schema_record_vetoes_the_actual_entry(name,table,tmp_path,monkeypatch):
    path=tmp_path/'dialogue_state.db';all_schemas(path);sample_row(path,table);before=path.read_bytes()
    function,statements=entry(name,monkeypatch,path)
    with pytest.raises(protocol.LegacyExecutionStartBlocked) as error:function()
    assert error.value.code==str(error.value)=='LEGACY_EXECUTION_PROTOCOL_BLOCKED'
    assert 'private' not in str(error.value) and str(path) not in str(error.value)
    assert not statements and path.read_bytes()==before


@pytest.mark.parametrize('name',['run_server','run_cli'])
@pytest.mark.parametrize('kind',['legacy','empty_protocol'])
def test_no_protocol_veto_preserves_original_next_step_and_is_not_a_release_permit(name,kind,tmp_path,monkeypatch):
    path=tmp_path/'dialogue_state.db'
    if kind=='empty_protocol':all_schemas(path)
    else:
        with sqlite3.connect(path) as conn:
            conn.execute('CREATE TABLE dialogue_state(user_id TEXT,state TEXT)')
            conn.execute('INSERT INTO dialogue_state VALUES(?,?)',('synthetic-user','synthetic-private-payload'))
    before=path.read_bytes();function,statements=entry(name,monkeypatch,path)
    assert protocol.reject_incompatible_legacy_start(path) is None
    report=protocol.legacy_execution_probe(path)
    assert report['writers_quiesced'] is report['legacy_start_authorized'] is False
    with pytest.raises(StartupReached):function()
    assert statements==['startup'] and path.read_bytes()==before


@pytest.mark.parametrize('name',['run_server','run_cli'])
@pytest.mark.parametrize('kind',['missing','corrupt','future','view','bad_columns','uppercase_future'])
def test_unknown_state_vetoes_before_any_create_or_initialization(name,kind,tmp_path,monkeypatch):
    path=tmp_path/'dialogue_state.db'
    if kind=='missing':path=tmp_path/'absent'/'dialogue_state.db'
    elif kind=='corrupt':path.write_text('synthetic-private-corrupt',encoding='utf-8')
    else:
        ddl={'future':'CREATE TABLE agent_synthetic_future(private_value TEXT)',
            'uppercase_future':'CREATE TABLE AGENT_SYNTHETIC_FUTURE(private_value TEXT)',
            'view':'CREATE VIEW agent_commands AS SELECT 1 AS command_id',
            'bad_columns':'CREATE TABLE agent_commands(command_id TEXT)'}[kind]
        with sqlite3.connect(path) as conn:conn.execute(ddl)
    before=path.read_bytes() if path.exists() else None
    function,statements=entry(name,monkeypatch,path)
    with pytest.raises(protocol.LegacyExecutionStartBlocked) as error:function()
    assert error.value.code==str(error.value)=='LEGACY_EXECUTION_PROTOCOL_UNKNOWN'
    assert not statements and (path.read_bytes() if path.exists() else None)==before
    if kind=='missing':assert not path.parent.exists()


@pytest.mark.parametrize('name',['run_server','run_cli'])
@pytest.mark.parametrize('kind',['run_cancel','command_done','admission_cancel'])
def test_actual_terminal_writers_and_acknowledged_cancellation_remain_blockers(name,kind,tmp_path,monkeypatch):
    import tempfile
    from agent.routing.demand import DialogueStateStore
    from agent.run_journal import RunJournal
    from agent.run_cancellation import request_run_cancel
    from agent.commands import CommandLedger,Claim
    from server.job_receipts import JobReceiptStore
    from agent.job_cancellation import request_admission_cancel
    monkeypatch.setattr(tempfile,'tempdir',str(tmp_path))
    path=tmp_path/'dialogue_state.db';store=DialogueStateStore(path)
    if kind=='admission_cancel':
        receipts=JobReceiptStore(store,owner_epoch='synthetic-loop47-owner')
        receipts.accept('synthetic-user','b'*32,{'command_id':'a'*32,'command_fingerprint':'c'*64})
        request_admission_cancel(path,'synthetic-user','a'*32,'b'*32)
        receipts.finish('synthetic-user','b'*32,'cancelled')
        assert request_admission_cancel(path,'synthetic-user','a'*32,'b'*32)['request_status']=='acknowledged'
    else:
        journal=RunJournal(store,owner_epoch='synthetic-loop47-owner');journal.start('synthetic-run','synthetic-user','synthetic-chat')
        if kind=='run_cancel':
            request_run_cancel(path,'synthetic-user','synthetic-chat','synthetic-run')
            journal.finish('synthetic-run','synthetic-user','synthetic-chat',status='cancelled',budget={},error_code='CANCELLED')
            assert request_run_cancel(path,'synthetic-user','synthetic-chat','synthetic-run')['request_status']=='acknowledged'
        else:
            ledger=CommandLedger(store);row,won=ledger.claim('synthetic-user','a'*32,'b'*64);assert won
            claim=Claim(ledger,'synthetic-user','a'*32,row['claim_token']);ledger.bind(claim,'synthetic-run','synthetic-chat')
            journal.finish('synthetic-run','synthetic-user','synthetic-chat',status='done',budget={})
            assert ledger.complete(claim,'c'*64)=='done'
    before=path.read_bytes();function,statements=entry(name,monkeypatch,path)
    with pytest.raises(protocol.LegacyExecutionStartBlocked):function()
    assert not statements and path.read_bytes()==before


@pytest.mark.parametrize('cli',[False,True])
@pytest.mark.parametrize('kind',['blocked','missing'])
def test_full_main_in_a_fresh_process_refuses_without_listening_or_creating_data(cli,kind,tmp_path):
    data=tmp_path/'synthetic-data';path=data/'dialogue_state.db'
    if kind=='blocked':data.mkdir();database(path)
    before=path.read_bytes() if path.exists() else None
    script=r'''
from pathlib import Path
import json,os,runpy,sys
main=Path(sys.argv[1]);cli=sys.argv[2]=='True';sys.path.insert(0,str(main.parent));attempts=[]
def audit(event,args):
    if event in ('socket.connect','socket.getaddrinfo','socket.bind'):
        attempts.append(event);raise AssertionError('startup refusal attempted network')
sys.addaudithook(audit)
sys.argv=[str(main),'--cli'] if cli else [str(main),'--host','127.0.0.1','--port','0']
try:runpy.run_path(str(main),run_name='__main__')
except RuntimeError as error:
    from server.execution_downgrade import LegacyExecutionStartBlocked
    assert isinstance(error,LegacyExecutionStartBlocked),type(error).__name__
    assert not attempts
    print('LOOP47_RESULT:'+json.dumps({'code':error.code,'network_attempts':len(attempts),'agent_loaded':'agent.core' in sys.modules}))
else:raise AssertionError('legacy entry was not refused')
'''
    env={k:v for k,v in os.environ.items() if not any(w in k.upper() for w in ('API_KEY','TOKEN','SECRET','PASSWORD'))}
    env.update(DATA_DIR=str(data),GAODE_API_KEY='synthetic-test-key',DEEPSEEK_API_KEY='synthetic-test-key')
    completed=subprocess.run([sys.executable,'-X','utf8','-c',script,os.environ['LOOP47_TARGET_MAIN'],str(cli)],
        capture_output=True,text=True,encoding='utf-8',env=env,timeout=45)
    assert completed.returncode==0,completed.stdout+completed.stderr
    value=json.loads(next(line.removeprefix('LOOP47_RESULT:') for line in completed.stdout.splitlines() if line.startswith('LOOP47_RESULT:')))
    assert value=={'code':'LEGACY_EXECUTION_PROTOCOL_BLOCKED' if kind=='blocked' else 'LEGACY_EXECUTION_PROTOCOL_UNKNOWN',
                   'network_attempts':0,'agent_loaded':False}
    assert (path.read_bytes() if path.exists() else None)==before
    assert sorted(p.name for p in data.iterdir())==['dialogue_state.db'] if data.exists() else kind=='missing'
