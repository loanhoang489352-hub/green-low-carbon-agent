"""Second-transaction recovery must use current bindings, not an earlier row."""
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time

import pytest

import agent.commands as commands
from agent.commands import CommandLedger, fingerprint, read_command_status
from agent.routing.demand import DialogueStateStore
from agent.run_journal import RunJournal

ROOT=Path(__file__).resolve().parents[1]
KEY='a'*32
DIGEST=fingerprint({'synthetic':True})


@pytest.fixture
def binding_owner(tmp_path,monkeypatch):
    monkeypatch.setattr(tempfile,'tempdir',str(tmp_path))
    processes=[]
    @contextmanager
    def start(status='running',*,complete_receipt=False,remain_alive=False,window_update=None):
        directory=tmp_path/str(len(processes));directory.mkdir()
        path,ready=directory/'state.db',directory/'ready'
        code='''from pathlib import Path
import sys
from agent.commands import CommandLedger,Claim,fingerprint
from agent.run_journal import RunJournal
from agent.routing.demand import DialogueStateStore
store=DialogueStateStore(sys.argv[1]);ledger=CommandLedger(store)
row,_=ledger.claim('synthetic-a','a'*32,fingerprint({'synthetic':True}))
claim=Claim(ledger,'synthetic-a','a'*32,row['claim_token'])
Path(sys.argv[2]).write_text('ready')
sys.stdin.readline()
journal=RunJournal(store);journal.start('bound-run','synthetic-a','synthetic-chat')
ledger.bind(claim,'bound-run','synthetic-chat')
journal.step('bound-run','synthetic-a','synthetic-chat',{'id':0,'step':'tool','status':'done'})
digest=None
if sys.argv[3] in ('done','partial'):
 from memory.short_term import ShortTermMemory
 marker={'command_id':'a'*32,'claim_token':row['claim_token'],'run_id':'bound-run'}
 payload={'message':'已保存的合成回答','conversation_id':'synthetic-chat','intent':'travel_planning','personalization_info':{},
  'tool_result':{'request_kind':'itinerary','itinerary':{'schema_version':1,'days':[{'day':1,'city':'杭州',
   'places':[{'id':'synthetic-poi','name':'西湖博物馆','lng':120.15,'lat':30.24,'source':'synthetic'}],'legs':[]}]}}}
 digest=fingerprint(payload)
 artifact={'schema_version':1,**marker,'payload':payload,'payload_sha256':digest}
 memory=ShortTermMemory(Path(sys.argv[1]).parent/'short.db')
 assert memory.add_messages('synthetic-chat',[{'role':'assistant','content':payload['message'],
  'metadata':{'command_marker':marker,'command_result':artifact}}],user_id='synthetic-a')
if sys.argv[3]!='running':journal.finish('bound-run','synthetic-a','synthetic-chat',status=sys.argv[3],budget={})
if sys.argv[4]=='1':ledger.complete(claim,digest)
if sys.argv[5]=='1':
 Path(sys.argv[2]+'-bound').write_text('bound')
 sys.stdin.readline()
'''
        env=dict(os.environ,PYTHONPATH=str(ROOT/'src'),TMP=str(tmp_path),TEMP=str(tmp_path))
        process=subprocess.Popen([sys.executable,'-c',code,str(path),str(ready),status,str(int(complete_receipt)),str(int(remain_alive))],
            env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        processes.append(process)
        deadline=time.monotonic()+10
        while not ready.exists() and process.poll() is None and time.monotonic()<deadline:time.sleep(.01)
        assert ready.exists(),process.communicate(timeout=2)
        monkeypatch.setattr(commands,'command_read_paths',lambda:(path,directory/'short.db'))
        ledger=CommandLedger(DialogueStateStore(path));original=ledger._recover_claim
        first=[]
        def recover(record):
            first.append(dict(record));assert record['run_id'] is None and record['status']=='claimed'
            process.stdin.write('bind now\n');process.stdin.flush()
            if remain_alive:
                bound=Path(str(ready)+'-bound');deadline=time.monotonic()+10
                while not bound.exists() and process.poll() is None and time.monotonic()<deadline:time.sleep(.01)
                assert bound.exists()
            else:
                out,err=process.communicate(timeout=15);assert process.returncode==0,err
            if window_update is not None:
                window_update(path,record)
            return original(record)
        monkeypatch.setattr(ledger,'_recover_claim',recover)
        try:yield ledger,path,first
        finally:
            if process.poll() is None:process.terminate();process.communicate(timeout=5)
    yield start
    for process in processes:
        if process.poll() is None:process.terminate();process.communicate(timeout=5)


def test_binding_during_recovery_is_archived_atomically_after_real_owner_exit(binding_owner):
    with binding_owner() as (ledger,path,first):
        record,won=ledger.claim('synthetic-a',KEY,DIGEST)
        run=RunJournal(DialogueStateStore(path)).get('synthetic-a','synthetic-chat','bound-run')
        assert record['status']==run['status']=='interrupted'
        assert run['error_code']==record['error_code']=='OWNER_EXITED'
        assert record['claim_token']==first[0]['claim_token'] and won is False
        assert read_command_status('synthetic-a',KEY)['status']=='interrupted'


def test_completed_bound_artifact_is_not_destroyed_by_stale_unbound_snapshot(binding_owner):
    with binding_owner('done') as (ledger,path,first):
        record,won=ledger.claim('synthetic-a',KEY,DIGEST)
        result=read_command_status('synthetic-a',KEY)
        assert result['status']=='done' and result['receipt_pending'] is True
        assert result['result']['message']=='已保存的合成回答'
        assert result['result']['tool_result']['itinerary']['days'][0]['places'][0]['id']=='synthetic-poi'
        assert record['status']=='claimed' and won is False


@pytest.mark.parametrize('status',['done','partial'])
@pytest.mark.parametrize('complete_receipt',[False,True])
def test_current_terminal_run_and_response_marker_are_authoritative(binding_owner,status,complete_receipt):
    with binding_owner(status,complete_receipt=complete_receipt) as (ledger,path,first):
        record,won=ledger.claim('synthetic-a',KEY,DIGEST)
        value=read_command_status('synthetic-a',KEY)
        assert won is False and record['status']==(status if complete_receipt else 'claimed')
        assert value['status']==status and value['receipt_pending'] is not complete_receipt
        assert value['result']['message']=='已保存的合成回答'
        assert record['run_id']=='bound-run' and first[0]['run_id'] is None
        with sqlite3.connect(path) as conn:
            assert conn.execute('SELECT COUNT(*) FROM agent_runs').fetchone()[0]==1
            assert conn.execute('SELECT COUNT(*) FROM agent_commands').fetchone()[0]==1
        # Ordinary verified completion receipt remains possible without a new turn.
        claim=commands.Claim(ledger,'synthetic-a',KEY,record['claim_token'])
        from memory.short_term import ShortTermMemory
        memory=ShortTermMemory(path.parent/'short.db')
        artifact=memory.read_command_result('synthetic-chat','synthetic-a',{
            'command_id':KEY,'claim_token':record['claim_token'],'run_id':'bound-run'})
        assert ledger.complete(claim,artifact['payload_sha256'])==status
        assert read_command_status('synthetic-a',KEY)['receipt_pending'] is False


def test_still_live_owner_binding_is_never_archived(binding_owner):
    with binding_owner(remain_alive=True) as (ledger,path,first):
        record,won=ledger.claim('synthetic-a',KEY,DIGEST)
        assert won is False and record['status']=='claimed' and record['run_id']=='bound-run'
        assert read_command_status('synthetic-a',KEY)['status']=='pending'
        assert RunJournal(DialogueStateStore(path)).get('synthetic-a','synthetic-chat','bound-run')['status']=='running'


@pytest.mark.parametrize('status',['failed','cancelled','conflicted'])
def test_bound_terminal_failure_is_not_overwritten_by_recovery(binding_owner,status):
    with binding_owner(status) as (ledger,path,first):
        record,won=ledger.claim('synthetic-a',KEY,DIGEST)
        assert record['status']=='claimed' and won is False
        assert read_command_status('synthetic-a',KEY)['status']==status
        assert RunJournal(DialogueStateStore(path)).get('synthetic-a','synthetic-chat','bound-run')['status']==status


@pytest.mark.parametrize('status',['failed','cancelled','conflicted','interrupted'])
def test_command_terminalized_in_window_cannot_be_overwritten(binding_owner,status):
    def terminalize(path,record):
        with sqlite3.connect(path) as conn:conn.execute('UPDATE agent_commands SET status=?',(status,))
    with binding_owner(window_update=terminalize) as (ledger,path,first):
        record,won=ledger.claim('synthetic-a',KEY,DIGEST)
        assert record['status']==status and won is False
        assert RunJournal(DialogueStateStore(path)).get('synthetic-a','synthetic-chat','bound-run')['status']=='running'


@pytest.mark.parametrize('field',['request_hash','claim_token','owner_epoch','deleted'])
def test_changed_claim_identity_is_rejected_in_recovery_transaction(binding_owner,field):
    def change(path,record):
        with sqlite3.connect(path) as conn:
            if field=='deleted':conn.execute('DELETE FROM agent_commands')
            else:conn.execute('UPDATE agent_commands SET '+field+'=?',('f'*64 if field=='request_hash' else 'f'*32,))
    with binding_owner(window_update=change) as (ledger,path,first):
        with pytest.raises(commands.CommandConflict) as error:ledger.claim('synthetic-a',KEY,DIGEST)
        assert 'f'*32 not in str(error.value)
        assert RunJournal(DialogueStateStore(path)).get('synthetic-a','synthetic-chat','bound-run')['status']=='running'


def test_previously_interrupted_bound_run_can_archive_its_claim(binding_owner):
    def mark_run(path,record):
        with sqlite3.connect(path) as conn:conn.execute("UPDATE agent_runs SET status='interrupted',error_code='OWNER_EXITED'")
    with binding_owner(window_update=mark_run) as (ledger,path,first):
        record,won=ledger.claim('synthetic-a',KEY,DIGEST)
        assert record['status']=='interrupted' and won is False
        assert read_command_status('synthetic-a',KEY)['status']=='interrupted'
        assert read_command_status('synthetic-a',KEY)['archived'] is True


def test_newly_bound_run_and_claim_rollback_together_on_archival_fault(binding_owner):
    def fail_update(path,record):
        with sqlite3.connect(path) as conn:
            conn.execute("CREATE TRIGGER fail_claim_archive BEFORE UPDATE OF status ON agent_commands WHEN new.status='interrupted' BEGIN SELECT RAISE(ABORT,'synthetic private diagnostic'); END")
    with binding_owner(window_update=fail_update) as (ledger,path,first):
        with pytest.raises(commands.CommandUnavailable) as error:ledger.claim('synthetic-a',KEY,DIGEST)
        assert 'synthetic private' not in str(error.value)
        with sqlite3.connect(path) as conn:
            assert conn.execute('SELECT status FROM agent_runs').fetchone()[0]=='running'
            assert conn.execute('SELECT status FROM agent_commands').fetchone()[0]=='claimed'


def test_parallel_stale_recovery_does_not_duplicate_or_lose_binding(binding_owner):
    def concurrent_recover(path,record):
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(lambda _:CommandLedger(DialogueStateStore(path))._recover_claim(record),range(3)))
    with binding_owner(window_update=concurrent_recover) as (ledger,path,first):
        record,won=ledger.claim('synthetic-a',KEY,DIGEST)
        assert won is False and record['status']=='interrupted'
        assert record['claim_token']==first[0]['claim_token']
        run=RunJournal(DialogueStateStore(path)).get('synthetic-a','synthetic-chat','bound-run')
        assert run['status']=='interrupted' and len(run['steps'])==1


@pytest.mark.parametrize('mismatch',['conversation_id','owner_epoch'])
def test_unrelated_bound_run_is_not_modified(binding_owner,mismatch):
    def change_run(path,record):
        with sqlite3.connect(path) as conn:conn.execute('UPDATE agent_runs SET '+mismatch+'=?',('synthetic-other',))
    with binding_owner(window_update=change_run) as (ledger,path,first):
        record,won=ledger.claim('synthetic-a',KEY,DIGEST)
        assert record['status']=='claimed' and won is False
        with sqlite3.connect(path) as conn:assert conn.execute('SELECT status FROM agent_runs').fetchone()[0]=='running'
