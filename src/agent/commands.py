"""At-most-once enhanced commands; response blobs stay in the owned STM archive."""
from contextlib import closing, contextmanager
from contextvars import ContextVar
from asyncio import CancelledError
from copy import deepcopy
from dataclasses import dataclass
from functools import wraps
import hashlib
from inspect import signature
import json
from pathlib import Path
import re
import sqlite3
from uuid import uuid4

from agent.run_journal import OWNER_EPOCH, RunJournal
from agent.trace import JobCancelled

MAX_RESULT_BYTES = 2 * 1024 * 1024
MAX_ARCHIVE_BYTES = 16 * 1024 * 1024  # Same capacity as STM/history display reads.
_FIELDS = ('message', 'conversation_id', 'intent', 'suggestions', 'knowledge_refs',
           'timestamp', 'personalization_info', 'recommendations', 'profile_updates',
           'tool_result', 'trace')
_SCHEMA = """
CREATE TABLE IF NOT EXISTS agent_commands (
 user_id TEXT NOT NULL, command_id TEXT NOT NULL, request_hash TEXT NOT NULL,
 claim_token TEXT NOT NULL, owner_epoch TEXT NOT NULL, status TEXT NOT NULL,
 conversation_id TEXT, run_id TEXT, result_hash TEXT, error_code TEXT,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 PRIMARY KEY(user_id,command_id)
);
"""


class CommandInputError(ValueError):
    def __init__(self):
        super().__init__('请求编号或命令参数格式无效。')


class CommandConflict(RuntimeError):
    def __init__(self):
        super().__init__('该请求编号已使用或尚未完成，无法安全重放；请查看对话记录，不会重复执行。')


class CommandUnavailable(RuntimeError):
    code = 'COMMAND_UNAVAILABLE'
    def __init__(self):
        super().__init__('命令回执暂时无法保存或核验，本轮未发布完成状态。请先查看对话记录。')


def validate_command_id(value):
    if not isinstance(value, str) or re.fullmatch(r'[a-f0-9]{32}', value) is None:
        raise CommandInputError()
    return value


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def fingerprint(value):
    try:
        return hashlib.sha256(canonical(value).encode('utf-8')).hexdigest()
    except (TypeError, ValueError, UnicodeError):
        raise CommandInputError() from None


def _matching_completion(record, run):
    normal = ('done', 'partial', 'waiting_user')
    return (run is not None and run['status'] in normal
            and isinstance(record['owner_epoch'], str) and bool(record['owner_epoch'])
            and record['owner_epoch'] == run['owner_epoch']
            and (record['status'] == 'claimed'
                 or record['status'] == run['status'] and bool(record['result_hash'])))


