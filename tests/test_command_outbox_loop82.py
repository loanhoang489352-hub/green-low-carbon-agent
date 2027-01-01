"""Crash-safe STM-to-command receipt delivery using isolated synthetic SQLite files."""
import hashlib
import json
import sqlite3
from types import SimpleNamespace

import pytest

from agent import commands
from agent.commands import Claim, CommandLedger, fingerprint
from agent.routing.demand import DialogueStateStore
from agent.run_journal import RunJournal
from memory.short_term import ShortTermMemory


USER = "synthetic-loop82"
CID = "synthetic-conversation-loop82"
RID = "synthetic-run-loop82"
KEY = "9" * 32
REQUEST = fingerprint({"synthetic": "loop82"})


def make_event(row, digest):
    event = {"schema_version": 1, "user_id": row["user_id"],
             "command_id": row["command_id"], "claim_token": row["claim_token"],
             "request_hash": row["request_hash"], "owner_epoch": row["owner_epoch"],
             "run_id": row["run_id"], "conversation_id": row["conversation_id"],
             "result_hash": digest}
    identity = {key: value for key, value in event.items() if key != "schema_version"}
    event["event_id"] = hashlib.sha256(json.dumps(
        identity, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        allow_nan=False).encode("utf-8")).hexdigest()
    return event


@pytest.fixture
def case(tmp_path):
    store = DialogueStateStore(tmp_path / "state.sqlite")
    ledger = CommandLedger(store)
    record, won = ledger.claim(USER, KEY, REQUEST)
    assert won
    claim = Claim(ledger, USER, KEY, record["claim_token"])
    journal = RunJournal(store)
    journal.start(RID, USER, CID)
    ledger.bind(claim, RID, CID)
    memory = ShortTermMemory(str(tmp_path / "short.sqlite"))
    record = ledger.get(USER, KEY)
    payload = {"message": "合成的已保存答案", "conversation_id": CID,
               "intent": "KNOWLEDGE_QUERY", "personalization_info": {}}
    digest = fingerprint(payload)
    marker = {"command_id": KEY, "claim_token": claim.token, "run_id": RID}
    artifact = {"schema_version": 1, **marker, "payload": payload, "payload_sha256": digest}
    event = make_event(record, digest)
    assert memory.add_messages(CID, [{
        "role": "assistant", "content": payload["message"],
        "metadata": {"command_marker": marker, "command_result": artifact,
                     "command_outbox": event},
    }], user_id=USER)
    journal.finish(RID, USER, CID, status="done", budget={}, command=None)
    return SimpleNamespace(store=store, ledger=ledger, claim=claim,
                           memory=ShortTermMemory(str(memory.db_path)),
                           payload=payload, event=event, digest=digest)


def outbox_row(case):
    with sqlite3.connect(case.memory.db_path) as conn:
        conn.row_factory = sqlite3.Row
        return dict(conn.execute("SELECT * FROM agent_command_outbox WHERE event_id=?",
                                 (case.event["event_id"],)).fetchone())


def test_outbox_commits_atomically_and_is_not_exposed_in_archive(case):
    archived = case.memory.get_archived_history(CID, user_id=USER)
    assert "command_outbox" not in archived[-1]["metadata"]
    row = outbox_row(case)
    assert row["status"] == "pending"
    assert row["result_hash"] == case.digest
    assert row["owner_epoch"] == case.event["owner_epoch"]
    assert case.memory.list_pending_command_outbox(USER) == [
        {key: row[key] for key in ("event_id", "user_id", "command_id", "claim_token",
            "request_hash", "owner_epoch", "run_id", "conversation_id", "result_hash", "status")}
    ]


def test_reconciler_completes_saved_run_without_reexecuting(case):
    changed = commands._reconcile_pending_command_outbox(
        SimpleNamespace(short_term_memory=case.memory), case.ledger, USER)
    assert changed == 1
    assert case.ledger.get(USER, KEY)["status"] == "done"
    assert outbox_row(case)["status"] == "delivered"
    assert case.memory.list_pending_command_outbox(USER) == []


def test_crash_after_command_commit_before_outbox_ack_is_idempotent(case, monkeypatch):
    original = case.memory.mark_command_outbox
    monkeypatch.setattr(case.memory, "mark_command_outbox", lambda *args, **kwargs: False)
    changed = commands._reconcile_pending_command_outbox(
        SimpleNamespace(short_term_memory=case.memory), case.ledger, USER)
    assert changed == 0
    assert case.ledger.get(USER, KEY)["status"] == "done"
    assert outbox_row(case)["status"] == "pending"
    monkeypatch.setattr(case.memory, "mark_command_outbox", original)
    assert commands._reconcile_pending_command_outbox(
        SimpleNamespace(short_term_memory=case.memory), case.ledger, USER) == 1
    assert outbox_row(case)["status"] == "delivered"


