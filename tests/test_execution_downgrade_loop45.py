"""Legacy downgrade preflight on synthetic databases; never a publication permit."""
from contextlib import closing
from pathlib import Path
from threading import Event,Thread
from urllib.parse import urlsplit,unquote
from urllib.request import url2pathname
import json
import os
import socket
import sqlite3
import subprocess
import sys

import pytest

from server.execution_downgrade import legacy_execution_probe

PROTOCOLS={
    'runs':'agent_runs','steps':'agent_run_steps','state_commits':'agent_state_commits',
    'observations':'agent_run_observations','public_snapshots':'agent_public_plan_snapshots',
    'run_cancellations':'agent_run_cancellations','commands':'agent_commands',
    'job_receipts':'agent_job_receipts','job_commands':'agent_job_commands',
    'job_cancellations':'agent_job_cancellations','owners':'agent_run_owners',
}
ROOT=Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def isolated(tmp_path,monkeypatch):
    original=sqlite3.connect
    def connect(database,*args,**kwargs):
        value=str(database)
        if value.startswith('file:'):value=url2pathname(unquote(urlsplit(value).path))
        assert Path(value).resolve().is_relative_to(tmp_path.resolve()),'database escaped synthetic test'
        return original(database,*args,**kwargs)
    monkeypatch.setattr(sqlite3,'connect',connect)
    def denied(*args,**kwargs):raise AssertionError('network forbidden')
    monkeypatch.setattr(socket,'create_connection',denied)
    monkeypatch.setattr(socket.socket,'connect',denied)


def all_schemas(path):
    from agent.run_journal import _SCHEMA as journal
    from agent.commands import _SCHEMA as commands
    from server.job_receipts import _SCHEMA as receipts
    from agent.job_admissions import LINK_SCHEMA
    from agent.job_cancellation import SCHEMA as cancellations
    from agent.run_ownership import _SCHEMA as owners
    with sqlite3.connect(path) as conn:
        conn.executescript(journal+commands+receipts+LINK_SCHEMA+cancellations+owners)


def sample_row(path,table):
    # The real writers define the schema; only synthetic values fill a single row.
    with sqlite3.connect(path) as conn:
        columns=list(conn.execute('PRAGMA table_info("'+table+'")'))
        names=[row[1] for row in columns]
        values=[('done' if row[1]=='status' else 1 if row[2].upper() in ('INTEGER','REAL')
                 else 'private-synthetic-'+row[1]) for row in columns]
        conn.execute('INSERT INTO "'+table+'"('+','.join('"'+n+'"' for n in names)+') VALUES('+','.join('?' for n in names)+')',values)


def assert_contract(report):
    assert set(report)=={'schema_version','target_execution_protocol','status','reason','protocol_data',
        'unknown_protocol_objects','database_observation','observation_scope','point_in_time','writers_quiesced','legacy_start_authorized'}
    assert report['schema_version']==1 and report['target_execution_protocol']=='legacy_without_durable_execution'
    assert set(report['protocol_data'])==set(PROTOCOLS)
    assert set(report['protocol_data'].values())<={'present','empty','absent','unknown'}
    assert report['point_in_time'] is True and report['writers_quiesced'] is False
    assert report['legacy_start_authorized'] is False
    assert report['observation_scope']=='durable_execution_protocol_presence'


def cli(script,path):
    code='''import sys,runpy
from pathlib import Path
from urllib.parse import urlsplit,unquote
from urllib.request import url2pathname
script,database=sys.argv[1:]
def audit(event,args):
    if event in ('socket.connect','socket.getaddrinfo'):raise AssertionError('CLI network forbidden')
    if event=='sqlite3.connect':
        value=str(args[0])
        if value.startswith('file:'):value=url2pathname(unquote(urlsplit(value).path))
        assert Path(value).resolve()==Path(database).resolve(),'CLI opened another database'
sys.addaudithook(audit)
sys.argv=[script,'--database',database]
runpy.run_path(script,run_name='__main__')
'''
    env={k:v for k,v in os.environ.items() if not any(x in k.upper() for x in ('API_KEY','TOKEN','SECRET','PASSWORD','PYTHONPATH','PYTHONHOME'))}
    result=subprocess.run([sys.executable,'-X','utf8','-c',code,str(script),str(path)],
        cwd=script.parents[1],env=env,capture_output=True,text=True,encoding='utf-8',timeout=20)
    assert result.returncode in (0,2) and not result.stderr,result.stderr
    report=json.loads(result.stdout);assert_contract(report)
    assert str(path) not in result.stdout and 'private-synthetic' not in result.stdout
    return result.returncode,report


