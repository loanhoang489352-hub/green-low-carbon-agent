"""Real same-SQLite atomicity checks; all inputs are synthetic."""
import sqlite3
from copy import deepcopy
import pytest
from agent.commands import CommandLedger, Claim, fingerprint, CommandConflict
from agent.run_journal import RunJournal, OWNER_EPOCH, RunJournalUnavailable
from agent.routing.demand import DialogueStateStore
from agent.routing.state_version import StateConflict
from tests.test_itinerary_map_entry_20261029 import itinerary_chat
from tests.test_experience_chat_entry_20261028 import chat
from tests.test_structured_itinerary_loop6 import proposal, set_generator


@pytest.fixture
def seeded(tmp_path):
    store=DialogueStateStore(tmp_path/'state.db')
    ledger=CommandLedger(store)
    row,won=ledger.claim('synthetic-64','a'*32,fingerprint({'synthetic':64}))
    assert won
    claim=Claim(ledger,row['user_id'],row['command_id'],row['claim_token'])
    journal=RunJournal(store)
    journal.start('run-64','synthetic-64','cid-64')
    ledger.bind(claim,'run-64','cid-64')
    row=ledger.get(claim.user_id,claim.command_id)
    seal={key:row[key] for key in ('user_id','command_id','claim_token','request_hash','owner_epoch','run_id','conversation_id')}
    seal['result_hash']='b'*64
    return store,ledger,journal,claim,seal


def finish(seeded,**kwargs):
    return seeded[2].finish('run-64','synthetic-64','cid-64',status=kwargs.pop('status','done'),budget={},command=kwargs.pop('command',seeded[4]),**kwargs)


def states(seeded):
    with sqlite3.connect(seeded[0].path) as conn:
        return conn.execute('SELECT status FROM agent_runs').fetchone()[0],conn.execute('SELECT status,result_hash FROM agent_commands').fetchone()


@pytest.mark.parametrize('status',['done','partial','waiting_user'])
def test_both_seal_in_same_transaction_and_legacy_complete_replays(seeded,status):
    finish(seeded,status=status)
    assert states(seeded)==(status,(status,'b'*64))
    assert seeded[1].complete(seeded[3],'b'*64)==status


def test_command_write_abort_rolls_back_run_update(seeded):
    with sqlite3.connect(seeded[0].path) as conn:
        conn.execute("CREATE TRIGGER fail_command BEFORE UPDATE ON agent_commands BEGIN SELECT RAISE(ABORT,'synthetic atomic failure'); END")
    with pytest.raises(RunJournalUnavailable):finish(seeded)
    assert states(seeded)==('running',('claimed',None))


@pytest.mark.parametrize('field,value', [('user_id','other'),('command_id','c'*32),('claim_token','d'*32),('request_hash','e'*64),('owner_epoch','f'*32),('run_id','other'),('conversation_id','other'),('result_hash','bad')])
def test_mismatched_seal_fails_closed_without_partial_write(seeded,field,value):
    seal=deepcopy(seeded[4]);seal[field]=value
    with pytest.raises((StateConflict,CommandConflict,ValueError)):finish(seeded,command=seal)
    assert states(seeded)==('running',('claimed',None))


def test_precommit_cancellation_rolls_back_both_rows(seeded):
    from agent.trace import JobCancelled
    def cancel():raise JobCancelled()
    with pytest.raises(JobCancelled):finish(seeded,before_commit=cancel)
    assert states(seeded)==('running',('claimed',None))


def test_precommit_budget_failure_rolls_back_both_rows(seeded):
    from agent.tool_runtime import RuntimeLimit
    def exhausted():raise RuntimeLimit('RUN_DEADLINE','synthetic budget exhausted')
    with pytest.raises(RuntimeLimit):finish(seeded,before_commit=exhausted)
    assert states(seeded)==('running',('claimed',None))


def test_outer_complete_does_not_update_already_atomic_receipt(seeded):
    finish(seeded)
    with sqlite3.connect(seeded[0].path) as conn:
        conn.execute("CREATE TRIGGER forbid_repeat BEFORE UPDATE ON agent_commands BEGIN SELECT RAISE(ABORT,'repeat update'); END")
    assert seeded[1].complete(seeded[3],'b'*64)=='done'
    assert states(seeded)==('done',('done','b'*64))


def test_no_command_run_keeps_original_contract(seeded):
    seeded[2].finish('run-64','synthetic-64','cid-64',status='partial',budget={})
    assert states(seeded)==('partial',('claimed',None))


def test_atomic_finish_cannot_repeat_or_rewrite_terminal(seeded):
    finish(seeded)
    with pytest.raises(StateConflict):finish(seeded,status='partial')
    assert states(seeded)==('done',('done','b'*64))


def test_real_chat_lost_post_run_hook_has_no_done_claimed_window(itinerary_chat,monkeypatch):
    agent,_,_,_=itinerary_chat
    set_generator(agent,lambda text:proposal(names=('西湖博物馆','断桥')))
    def lost(*args,**kwargs):raise RuntimeError('synthetic process interruption after Run exit')
    monkeypatch.setattr(CommandLedger,'complete',lost)
    with pytest.raises(RuntimeError,match='synthetic process'):
        agent.chat_enhanced('synthetic-a','杭州一日游',start_new=True,command_id='6'*32)
    with sqlite3.connect(agent._dialogue_store.path) as conn:
        run=conn.execute('SELECT status FROM agent_runs').fetchone()[0]
        command,digest=conn.execute('SELECT status,result_hash FROM agent_commands').fetchone()
    assert run in ('done','partial') and command==run and digest


def test_missing_staged_claim_cannot_publish_success(seeded):
    from agent.commands import _current_command,current_command_completion,CommandUnavailable
    from agent.run_context import RunContext
    context=RunContext('synthetic-64','cid-64');context.journal=seeded[2]
    token=_current_command.set(seeded[3])
    try:
        with pytest.raises(CommandUnavailable):current_command_completion(context)
    finally:_current_command.reset(token)
    assert states(seeded)==('running',('claimed',None))


def test_durable_cancellation_prevents_atomic_success(seeded):
    from agent.trace import JobCancelled
    with sqlite3.connect(seeded[0].path) as conn:
        conn.execute("INSERT INTO agent_run_cancellations(run_id,user_id,conversation_id) VALUES(?,?,?)",
                     ('run-64','synthetic-64','cid-64'))
    with pytest.raises(JobCancelled):finish(seeded)
    assert states(seeded)==('running',('claimed',None))