class CommandLedger:
    def __init__(self, state_store):
        self.store = state_store

    @contextmanager
    def connection(self):
        try:
            with closing(self.store._connect()) as conn:
                conn.row_factory = sqlite3.Row
                conn.executescript(_SCHEMA)
                yield conn
        except (sqlite3.Error, OSError):
            raise CommandUnavailable() from None

    def claim(self, user_id, command_id, request_hash):
        validate_command_id(command_id)
        if not isinstance(request_hash, str) or re.fullmatch(r'[a-f0-9]{64}', request_hash) is None:
            raise CommandInputError()
        token = uuid4().hex
        with self.connection() as conn:
            from agent.run_ownership import register_owner
            register_owner(conn, OWNER_EPOCH)
            conn.execute('BEGIN IMMEDIATE')
            if conn.execute('SELECT 1 FROM agent_commands WHERE user_id=? AND command_id=?', (str(user_id), command_id)).fetchone() is None:
                from agent.job_cancellation import cancelled_before_claim
                try:
                    cancellation = cancelled_before_claim(conn, user_id, command_id, request_hash)
                except ValueError:
                    raise CommandUnavailable() from None
                if cancellation == 'conflict':
                    raise CommandConflict()
                if cancellation == 'cancelled':
                    raise JobCancelled()
            cursor = conn.execute("INSERT INTO agent_commands(user_id,command_id,request_hash,claim_token,owner_epoch,status) VALUES(?,?,?,?,?,'claimed') ON CONFLICT(user_id,command_id) DO NOTHING",
                                  (str(user_id), command_id, request_hash, token, OWNER_EPOCH))
            row = dict(conn.execute('SELECT * FROM agent_commands WHERE user_id=? AND command_id=?',
                                    (str(user_id), command_id)).fetchone())
            if row['request_hash'] != request_hash:
                raise CommandConflict()
            conn.commit()
        won = cursor.rowcount == 1
        if not won:
            self._recover_claim(row)
            row = self.get(user_id, command_id)
        return row, won

    def _recover_claim(self, record):
        from agent.run_ownership import owner_state
        if record['status'] != 'claimed' or record['owner_epoch'] == OWNER_EPOCH:
            return
        with self.connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            current = conn.execute('SELECT * FROM agent_commands WHERE user_id=? AND command_id=?',
                                   (record['user_id'], record['command_id'])).fetchone()
            if current is None or any(current[key] != record[key] for key in (
                    'request_hash', 'claim_token', 'owner_epoch')):
                raise CommandConflict()
            # bind/complete may have committed since claim's first transaction.
            # Only the row protected by this write transaction is authoritative.
            record = dict(current)
            if record['status'] != 'claimed' or record['owner_epoch'] == OWNER_EPOCH:
                return
            with owner_state(conn, record['owner_epoch']) as state:
                if state != 'exited':
                    return
                if record['run_id']:
                    row = conn.execute("SELECT owner_epoch,status FROM agent_runs WHERE run_id=? AND user_id=? AND conversation_id=?",
                                       (record['run_id'], record['user_id'], record['conversation_id'])).fetchone()
                    if (row is None or row['owner_epoch'] != record['owner_epoch']
                            or row['status'] not in ('running', 'interrupted')):
                        return
                    if row['status'] == 'running':
                        conn.execute("UPDATE agent_runs SET status='interrupted',error_code='OWNER_EXITED',updated_at=CURRENT_TIMESTAMP WHERE run_id=? AND user_id=? AND conversation_id=? AND owner_epoch=? AND status='running'",
                                     (record['run_id'], record['user_id'], record['conversation_id'], record['owner_epoch']))
                conn.execute("UPDATE agent_commands SET status='interrupted',error_code='OWNER_EXITED',updated_at=CURRENT_TIMESTAMP WHERE user_id=? AND command_id=? AND owner_epoch=? AND claim_token=? AND status='claimed'",
                             (record['user_id'], record['command_id'], record['owner_epoch'], record['claim_token']))
                conn.commit()

    def get(self, user_id, command_id):
        with self.connection() as conn:
            row = conn.execute('SELECT * FROM agent_commands WHERE user_id=? AND command_id=?',
                               (str(user_id), command_id)).fetchone()
            return dict(row) if row else None

    def bind(self, claim, run_id, conversation_id):
        with self.connection() as conn:
            cursor = conn.execute("UPDATE agent_commands SET run_id=?,conversation_id=?,updated_at=CURRENT_TIMESTAMP WHERE user_id=? AND command_id=? AND claim_token=? AND status='claimed' AND run_id IS NULL",
                                  (run_id, str(conversation_id), claim.user_id, claim.command_id, claim.token))
            if cursor.rowcount != 1:
                raise CommandConflict()
            conn.commit()

    def complete(self, claim, result_hash, expected=None):
        if not isinstance(result_hash, str) or re.fullmatch(r'[a-f0-9]{64}', result_hash) is None:
            raise CommandConflict()
        with self.connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute('SELECT * FROM agent_commands WHERE user_id=? AND command_id=? AND claim_token=?',
                               (claim.user_id, claim.command_id, claim.token)).fetchone()
            if row is None or row['status'] not in ('claimed', 'done', 'partial', 'waiting_user'):
                raise CommandConflict()
            run = conn.execute("SELECT status,owner_epoch FROM agent_runs WHERE run_id=? AND user_id=? AND conversation_id=? AND status IN ('done','partial','waiting_user')",
                               (row['run_id'], claim.user_id, row['conversation_id'])).fetchone()
            if not _matching_completion(row, run) or row['result_hash'] not in (None, result_hash):
                raise CommandConflict()
            if expected is not None and (any(row[key] != expected[key] for key in (
                    'user_id', 'command_id', 'claim_token', 'request_hash', 'owner_epoch',
                    'run_id', 'conversation_id')) or run['status'] != expected['run_status']
                    or expected['status'] != 'claimed' and row['status'] != expected['status']):
                raise CommandConflict()
            if row['status'] == run['status'] and row['result_hash'] == result_hash:
                return run['status']
            cursor = conn.execute("UPDATE agent_commands SET status=?,result_hash=?,updated_at=CURRENT_TIMESTAMP WHERE user_id=? AND command_id=? AND claim_token=? AND status='claimed'",
                         (run['status'], result_hash, claim.user_id, claim.command_id, claim.token))
            if cursor.rowcount != 1:
                raise CommandConflict()
            conn.commit()
        return run['status']

    def fail(self, claim, error):
        from agent.routing.state_version import StateConflict
        status = 'cancelled' if isinstance(error, (JobCancelled, CancelledError)) else 'conflicted' if isinstance(error, StateConflict) else 'failed'
        code = 'CANCELLED' if status == 'cancelled' else 'STATE_CONFLICT' if status == 'conflicted' else 'ERROR'
        with self.connection() as conn:
            conn.execute("UPDATE agent_commands SET status=?,error_code=?,updated_at=CURRENT_TIMESTAMP WHERE user_id=? AND command_id=? AND claim_token=? AND status='claimed'",
                         (status, code, claim.user_id, claim.command_id, claim.token))
            conn.commit()