def test_pending_cancel_blocks_legacy_executor_without_erasing_intent(tmp_path):
    path=tmp_path/'synthetic-state.db'
    with sqlite3.connect(path) as conn:
        conn.execute('CREATE TABLE agent_run_cancellations(run_id TEXT PRIMARY KEY,user_id TEXT NOT NULL,conversation_id TEXT NOT NULL,requested_at TEXT)')
        conn.execute('INSERT INTO agent_run_cancellations VALUES(?,?,?,?)',('run-synthetic','owner-private-synthetic','chat-synthetic','2026-11-05'))
    before=path.read_bytes()
    from server.execution_downgrade import legacy_execution_probe
    result=legacy_execution_probe(path)
    assert result['status']=='blocked'
    assert result['protocol_data']['run_cancellations']=='present'
    assert result['legacy_start_authorized'] is False
    assert path.read_bytes()==before


def test_terminal_command_receipt_still_blocks_duplicate_execution(tmp_path):
    from agent.commands import CommandLedger
    from agent.routing.demand import DialogueStateStore
    # Use the real writer's schema, without claiming a command or entering a model.
    ledger=CommandLedger(DialogueStateStore(tmp_path/'synthetic-state.db'))
    with ledger.connection() as conn:
        conn.execute('INSERT INTO agent_commands(user_id,command_id,request_hash,claim_token,owner_epoch,status) VALUES(?,?,?,?,?,?)',
                     ('owner-private-synthetic','a'*32,'b'*64,'claim-synthetic','epoch-synthetic','done'))
        conn.commit()
    from server.execution_downgrade import legacy_execution_probe
    result=legacy_execution_probe(ledger.store.path)
    assert result['status']=='blocked' and result['protocol_data']['commands']=='present'


def test_missing_database_is_unknown_and_not_created(tmp_path):
    path=tmp_path/'private-synthetic-missing'/'state.db'
    report=legacy_execution_probe(path);assert_contract(report)
    assert report['status']=='unknown' and not path.parent.exists()
    assert str(path) not in json.dumps(report)


@pytest.mark.parametrize('value',[None,{},[],False,0,''])
def test_invalid_explicit_database_never_uses_a_default(value):
    report=legacy_execution_probe(value);assert_contract(report)
    assert report['status']=='unknown' and report['database_observation']=='unavailable'


def test_legacy_normal_data_is_never_selected_and_bytes_stay_same(tmp_path,monkeypatch):
    path=tmp_path/'state.db'
    with sqlite3.connect(path) as conn:
        conn.execute('CREATE TABLE dialogue_state(user_id TEXT,state TEXT)')
        conn.execute('INSERT INTO dialogue_state VALUES(?,?)',('private-synthetic-owner','private-synthetic-payload'))
    before=path.read_bytes();original=sqlite3.connect;statements=[]
    def connect(*args,**kwargs):
        conn=original(*args,**kwargs);conn.set_trace_callback(statements.append)
        def authorizer(action,table,column,*rest):
            assert not (action==sqlite3.SQLITE_READ and table=='dialogue_state'),'legacy user row was accessed'
            assert action not in {sqlite3.SQLITE_INSERT,sqlite3.SQLITE_UPDATE,sqlite3.SQLITE_DELETE,sqlite3.SQLITE_CREATE_TABLE}
            return sqlite3.SQLITE_OK
        conn.set_authorizer(authorizer);return conn
    monkeypatch.setattr(sqlite3,'connect',connect)
    report=legacy_execution_probe(path);assert_contract(report)
    assert report['status']=='no_recorded_protocol_data'
    assert set(report['protocol_data'].values())=={'absent'} and path.read_bytes()==before
    assert any(x=='BEGIN' for x in statements) and all('immutable' not in x.lower() for x in statements)


def test_empty_real_schemas_are_not_confused_with_protocol_records(tmp_path):
    path=tmp_path/'empty.db';all_schemas(path);before=path.read_bytes()
    report=legacy_execution_probe(path);assert_contract(report)
    assert report['status']=='no_recorded_protocol_data'
    assert set(report['protocol_data'].values())=={'empty'} and path.read_bytes()==before


@pytest.mark.parametrize('public,table',PROTOCOLS.items())
def test_each_actual_protocol_table_blocks_on_a_record(public,table,tmp_path):
    path=tmp_path/'state.db';all_schemas(path);sample_row(path,table);before=path.read_bytes()
    report=legacy_execution_probe(path);assert_contract(report)
    assert report['status']=='blocked' and report['protocol_data'][public]=='present'
    assert report['reason']=='durable_protocol_data_present' and path.read_bytes()==before
    assert 'private-synthetic' not in json.dumps(report)


