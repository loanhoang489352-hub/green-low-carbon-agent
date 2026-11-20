"""Owned process exit proofs and durable fences over isolated SQLite."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import sqlite3
import time
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor

import pytest

from agent.commands import read_command_status
from agent.routing.demand import DialogueStateStore
from agent.run_journal import RunJournal

ROOT=Path(__file__).resolve().parents[1]
KEY='a'*32


@pytest.fixture
def exited_owner(tmp_path,monkeypatch):
    monkeypatch.setattr(tempfile,'tempdir',str(tmp_path))
    path=tmp_path/'state.db'
    code='''import json,os,sys
from agent.commands import CommandLedger,Claim,fingerprint
from agent.routing.demand import DialogueStateStore
from agent.run_journal import RunJournal
store=DialogueStateStore(sys.argv[1]);ledger=CommandLedger(store)
row,won=ledger.claim('synthetic-a','a'*32,fingerprint({'synthetic':True}))
journal=RunJournal(store);journal.start('old-run','synthetic-a','synthetic-chat')
ledger.bind(Claim(ledger,'synthetic-a','a'*32,row['claim_token']),'old-run','synthetic-chat')
journal.step('old-run','synthetic-a','synthetic-chat',{'id':0,'step':'tool','status':'done'})
print('ready',flush=True)
'''
    env=dict(os.environ,PYTHONPATH=str(ROOT/'src'),TMP=str(tmp_path),TEMP=str(tmp_path))
    result=subprocess.run([sys.executable,'-c',code,str(path)],env=env,capture_output=True,text=True,timeout=15)
    assert result.returncode==0,result.stderr
    assert result.stdout.strip()=='ready'
    import agent.commands as commands
    monkeypatch.setattr(commands,'command_read_paths',lambda:(path,tmp_path/'absent-stm.db'))
    return path


def test_exited_command_owner_is_read_as_interrupted_without_replaying(exited_owner):
    value=read_command_status('synthetic-a',KEY)
    assert value['status']=='interrupted'
    assert value['interruption']['last_saved_stage']=='tool'
    assert value['interruption']['saved_steps']==1
    assert 'result' not in value


def test_new_run_archives_proven_exit_but_preserves_saved_steps(exited_owner):
    journal=RunJournal(DialogueStateStore(exited_owner))
    journal.start('new-run','synthetic-a','synthetic-chat')
    old=journal.get('synthetic-a','synthetic-chat','old-run')
    assert old['status']=='interrupted' and old['error_code']=='OWNER_EXITED'
    assert old['steps'][0]['status']=='done'


@pytest.fixture
def owner_process(tmp_path,monkeypatch):
    monkeypatch.setattr(tempfile,'tempdir',str(tmp_path))
    processes=[]
    @contextmanager
    def start(*,bound=True,runs=1,wait=False):
        directory=tmp_path/str(len(processes));directory.mkdir()
        path=directory/'state.db';ready=directory/'ready'
        code='''import json,sys
from pathlib import Path
from agent.commands import CommandLedger,Claim,fingerprint
from agent.routing.demand import DialogueStateStore
from agent.run_journal import RunJournal
store=DialogueStateStore(sys.argv[1]);ledger=CommandLedger(store)
row,won=ledger.claim('synthetic-a','a'*32,fingerprint({'synthetic':True}))
if sys.argv[3]=='1':
 journal=RunJournal(store)
 for i in range(int(sys.argv[4])):
  name='old-run' if i==0 else 'run-'+str(i).zfill(3)
  journal.start(name,'synthetic-a','synthetic-chat')
  journal.step(name,'synthetic-a','synthetic-chat',{'id':0,'step':'tool','status':'done'})
 ledger.bind(Claim(ledger,'synthetic-a','a'*32,row['claim_token']),'old-run','synthetic-chat')
Path(sys.argv[2]).write_text('ready')
if sys.argv[5]=='1':sys.stdin.readline()
'''
        env=dict(os.environ,PYTHONPATH=str(ROOT/'src'),TMP=str(tmp_path),TEMP=str(tmp_path))
        process=subprocess.Popen([sys.executable,'-c',code,str(path),str(ready),str(int(bound)),str(runs),str(int(wait))],
                                 env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        processes.append(process)
        deadline=time.monotonic()+10
        while not ready.exists() and process.poll() is None and time.monotonic()<deadline:time.sleep(.01)
        assert ready.exists(),process.communicate(timeout=2)
        if not wait:
            out,err=process.communicate(timeout=5);assert process.returncode==0,err
        try:yield path,process
        finally:
            if process.poll() is None:
                process.terminate();process.communicate(timeout=5)
    yield start
    for process in processes:
        if process.poll() is None:
            process.terminate();process.communicate(timeout=5)


def point_reads(monkeypatch,path):
    import agent.commands as commands
    monkeypatch.setattr(commands,'command_read_paths',lambda:(path,path.parent/'absent-stm.db'))


def test_live_other_process_is_never_interrupted_then_killed_owner_is_detected(owner_process,monkeypatch):
    with owner_process(wait=True) as (path,process):
        point_reads(monkeypatch,path)
        journal=RunJournal(DialogueStateStore(path))
        assert read_command_status('synthetic-a',KEY)['status']=='pending'
        assert journal.reconcile_interrupted('synthetic-a','synthetic-chat')==0
        process.terminate();process.communicate(timeout=5)
        assert read_command_status('synthetic-a',KEY)['status']=='interrupted'
        assert journal.reconcile_interrupted('synthetic-a','synthetic-chat')==1
        assert read_command_status('synthetic-a',KEY)['archived'] is True


@pytest.mark.parametrize('bound',[False,True])
def test_duplicate_claim_archives_exit_without_changing_token_or_request(owner_process,monkeypatch,bound):
    from agent.commands import CommandLedger,fingerprint
    with owner_process(bound=bound) as (path,_):
        point_reads(monkeypatch,path)
        before=CommandLedger(DialogueStateStore(path)).get('synthetic-a',KEY)
        value=read_command_status('synthetic-a',KEY)
        assert value['status']=='interrupted' and value['archived'] is False
        ledger=CommandLedger(DialogueStateStore(path))
        after,won=ledger.claim('synthetic-a',KEY,fingerprint({'synthetic':True}))
        assert won is False and after['status']=='interrupted'
        for field in ('request_hash','claim_token','run_id','conversation_id','owner_epoch'):
            assert after[field]==before[field]
        assert read_command_status('synthetic-a',KEY)['archived'] is True


@pytest.mark.parametrize('fault',['missing_file','bad_header','host','protocol','missing_owner','legacy','permission'])
def test_missing_or_unknown_proof_never_changes_running_state(owner_process,monkeypatch,fault):
    from agent import run_ownership as ownership
    with owner_process() as (path,_):
        with sqlite3.connect(path) as conn:
            epoch=conn.execute('SELECT owner_epoch FROM agent_runs').fetchone()[0]
            key=conn.execute('SELECT lease_key FROM agent_run_owners WHERE owner_epoch=?',(epoch,)).fetchone()[0]
        lease=ownership._directory()/(key+'.lease')
        if fault=='missing_file':lease.unlink()
        elif fault=='bad_header':lease.write_bytes(b'bad synthetic header')
        elif fault in ('host','protocol','missing_owner','legacy'):
            with sqlite3.connect(path) as conn:
                if fault=='host':conn.execute("UPDATE agent_run_owners SET host_key='different-host'")
                elif fault=='protocol':conn.execute('UPDATE agent_run_owners SET protocol_version=2')
                elif fault=='missing_owner':conn.execute('DELETE FROM agent_run_owners')
                else:conn.execute('DROP TABLE agent_run_owners')
        else:
            original=ownership.os.open
            def open_file(name,*a,**kw):
                if Path(name)==lease:raise PermissionError('synthetic permission')
                return original(name,*a,**kw)
            monkeypatch.setattr(ownership.os,'open',open_file)
        point_reads(monkeypatch,path)
        assert read_command_status('synthetic-a',KEY)['status']=='pending'
        journal=RunJournal(DialogueStateStore(path))
        assert journal.reconcile_interrupted('synthetic-a','synthetic-chat')==0
        assert journal.get('synthetic-a','synthetic-chat','old-run')['status']=='running'


def test_readonly_exit_projection_has_no_schema_or_file_writes_or_private_fields(exited_owner,monkeypatch):
    import agent.commands as commands
    from agent import run_ownership as ownership
    paths=list(ownership._directory().glob('*.lease'))
    before={str(p):p.read_bytes() for p in paths}
    original=sqlite3.connect;statements=[]
    writes={sqlite3.SQLITE_CREATE_TABLE,sqlite3.SQLITE_INSERT,sqlite3.SQLITE_UPDATE,sqlite3.SQLITE_DELETE,sqlite3.SQLITE_ALTER_TABLE}
    def connect(*a,**kw):
        conn=original(*a,**kw)
        conn.set_authorizer(lambda action,*rest:sqlite3.SQLITE_DENY if action in writes else sqlite3.SQLITE_OK)
        conn.set_trace_callback(statements.append)
        return conn
    monkeypatch.setattr(commands.sqlite3,'connect',connect)
    value=read_command_status('synthetic-a',KEY)
    assert value['status']=='interrupted' and value['archived'] is False
    assert {str(p):p.read_bytes() for p in paths}==before
    assert not (exited_owner.parent/'absent-stm.db').exists()
    assert not any(s.lstrip().split(' ',1)[0].upper() in ('CREATE','INSERT','UPDATE','DELETE','ALTER') for s in statements)
    assert all(field not in json.dumps(value) for field in ['claim_token','owner_epoch','lease_key','host_key',str(exited_owner)])
    assert read_command_status('synthetic-b',KEY) is None


def test_reconciliation_is_bounded_and_scoped_with_one_lease_for_many_runs(owner_process):
    with owner_process(runs=25) as (path,_):
        journal=RunJournal(DialogueStateStore(path))
        assert journal.reconcile_interrupted('synthetic-b','synthetic-chat')==0
        assert journal.reconcile_interrupted('synthetic-a','other-chat')==0
        assert journal.reconcile_interrupted('synthetic-a','synthetic-chat')==20
        with sqlite3.connect(path) as conn:
            assert conn.execute("SELECT COUNT(*) FROM agent_runs WHERE status='interrupted'").fetchone()[0]==20
            assert conn.execute('SELECT COUNT(*) FROM agent_run_steps').fetchone()[0]==25
        assert journal.reconcile_interrupted('synthetic-a','synthetic-chat')==5
        assert journal.reconcile_interrupted('synthetic-a','synthetic-chat')==0


def test_parallel_recovery_has_single_archive_and_late_state_or_steps_cannot_commit(exited_owner):
    from agent.routing.state_version import StateConflict
    journal=RunJournal(DialogueStateStore(exited_owner))
    with ThreadPoolExecutor(max_workers=3) as pool:
        values=list(pool.map(lambda _:RunJournal(DialogueStateStore(exited_owner)).reconcile_interrupted('synthetic-a','synthetic-chat'),range(3)))
    assert sum(values)==1
    with sqlite3.connect(exited_owner) as conn:
        epoch=conn.execute("SELECT owner_epoch FROM agent_runs WHERE run_id='old-run'").fetchone()[0]
    late=RunJournal(DialogueStateStore(exited_owner),owner_epoch=epoch)
    with pytest.raises(StateConflict):late.step('old-run','synthetic-a','synthetic-chat',{'id':1})
    with pytest.raises(StateConflict):late.finish('old-run','synthetic-a','synthetic-chat',status='done',budget={})
    with sqlite3.connect(exited_owner) as conn:
        with pytest.raises(StateConflict):
            late.record_state_commit(conn,path=exited_owner,run_id='old-run',user_id='synthetic-a',conversation_id='synthetic-chat',revision=1,guarded=True)
    assert journal.get('synthetic-a','synthetic-chat','old-run')['status']=='interrupted'


@pytest.mark.parametrize('pathway',['run','command'])
def test_archive_failure_rolls_back_run_and_command_together(exited_owner,pathway):
    from agent.commands import CommandLedger,CommandUnavailable,fingerprint
    from agent.run_journal import RunJournalUnavailable
    with sqlite3.connect(exited_owner) as conn:
        conn.execute("CREATE TRIGGER fail_archive BEFORE UPDATE OF status ON agent_commands WHEN new.status='interrupted' BEGIN SELECT RAISE(ABORT,'synthetic transaction failure'); END")
    if pathway=='run':
        with pytest.raises(RunJournalUnavailable):
            RunJournal(DialogueStateStore(exited_owner)).reconcile_interrupted('synthetic-a','synthetic-chat')
    else:
        with pytest.raises(CommandUnavailable):
            CommandLedger(DialogueStateStore(exited_owner)).claim('synthetic-a',KEY,fingerprint({'synthetic':True}))
    with sqlite3.connect(exited_owner) as conn:
        assert conn.execute('SELECT status FROM agent_runs').fetchone()[0]=='running'
        assert conn.execute('SELECT status FROM agent_commands').fetchone()[0]=='claimed'
        assert conn.execute('SELECT COUNT(*) FROM agent_run_steps').fetchone()[0]==1


@pytest.mark.parametrize('limit',[0,101,True,'20'])
def test_invalid_recovery_limits_do_not_change_state(exited_owner,limit):
    with pytest.raises(ValueError):
        RunJournal(DialogueStateStore(exited_owner)).reconcile_interrupted('synthetic-a','synthetic-chat',limit=limit)
    assert RunJournal(DialogueStateStore(exited_owner)).get('synthetic-a','synthetic-chat','old-run')['status']=='running'


@pytest.mark.parametrize('status',['done','partial','failed','cancelled','conflicted'])
def test_existing_terminal_runs_are_not_reclassified_after_process_exit(exited_owner,status):
    with sqlite3.connect(exited_owner) as conn:
        conn.execute('UPDATE agent_runs SET status=?',(status,))
    journal=RunJournal(DialogueStateStore(exited_owner))
    assert journal.reconcile_interrupted('synthetic-a','synthetic-chat')==0
    assert read_command_status('synthetic-a',KEY)['status']!='interrupted'
    assert journal.get('synthetic-a','synthetic-chat','old-run')['status']==status


def test_wrong_fingerprint_does_not_archive_or_reclaim_dead_command(exited_owner):
    from agent.commands import CommandLedger,CommandConflict,fingerprint
    ledger=CommandLedger(DialogueStateStore(exited_owner));before=ledger.get('synthetic-a',KEY)
    with pytest.raises(CommandConflict):ledger.claim('synthetic-a',KEY,fingerprint({'different':True}))
    assert ledger.get('synthetic-a',KEY)==before


def test_lease_failure_blocks_run_and_command_admission(tmp_path,monkeypatch):
    from agent import run_ownership as ownership
    from agent.commands import CommandLedger,CommandUnavailable,fingerprint
    from agent.run_journal import RunJournalUnavailable
    def unavailable(*args,**kwargs):raise PermissionError('synthetic private path')
    monkeypatch.setattr(ownership,'register_owner',unavailable)
    store=DialogueStateStore(tmp_path/'state.db')
    with pytest.raises(RunJournalUnavailable) as error:RunJournal(store).start('r','synthetic-a','c')
    assert 'synthetic private' not in str(error.value)
    with pytest.raises(CommandUnavailable):CommandLedger(store).claim('synthetic-a',KEY,fingerprint({}))
    with sqlite3.connect(store.path) as conn:
        assert conn.execute('SELECT COUNT(*) FROM agent_runs').fetchone()[0]==0
        assert conn.execute('SELECT COUNT(*) FROM agent_commands').fetchone()[0]==0


def test_lease_fd_is_non_inheritable_and_shared_across_stores(tmp_path,monkeypatch):
    from agent import run_ownership as ownership
    from agent.run_journal import OWNER_EPOCH
    monkeypatch.setattr(tempfile,'tempdir',str(tmp_path))
    first=RunJournal(DialogueStateStore(tmp_path/'first.db'));first.start('r1','synthetic-a','c')
    key=ownership._identity(OWNER_EPOCH)
    cache_key=(str(ownership._directory().absolute()),key)
    fd=ownership._leases[cache_key]
    assert os.get_inheritable(fd) is False
    second=RunJournal(DialogueStateStore(tmp_path/'second.db'));second.start('r2','synthetic-a','c')
    assert ownership._leases[cache_key]==fd
    assert len(list(ownership._directory().glob('*.lease')))==1


def test_public_progress_omits_private_labels_and_caps_queries(exited_owner):
    with sqlite3.connect(exited_owner) as conn:
        conn.execute("UPDATE agent_run_steps SET category='synthetic-private-label'")
        conn.executemany('INSERT INTO agent_state_commits(run_id,state_revision,guarded) VALUES(?,?,1)',
                         [('old-run',i) for i in range(1100)])
    value=read_command_status('synthetic-a',KEY)
    assert value['interruption']['last_saved_stage'] is None
    assert value['interruption']['state_commits']==value['interruption']['progress_query_limit']==1024
    assert 'synthetic-private' not in json.dumps(value)


def test_recovery_preserves_committed_task_and_receipts(exited_owner):
    store=DialogueStateStore(exited_owner)
    store.save('synthetic-a','synthetic-chat',{'synthetic_goal':'existing committed task'})
    before=store.load_for_update('synthetic-a','synthetic-chat')
    with sqlite3.connect(exited_owner) as conn:
        conn.execute("INSERT INTO agent_state_commits(run_id,state_revision,guarded) VALUES('old-run',?,1)",(before.revision,))
    journal=RunJournal(store)
    assert journal.reconcile_interrupted('synthetic-a','synthetic-chat')==1
    after=store.load_for_update('synthetic-a','synthetic-chat')
    assert after==before and after.revision==before.revision
    assert journal.get('synthetic-a','synthetic-chat','old-run')['state_commits']==[{'state_revision':before.revision,'guarded':1}]


def test_completed_artifact_is_still_readable_after_its_registered_owner_exits(exited_owner,tmp_path,monkeypatch):
    from agent.commands import CommandLedger,canonical,fingerprint
    from memory.short_term import ShortTermMemory
    store=DialogueStateStore(exited_owner)
    with sqlite3.connect(exited_owner) as conn:
        row=conn.execute('SELECT command_id,claim_token,run_id FROM agent_commands').fetchone()
    marker=dict(zip(('command_id','claim_token','run_id'),row))
    payload={'message':'已保存的合成回答','conversation_id':'synthetic-chat','intent':'travel_planning',
             'personalization_info':{},'tool_result':{'request_kind':'itinerary','itinerary':{'days':[]}}}
    value={'schema_version':1,**marker,'payload':payload,'payload_sha256':fingerprint(payload)}
    memory=ShortTermMemory(tmp_path/'completed-stm.db')
    memory.add_messages('synthetic-chat',[{'role':'assistant','content':payload['message'],
        'metadata':{'command_marker':marker,'command_result':value}}],user_id='synthetic-a')
    with sqlite3.connect(exited_owner) as conn:
        conn.execute("UPDATE agent_runs SET status='done'")
        conn.execute("UPDATE agent_commands SET status='done',result_hash=?",(fingerprint(payload),))
    import agent.commands as commands
    monkeypatch.setattr(commands,'command_read_paths',lambda:(exited_owner,memory.db_path))
    result=read_command_status('synthetic-a',KEY)
    assert result['status']=='done' and result['result']['message']==payload['message']
    assert 'interruption' not in result
    before=CommandLedger(store).get('synthetic-a',KEY)
    record,won=CommandLedger(store).claim('synthetic-a',KEY,fingerprint({'synthetic':True}))
    assert won is False and record==before


def test_same_process_lease_prevents_false_exit_on_read_and_recovery(tmp_path,monkeypatch):
    from agent.commands import CommandLedger,Claim,fingerprint
    from agent import run_ownership as ownership
    monkeypatch.setattr(tempfile,'tempdir',str(tmp_path))
    store=DialogueStateStore(tmp_path/'same.db');ledger=CommandLedger(store)
    row,_=ledger.claim('synthetic-a',KEY,fingerprint({}))
    journal=RunJournal(store);journal.start('r','synthetic-a','c')
    ledger.bind(Claim(ledger,'synthetic-a',KEY,row['claim_token']),'r','c')
    point_reads(monkeypatch,store.path)
    assert read_command_status('synthetic-a',KEY)['status']=='pending'
    other=RunJournal(store,owner_epoch='b'*32)
    assert other.reconcile_interrupted('synthetic-a','c')==0
    assert journal.get('synthetic-a','c','r')['status']=='running'


@pytest.mark.parametrize('mode',['file_removed','file_replaced','capacity','existing_epoch'])
def test_unavailable_lease_registration_never_silently_downgrades(tmp_path,monkeypatch,mode):
    from agent import run_ownership as ownership
    from agent.run_journal import OWNER_EPOCH,RunJournalUnavailable
    monkeypatch.setattr(tempfile,'tempdir',str(tmp_path))
    store=DialogueStateStore(tmp_path/'state.db');journal=RunJournal(store)
    if mode in ('file_removed','file_replaced'):
        journal.start('first','synthetic-a','c')
        path=ownership._directory()/(ownership._identity(OWNER_EPOCH)+'.lease')
        # Windows correctly prevents deletion of a locked open file; emulate lost path lookup.
        original=Path.lstat
        def lstat(p,*args,**kwargs):
            if p==path:
                if mode=='file_removed':raise FileNotFoundError('synthetic cleared lease')
                s=original(p,*args,**kwargs)
                return os.stat_result((s.st_mode,s.st_ino+1,s.st_dev,s.st_nlink,s.st_uid,s.st_gid,s.st_size,s.st_atime,s.st_mtime,s.st_ctime))
            return original(p,*args,**kwargs)
        monkeypatch.setattr(Path,'lstat',lstat)
    elif mode=='capacity':monkeypatch.setattr(ownership,'_MAX_LEASES',0)
    else:
        directory=ownership._directory();directory.mkdir()
        (directory/(ownership._identity(OWNER_EPOCH)+'.lease')).write_bytes(b'synthetic existing')
    with pytest.raises(RunJournalUnavailable):journal.start('rejected','synthetic-a','c')
    with sqlite3.connect(store.path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM agent_runs WHERE run_id='rejected'").fetchone()[0]==0


def test_authenticated_route_returns_only_owned_interruption_without_loading_agent(exited_owner):
    from server.router import RouterRegistry
    from server.routers.chat import register_chat_routes
    class Handler:
        current_user={'user_id':'synthetic-a'}
        path='/api/chat/commands/'+KEY
        @property
        def agent(self):pytest.fail('read initialized agent')
        def send_json(self,value,**kwargs):self.value=value
    registry=RouterRegistry();register_chat_routes(registry)
    handler=Handler();route=registry.find('GET',handler.path)
    route.handler(handler)
    assert handler.value['status']=='interrupted'