@dataclass(frozen=True)
class Claim:
    ledger: CommandLedger
    user_id: str
    command_id: str
    token: str


_current_command = ContextVar('green_agent_command', default=None)


def bind_current_command(context):
    claim = _current_command.get()
    if claim is not None:
        context.assert_owner(claim.user_id, context.conversation_id)
        if claim.ledger.store.path.resolve() != context.journal.store.path.resolve():
            raise CommandConflict()
        claim.ledger.bind(claim, context.run_id, context.conversation_id)


def command_metadata():
    from agent.run_context import current_run
    claim, context = _current_command.get(), current_run()
    if claim is None:
        return {}
    if context is None:
        raise CommandUnavailable()
    return {'command_marker': {'command_id': claim.command_id, 'claim_token': claim.token,
                               'run_id': context.run_id}}


def command_result_metadata(result, context):
    """Prepare the immutable receipt for the assistant-message transaction.

    The response and receipt live in the same STM archive row/document commit;
    the later stage hook remains as a compatibility verifier/fallback.
    """
    claim = _current_command.get()
    if claim is None:
        return {}
    context.checkpoint()
    context.assert_owner(claim.user_id, result.conversation_id)
    if context.journal is None or context.journal_incomplete:
        raise CommandUnavailable()
    payload = _stable_command_payload(result)
    try:
        encoded = canonical(payload).encode('utf-8')
        if len(encoded) > MAX_RESULT_BYTES:
            raise ValueError()
    except (TypeError, ValueError, UnicodeError, RecursionError):
        raise CommandUnavailable() from None
    result_hash = hashlib.sha256(encoded).hexdigest()
    receipt = {'command_result': {'schema_version': 1, **command_metadata()['command_marker'],
                'payload': payload, 'payload_sha256': result_hash}}
    # Keep the legacy receipt-only contract for compatible internal callers.
    # Production claims use CommandLedger and must carry the full binding tuple.
    if not isinstance(claim.ledger, CommandLedger):
        return receipt
    record = claim.ledger.get(claim.user_id, claim.command_id)
    if (record is None or record.get('status') != 'claimed'
            or record.get('run_id') != context.run_id
            or record.get('conversation_id') != result.conversation_id
            or record.get('claim_token') != claim.token):
        raise CommandUnavailable()
    event = {'schema_version': 1, 'user_id': record['user_id'],
             'command_id': record['command_id'], 'claim_token': record['claim_token'],
             'request_hash': record['request_hash'], 'owner_epoch': record['owner_epoch'],
             'run_id': record['run_id'], 'conversation_id': record['conversation_id'],
             'result_hash': result_hash}
    event['event_id'] = hashlib.sha256(
        canonical({key: value for key, value in event.items() if key != 'schema_version'}).encode('utf-8')
    ).hexdigest()
    receipt['command_outbox'] = event
    return receipt


def _strip_polyline_keys(node):
    if isinstance(node, dict):
        node.pop('polyline', None)
        node.pop('polylines', None)
        for v in node.values():
            if isinstance(v, (dict, list)):
                _strip_polyline_keys(v)
    elif isinstance(node, list):
        for item in node:
            if isinstance(item, (dict, list)):
                _strip_polyline_keys(item)