@pytest.mark.parametrize('ddl',[
    'CREATE TABLE agent_commands(command_id TEXT)',
    'CREATE VIEW agent_commands AS SELECT 1 AS command_id',
    'CREATE VIRTUAL TABLE agent_commands USING fts5(command_id)',
])
def test_bad_or_nonordinary_schema_is_unknown_not_empty(tmp_path,ddl):
    path=tmp_path/'state.db'
    with sqlite3.connect(path) as conn:conn.execute(ddl)
    report=legacy_execution_probe(path);assert_contract(report)
    assert report['status']=='unknown' and report['protocol_data']['commands']=='unknown'


def test_future_protocol_names_are_not_echoed_or_implicitly_ignored(tmp_path):
    path=tmp_path/'state.db'
    with sqlite3.connect(path) as conn:conn.execute('CREATE TABLE agent_private_synthetic_future(secret TEXT)')
    report=legacy_execution_probe(path)
    assert report['status']=='unknown' and report['unknown_protocol_objects'] is True
    assert 'private_synthetic_future' not in json.dumps(report)


def test_known_blocker_survives_an_additional_unknown_schema(tmp_path):
    path=tmp_path/'state.db';all_schemas(path);sample_row(path,'agent_run_cancellations')
    with sqlite3.connect(path) as conn:conn.execute('CREATE TABLE agent_private_synthetic_future(secret TEXT)')
    report=legacy_execution_probe(path)
    assert report['status']=='blocked' and report['unknown_protocol_objects'] is True


def test_corrupt_database_is_unknown_without_disclosing_contents(tmp_path):
    path=tmp_path/'state.db';path.write_bytes(b'private-synthetic-corrupt-contents')
    report=legacy_execution_probe(path);assert_contract(report)
    assert report['status']=='unknown' and 'private-synthetic' not in json.dumps(report)


def test_exclusive_database_lock_does_not_become_empty(tmp_path):
    path=tmp_path/'state.db';all_schemas(path)
    with sqlite3.connect(path) as writer:
        writer.execute('BEGIN EXCLUSIVE')
        report=legacy_execution_probe(path)
        assert report['status']=='unknown'
        writer.rollback()


def test_wal_commit_is_visible_without_checkpoint_or_immutable_mode(tmp_path):
    path=tmp_path/'state.db';all_schemas(path)
    with closing(sqlite3.connect(path)) as writer:
        assert writer.execute('PRAGMA journal_mode=WAL').fetchone()[0]=='wal'
        writer.execute('PRAGMA wal_autocheckpoint=0')
        writer.execute('INSERT INTO agent_run_cancellations VALUES(?,?,?,?)',('run-synthetic','private-synthetic','chat-synthetic','now'))
        writer.commit();before=path.read_bytes();wal=Path(str(path)+'-wal').read_bytes()
        report=legacy_execution_probe(path)
        assert report['status']=='blocked' and report['protocol_data']['run_cancellations']=='present'
        assert path.read_bytes()==before and Path(str(path)+'-wal').read_bytes()==wal


def test_concurrent_commit_proves_snapshot_is_not_a_start_permit(tmp_path,monkeypatch):
    path=tmp_path/'state.db';all_schemas(path)
    with sqlite3.connect(path) as setup:setup.execute('PRAGMA journal_mode=WAL')
    reached=Event();committed=Event();errors=[];original=sqlite3.connect
    def connect(*args,**kwargs):
        conn=original(*args,**kwargs)
        if kwargs.get('uri'):
            def trace(sql):
                if sql=='SELECT 1 FROM "agent_runs" LIMIT 1':
                    reached.set();assert committed.wait(5)
            conn.set_trace_callback(trace)
        return conn
    monkeypatch.setattr(sqlite3,'connect',connect)
    def writer():
        try:
            assert reached.wait(5)
            with original(path) as conn:
                conn.execute('INSERT INTO agent_run_cancellations VALUES(?,?,?,?)',('run-synthetic','private-synthetic','chat-synthetic','now'))
                conn.commit()
        except BaseException as error:errors.append(error)
        finally:committed.set()
    thread=Thread(target=writer);thread.start()
    try:report=legacy_execution_probe(path)
    finally:committed.set();thread.join(6)
    assert not errors and not thread.is_alive()
    assert report['status']=='no_recorded_protocol_data' and report['legacy_start_authorized'] is False
    assert legacy_execution_probe(path)['status']=='blocked'