def test_digest_conflict_blocks_without_changing_command_or_archive(case):
    archive_before = case.memory.get_archived_history(CID, user_id=USER)
    with sqlite3.connect(case.memory.db_path) as conn:
        conn.execute("UPDATE agent_command_outbox SET result_hash=? WHERE event_id=?",
                     ("f" * 64, case.event["event_id"]))
    changed = commands._reconcile_pending_command_outbox(
        SimpleNamespace(short_term_memory=case.memory), case.ledger, USER)
    assert changed == 0
    assert case.ledger.get(USER, KEY)["status"] == "claimed"
    assert outbox_row(case)["status"] == "blocked"
    assert outbox_row(case)["blocked_code"] == "RESULT_MISMATCH"
    assert case.memory.get_archived_history(CID, user_id=USER) == archive_before


def test_malformed_outbox_rejects_whole_message_transaction(tmp_path):
    memory = ShortTermMemory(str(tmp_path / "short.sqlite"))
    bad = {"schema_version": 1, "event_id": "0" * 64, "user_id": USER,
           "command_id": KEY, "claim_token": "token", "request_hash": "a" * 64,
           "owner_epoch": "epoch", "run_id": RID, "conversation_id": CID,
           "result_hash": "b" * 64}
    saved = memory.add_messages(CID, [{"role": "assistant", "content": "bad",
              "metadata": {"command_outbox": bad, "command_marker": {},
                           "command_result": {}}}], user_id=USER)
    assert not saved
    with sqlite3.connect(memory.db_path) as conn:
        assert conn.execute("SELECT count(*) FROM conversations").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM agent_command_outbox").fetchone()[0] == 0


def test_expired_archive_blocks_pending_receipt(case):
    with sqlite3.connect(case.memory.db_path) as conn:
        conn.execute("UPDATE conversation_meta SET last_activity=? WHERE conversation_id=?",
                     ("2000-01-01T00:00:00", CID))
        conn.execute("UPDATE agent_command_outbox SET status='delivered' WHERE event_id=?",
                     (case.event["event_id"],))
    # Add another valid pending receipt in a second conversation is unnecessary:
    # pending rows for this conversation are marked blocked before the archive disappears.
    with sqlite3.connect(case.memory.db_path) as conn:
        conn.execute("UPDATE agent_command_outbox SET status='pending' WHERE event_id=?",
                     (case.event["event_id"],))
    assert case.memory.cleanup_expired() == 1
    with sqlite3.connect(case.memory.db_path) as conn:
        row = conn.execute("SELECT status,blocked_code FROM agent_command_outbox WHERE event_id=?",
                           (case.event["event_id"],)).fetchone()
    assert row == ("blocked", "ARCHIVE_EXPIRED")


def test_command_result_builder_creates_same_transaction_outbox(tmp_path):
    from agent.run_context import RunContext, activate_run
    store = DialogueStateStore(tmp_path / "builder-state.sqlite")
    ledger = CommandLedger(store)
    row, won = ledger.claim(USER, KEY, REQUEST)
    assert won
    claim = Claim(ledger, USER, KEY, row["claim_token"])
    memory = ShortTermMemory(str(tmp_path / "builder-short.sqlite"))
    agent = SimpleNamespace(short_term_memory=memory)
    context = RunContext(USER, CID)
    context.run_id = RID
    token = commands._current_command.set(claim)
    try:
        with activate_run(context):
            journal = RunJournal(store)
            journal.start(RID, USER, CID)
            journal.bind_reader()
            context.journal = journal
            commands.bind_current_command(context)
            result = SimpleNamespace(message="builder answer", conversation_id=CID,
                intent="KNOWLEDGE_QUERY", personalization_info={})
            metadata = {**commands.command_metadata(),
                        **commands.command_result_metadata(result, context)}
            assert memory.add_messages(CID, [{"role": "assistant",
                "content": result.message, "metadata": metadata}], user_id=USER)
            result.personalization_info['conversation_commit'] = {'status': 'saved', 'saved': True}
            commands.stage_current_command_result(agent, result, context)
    finally:
        commands._current_command.reset(token)
    record = ledger.get(USER, KEY)
    run = RunJournal(store).get(USER, CID, RID)
    assert run["status"] == "done"
    _, verified_run, digest = commands._verified_result(agent, record, ledger)
    assert verified_run["status"] == "done"
    assert ledger.complete(claim, digest, {**record, "run_status": "done"}) == "done"
    assert commands._ack_command_outbox(agent, USER, KEY)
    with sqlite3.connect(memory.db_path) as conn:
        assert conn.execute("SELECT status FROM agent_command_outbox WHERE event_id=?",
                            (metadata["command_outbox"]["event_id"],)).fetchone() == ("delivered",)