def _trim_oversized_polylines(payload):
    """Losslessly strip bulky map polylines if a cross-province route exceeds MAX_RESULT_BYTES."""
    tr = payload.get('tool_result')
    if isinstance(tr, dict):
        _strip_polyline_keys(tr)


def _stable_command_payload(result):
    payload = {key: deepcopy(getattr(result, key)) for key in _FIELDS if hasattr(result, key)}
    info = payload.get('personalization_info')
    if not isinstance(info, dict):
        raise CommandUnavailable()
    info.pop('run', None)
    info.pop('command', None)
    # The object is only visible if add_messages commits it with the message.
    info['conversation_commit'] = {'status': 'saved', 'saved': True}
    try:
        if len(canonical(payload).encode('utf-8')) > MAX_RESULT_BYTES:
            _trim_oversized_polylines(payload)
    except Exception:
        pass
    return payload


def stage_current_command_result(agent, result, context):
    claim = _current_command.get()
    if claim is None:
        return
    context.checkpoint()
    context.assert_owner(claim.user_id, result.conversation_id)
    if (context.journal is None or context.journal_incomplete
            or (result.personalization_info or {}).get('conversation_commit', {}).get('saved') is not True):
        raise CommandUnavailable()
    memory = getattr(agent, 'short_term_memory', None)
    if memory is None:
        raise CommandUnavailable()
    marker = command_metadata()['command_marker']
    existing = memory.read_command_result(context.conversation_id, claim.user_id, marker)
    if existing is not None:
        record = claim.ledger.get(claim.user_id, claim.command_id)
        try:
            payload, _ = _verify_payload(existing, record)
        except (CommandConflict, TypeError):
            raise CommandUnavailable() from None
        if payload.get('message') != result.message or payload.get('conversation_id') != result.conversation_id:
            raise CommandUnavailable()
    else:
        value = command_result_metadata(result, context).get('command_result')
        if value is None or not memory.attach_command_result(context.conversation_id, claim.user_id, value):
            raise CommandUnavailable()
        existing = memory.read_command_result(context.conversation_id, claim.user_id, marker)
        record = claim.ledger.get(claim.user_id, claim.command_id)
    try:
        _, digest = _verify_payload(existing, record)
    except (CommandConflict, TypeError):
        raise CommandUnavailable() from None
    context.command_completion = {key: record.get(key) for key in (
        'user_id', 'command_id', 'claim_token', 'request_hash', 'owner_epoch', 'run_id', 'conversation_id')}
    context.command_completion['result_hash'] = digest
    context.checkpoint()


def current_command_completion(context):
    """Only the current staged claim can participate in the final transaction."""
    claim = _current_command.get()
    if claim is None:
        return None
    value = context.command_completion
    if (not isinstance(value, dict) or context.journal is None
            or claim.ledger.store.path.resolve() != context.journal.store.path.resolve()
            or value.get('user_id') != claim.user_id or value.get('command_id') != claim.command_id
            or value.get('claim_token') != claim.token or value.get('run_id') != context.run_id
            or value.get('conversation_id') != context.conversation_id):
        raise CommandUnavailable()
    return deepcopy(value)


def _verified_result(agent, record, ledger):
    if record['status'] not in ('claimed', 'done', 'partial', 'waiting_user') or not record['run_id'] or not record['conversation_id']:
        raise CommandConflict()
    run = RunJournal(ledger.store).get(record['user_id'], record['conversation_id'], record['run_id'])
    if not _matching_completion(record, run):
        raise CommandConflict()
    marker = {key: record[key] for key in ('command_id', 'claim_token', 'run_id')}
    value = agent.short_term_memory.read_command_result(record['conversation_id'], record['user_id'], marker)
    if value is None:
        raise CommandConflict()
    payload, digest = _verify_payload(value, record)
    return payload, run, digest


def _verify_payload(value, record):
    marker = {key: record[key] for key in ('command_id', 'claim_token', 'run_id')}
    try:
        if not isinstance(value, dict) or not isinstance(value.get('payload'), dict):
            raise ValueError()
        encoded = canonical(value['payload']).encode('utf-8')
        digest = hashlib.sha256(encoded).hexdigest()
        if (len(encoded) > MAX_RESULT_BYTES or type(value.get('schema_version')) is not int
                or value.get('schema_version') != 1
                or any(value.get(key) != item for key, item in marker.items())
                or digest != value.get('payload_sha256') or record['result_hash'] not in (None, digest)
                or set(value['payload']) - set(_FIELDS)
                or value['payload'].get('conversation_id') != record['conversation_id']):
            raise ValueError()
    except (KeyError, TypeError, ValueError, UnicodeError, RecursionError):
        raise CommandConflict() from None
    return value['payload'], digest