def test_real_run_cancel_ack_and_terminal_command_remain_blockers(tmp_path,monkeypatch):
    from agent.routing.demand import DialogueStateStore
    from agent.run_journal import RunJournal
    from agent.run_cancellation import request_run_cancel
    import agent.commands as commands
    monkeypatch.setattr(commands,'OWNER_EPOCH','synthetic-loop45-owner')
    store=DialogueStateStore(tmp_path/'state.db');journal=RunJournal(store,owner_epoch='synthetic-loop45-owner')
    journal.start('run-stop','private-synthetic-owner','chat-synthetic')
    assert request_run_cancel(store.path,'private-synthetic-owner','chat-synthetic','run-stop')['request_status']=='requested'
    journal.finish('run-stop','private-synthetic-owner','chat-synthetic',status='cancelled',budget={},error_code='CANCELLED')
    assert request_run_cancel(store.path,'private-synthetic-owner','chat-synthetic','run-stop')['request_status']=='acknowledged'
    ledger=commands.CommandLedger(store);row,won=ledger.claim('private-synthetic-owner','a'*32,'b'*64);assert won
    claim=commands.Claim(ledger,'private-synthetic-owner','a'*32,row['claim_token'])
    journal.start('run-done','private-synthetic-owner','chat-synthetic');ledger.bind(claim,'run-done','chat-synthetic')
    journal.finish('run-done','private-synthetic-owner','chat-synthetic',status='done',budget={})
    assert ledger.complete(claim,'c'*64)=='done'
    code,report=cli(ROOT/'scripts/check_execution_downgrade.py',store.path)
    assert code==2 and report['status']=='blocked'
    assert report['protocol_data']['run_cancellations']==report['protocol_data']['commands']=='present'


def test_real_admission_cancel_ack_is_still_a_blocker(tmp_path):
    from agent.routing.demand import DialogueStateStore
    from server.job_receipts import JobReceiptStore
    from agent.job_cancellation import request_admission_cancel
    receipts=JobReceiptStore(DialogueStateStore(tmp_path/'state.db'),owner_epoch='synthetic-loop45-owner')
    receipts.accept('private-synthetic-owner','b'*32,{'command_id':'a'*32,'command_fingerprint':'c'*64})
    assert request_admission_cancel(receipts.store.path,'private-synthetic-owner','a'*32,'b'*32)['request_status']=='requested'
    receipts.finish('private-synthetic-owner','b'*32,'cancelled')
    assert request_admission_cancel(receipts.store.path,'private-synthetic-owner','a'*32,'b'*32)['request_status']=='acknowledged'
    code,report=cli(ROOT/'scripts/check_execution_downgrade.py',receipts.store.path)
    assert code==2 and report['protocol_data']['job_cancellations']=='present'


@pytest.mark.parametrize('kind,expected',[('missing',2),('empty',0),('populated',2)])
def test_minimal_release_candidate_cli_has_no_new_runtime_dependencies(tmp_path,kind,expected):
    candidate=Path(os.environ['LOOP45_MINIMAL_CANDIDATE'])
    path=tmp_path/'state.db'
    if kind!='missing':
        all_schemas(path)
        if kind=='populated':sample_row(path,'agent_commands')
    code,report=cli(candidate/'scripts/check_execution_downgrade.py',path)
    assert code==expected
    assert report['status']=={'missing':'unknown','empty':'no_recorded_protocol_data','populated':'blocked'}[kind]


def test_uppercase_sqlite_cancel_table_cannot_hide_persisted_intent(tmp_path):
    path=tmp_path/'state.db'
    with sqlite3.connect(path) as conn:
        conn.execute('CREATE TABLE AGENT_RUN_CANCELLATIONS(run_id TEXT,user_id TEXT,conversation_id TEXT,requested_at TEXT)')
        conn.execute('INSERT INTO AGENT_RUN_CANCELLATIONS VALUES(?,?,?,?)',('run-synthetic','private-synthetic','chat-synthetic','now'))
    report=legacy_execution_probe(path)
    assert report['status']=='blocked' and report['protocol_data']['run_cancellations']=='present'


def test_uppercase_future_protocol_is_unknown_not_ignored(tmp_path):
    path=tmp_path/'state.db'
    with sqlite3.connect(path) as conn:conn.execute('CREATE TABLE AGENT_PRIVATE_SYNTHETIC_FUTURE(secret TEXT)')
    report=legacy_execution_probe(path)
    assert report['status']=='unknown' and report['unknown_protocol_objects'] is True


def test_uppercase_malformed_protocol_is_unknown_not_absent(tmp_path):
    path=tmp_path/'state.db'
    with sqlite3.connect(path) as conn:conn.execute('CREATE TABLE AGENT_COMMANDS(command_id TEXT)')
    report=legacy_execution_probe(path)
    assert report['status']=='unknown' and report['protocol_data']['commands']=='unknown'