def command_read_paths():
    from paths import DATA_DIR, SHORT_TERM_DB
    return DATA_DIR / 'dialogue_state.db', SHORT_TERM_DB


def _public_recovery_value(value):
    # Keep public report URLs and map fields; omit local paths/credential diagnostics.
    private = {'html_report_path', 'report_path', 'file_path', 'local_path',
               'api_key', 'password', 'authorization', 'token', 'claim_token', 'owner_epoch'}
    if isinstance(value, dict):
        return {key: _public_recovery_value(item) for key, item in value.items() if key not in private}
    if isinstance(value, list):
        return [_public_recovery_value(item) for item in value]
    return value


@contextmanager
def _readonly(path):
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True, timeout=2)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA query_only=ON')
        yield conn


def _read_verified_archive(user_id, record, archive_path):
    """Return an owned, unique committed receipt without initializing storage."""
    if not archive_path.is_file():
        return None
    with _readonly(archive_path) as conn:
        row = conn.execute('SELECT CASE WHEN typeof(c.payload)=\'text\' AND '
                           'length(CAST(c.payload AS BLOB))<=? THEN c.payload END AS payload '
                           'FROM conversations c JOIN conversation_meta m ON m.conversation_id=c.conversation_id '
                           'WHERE c.conversation_id=? AND m.user_id=?',
                           (MAX_ARCHIVE_BYTES, record['conversation_id'], str(user_id))).fetchone()
        if row is None:
            return None
        if row['payload'] is None:
            raise CommandUnavailable()
        messages = json.loads(row['payload'])
        if not isinstance(messages, list) or any(not isinstance(item, dict) for item in messages):
            raise CommandUnavailable()
        marker = {key: record[key] for key in ('command_id', 'claim_token', 'run_id')}
        matches = []
        for item in messages:
            if item.get('role') != 'assistant' or item.get('metadata') is None:
                continue
            metadata = item['metadata']
            if not isinstance(metadata, dict):
                raise CommandUnavailable()
            if metadata.get('command_marker') == marker:
                matches.append(item)
        if len(matches) != 1:
            return None
        artifact = matches[0]['metadata'].get('command_result')
        if not isinstance(artifact, dict):
            return None
        try:
            payload, _ = _verify_payload(artifact, record)
        except CommandConflict:
            return None
        if payload.get('message') != matches[0].get('content'):
            return None
    return payload


def read_command_status(user_id, command_id):
    """Authenticated adapters supply identity; this read never initializes an agent."""
    validate_command_id(command_id)
    state_path, archive_path = map(Path, command_read_paths())
    if not state_path.is_file():
        return None
    try:
        with _readonly(state_path) as conn:
            conn.execute('BEGIN')
            if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='agent_commands'").fetchone() is None:
                from agent.job_admissions import read_command_admission
                return read_command_admission(conn, user_id, command_id)
            row = conn.execute('SELECT * FROM agent_commands WHERE user_id=? AND command_id=?',
                               (str(user_id), command_id)).fetchone()
            if row is None:
                from agent.job_admissions import read_command_admission
                return read_command_admission(conn, user_id, command_id)
            record = dict(row)
            response = {'schema_version': 1, 'status': 'pending', 'conversation_id': None}
            if not record['run_id']:
                from agent.run_ownership import owner_state, interruption_summary
                if record['status'] == 'interrupted':
                    return {**response, 'status': 'interrupted', 'interruption': interruption_summary(conn), 'archived': True}
                if record['status'] == 'claimed':
                    with owner_state(conn, record['owner_epoch']) as state:
                        if state == 'exited':
                            return {**response, 'status': 'interrupted', 'interruption': interruption_summary(conn), 'archived': False}
                if record['status'] in ('failed', 'cancelled', 'conflicted'):
                    response['status'] = record['status']
                return response
            if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='agent_runs'").fetchone() is None:
                return {**response, 'status': 'unavailable'}
            run = conn.execute('SELECT run_id,status,budget_json,owner_epoch FROM agent_runs WHERE run_id=? AND user_id=? AND conversation_id=?',
                               (record['run_id'], str(user_id), record['conversation_id'])).fetchone()
            if run is None:
                return {**response, 'status': 'unavailable'}
            run = dict(run)
            from agent.run_ownership import owner_state, interruption_summary
            interrupted = run['status'] == 'interrupted' and record['status'] in ('claimed', 'interrupted')
            archived = interrupted
            if (run['status'] == 'running' and record['status'] == 'claimed'
                    and record['owner_epoch'] == run['owner_epoch']):
                with owner_state(conn, run['owner_epoch']) as state:
                    interrupted = state == 'exited'
            if interrupted:
                interrupted_response = {**response, 'status': 'interrupted', 'conversation_id': record['conversation_id'],
                        'interruption': interruption_summary(conn, run['run_id']), 'archived': archived}
                # A receipt proves the answer was saved, never that the Run finished.
                if record['owner_epoch'] and record['owner_epoch'] == run['owner_epoch']:
                    payload = _read_verified_archive(user_id, record, archive_path)
                    if payload is not None and isinstance(payload.get('message'), str) and payload['message']:
                        interrupted_response.update(completion_verified=False, saved_response={
                            'message': payload['message'], 'conversation_id': record['conversation_id']})
                return interrupted_response
            from agent.run_cancellation import command_cancel_reference, RunCancellationUnavailable
            try:
                cancellation = command_cancel_reference(conn, record, run)
            except RunCancellationUnavailable:
                raise CommandUnavailable() from None
            if cancellation is not None:
                response.update(cancellation)
        response['conversation_id'] = record['conversation_id']
        if record['status'] in ('failed', 'cancelled', 'conflicted'):
            return {**response, 'status': record['status']}
        if run['status'] in ('failed', 'cancelled', 'conflicted'):
            return {**response, 'status': run['status']}
        if run['status'] not in ('done', 'partial', 'waiting_user'):
            return response
        if not _matching_completion(record, run) or not archive_path.is_file():
            return {**response, 'status': 'unavailable'}
        payload = _read_verified_archive(user_id, record, archive_path)
        if payload is None:
            return {**response, 'status': 'unavailable'}
        result = deepcopy(payload)
        info = result.pop('personalization_info', {})
        from agent.run_journal import _budget
        budget = json.loads(run['budget_json'])
        if not isinstance(info, dict) or not isinstance(budget, dict):
            return {**response, 'status': 'unavailable'}
        info['run'] = {'run_id': run['run_id'], 'status': run['status'],
            'budget': json.loads(_budget(budget)),
            'instrumentation': 'integrated_domain_admissions_not_all_provider_requests', 'persistence': 'sqlite_journal'}
        info['command'] = {'command_id': command_id, 'run_id': run['run_id'],
                           'status': run['status'], 'replayed': True}
        result['personalization'] = info
        return {**response, 'status': run['status'], 'result': _public_recovery_value(result),
                'receipt_pending': record['status'] == 'claimed'}
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError, RecursionError):
        raise CommandUnavailable() from None


def _receipt(result, command_id, run_id, status, replayed):
    result.personalization_info = {**(result.personalization_info or {}), 'command': {
        'command_id': command_id, 'run_id': run_id, 'status': status, 'replayed': replayed}}
    return result


def _reconcile_pending_command_outbox(agent, ledger, user_id, *, limit=4):
    memory = getattr(agent, 'short_term_memory', None)
    reader = getattr(memory, 'list_pending_command_outbox', None)
    marker = getattr(memory, 'mark_command_outbox', None)
    if not callable(reader) or not callable(marker):
        return 0
    try:
        events = reader(str(user_id), limit=limit)
    except Exception:
        return 0
    reconciled = 0
    for event in events:
        try:
            record = ledger.get(user_id, event['command_id'])
            fields = ('user_id', 'command_id', 'claim_token', 'request_hash', 'owner_epoch',
                      'run_id', 'conversation_id')
            if record is None or any(record.get(key) != event.get(key) for key in fields):
                marker(event, status='blocked', code='BINDING_MISMATCH')
                continue
            run = RunJournal(ledger.store).get(record['user_id'], record['conversation_id'], record['run_id'])
            if run is None or run.get('status') == 'running':
                continue
            if run.get('status') not in ('done', 'partial', 'waiting_user'):
                marker(event, status='blocked', code='RUN_NOT_COMPLETABLE')
                continue
            if not _matching_completion(record, run):
                marker(event, status='blocked', code='BINDING_MISMATCH')
                continue
            _, verified_run, digest = _verified_result(agent, record, ledger)
            if digest != event['result_hash'] or verified_run['status'] != run['status']:
                marker(event, status='blocked', code='RESULT_MISMATCH')
                continue
            claim = Claim(ledger, str(user_id), record['command_id'], record['claim_token'])
            ledger.complete(claim, digest, {**record, 'run_status': run['status']})
            if marker(event, status='delivered'):
                reconciled += 1
        except CommandUnavailable:
            continue
        except (CommandConflict, KeyError, TypeError, ValueError):
            marker(event, status='blocked', code='RECEIPT_INVALID')
        except Exception:
            continue
    return reconciled


def _ack_command_outbox(agent, user_id, command_id):
    memory = getattr(agent, 'short_term_memory', None)
    reader = getattr(memory, 'list_pending_command_outbox', None)
    marker = getattr(memory, 'mark_command_outbox', None)
    if not callable(reader) or not callable(marker):
        return False
    try:
        for event in reader(str(user_id), limit=16):
            if event.get('command_id') == command_id:
                return bool(marker(event, status='delivered'))
    except Exception:
        return False
    return False


def idempotent_agent_command(function):
    parameters = signature(function)
    @wraps(function)
    def wrapped(*args, **kwargs):
        bound = parameters.bind(*args, **kwargs)
        values = bound.arguments
        from agent.run_context import current_run
        key = values.get('command_id')
        if key is None:
            if values.get('command_fingerprint') is not None:
                raise CommandInputError()
            if current_run() is None and _current_command.get() is None:
                try:
                    from agent.routing.demand import DialogueStateStore
                    store = getattr(values['self'], '_dialogue_store', None)
                    if store is None:
                        store = values['self']._dialogue_store = DialogueStateStore()
                    _reconcile_pending_command_outbox(
                        values['self'], CommandLedger(store), str(values['user_id']))
                except Exception:
                    pass
            return function(*args, **kwargs)
        validate_command_id(key)
        if current_run() is not None or _current_command.get() is not None:
            raise CommandConflict()
        cancel = values.get('cancel_event')
        def check_cancel():
            if cancel is not None and cancel.is_set():
                raise JobCancelled()
        check_cancel()
        agent, user_id = values['self'], str(values['user_id'])
        digest = values.get('command_fingerprint')
        if digest is None:
            digest = fingerprint({key: values.get(key, False if key == 'start_new' else None) for key in (
                'message', 'conversation_id', 'start_new', 'plan_action', 'user_city', 'user_location')})
        from agent.routing.demand import DialogueStateStore
        store = getattr(agent, '_dialogue_store', None)
        if store is None:
            store = agent._dialogue_store = DialogueStateStore()
        ledger = CommandLedger(store)
        _reconcile_pending_command_outbox(agent, ledger, user_id)
        record, won = ledger.claim(user_id, key, digest)
        claim = Claim(ledger, user_id, key, record['claim_token'])
        if not won:
            payload, run, result_hash = _verified_result(agent, record, ledger)
            status = ledger.complete(claim, result_hash, {**record, 'run_status': run['status']})
            _ack_command_outbox(agent, user_id, key)
            check_cancel()
            from agent.core import EnhancedAgentResponse
            response = EnhancedAgentResponse(**deepcopy(payload))
            response.personalization_info['run'] = {'run_id': run['run_id'], 'status': run['status'],
                'budget': run['budget'], 'instrumentation': 'integrated_domain_admissions_not_all_provider_requests',
                'persistence': 'sqlite_journal'}
            _receipt(response, key, run['run_id'], status, True)
            if values.get('on_delta') is not None:
                values['on_delta'](response.message)
            check_cancel()
            return response
        token = _current_command.set(claim)
        executed = False
        try:
            result = function(*args, **kwargs)
            executed = True
            record = ledger.get(user_id, key)
            _, run, result_hash = _verified_result(agent, record, ledger)
            status = ledger.complete(claim, result_hash, {**record, 'run_status': run['status']})
            _ack_command_outbox(agent, user_id, key)
            return _receipt(result, key, run['run_id'], status, False)
        except BaseException as error:
            if not executed:
                try:
                    ledger.fail(claim, error)
                except Exception:
                    pass  # Keep the original failure; never release a claim for retry.
            raise
        finally:
            _current_command.reset(token)
    return wrapped
