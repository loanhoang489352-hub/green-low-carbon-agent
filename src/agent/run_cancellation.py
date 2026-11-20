"""Durable cancellation intent; no replay, worker kill or cross-store rollback."""
from contextlib import closing
from pathlib import Path
import re
import sqlite3

SCHEMA = '''CREATE TABLE IF NOT EXISTS agent_run_cancellations (
 run_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, conversation_id TEXT NOT NULL,
 requested_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);'''
_STATUSES = {'running', 'done', 'partial', 'waiting_user', 'failed', 'cancelled', 'conflicted', 'interrupted'}


class RunCancellationUnavailable(RuntimeError):
    def __init__(self):
        super().__init__('运行取消记录暂时不可用，请稍后重试。')


def validate_scope(user_id, conversation_id, run_id):
    if type(user_id) is not str or not 1 <= len(user_id) <= 256:
        raise ValueError('invalid cancellation owner')
    if type(conversation_id) is not str or re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}', conversation_id) is None:
        raise ValueError('invalid cancellation conversation')
    if type(run_id) is not str or re.fullmatch(r'[A-Za-z0-9_-]{1,80}', run_id) is None:
        raise ValueError('invalid cancellation run')


def _has_table(conn, name):
    return bool(conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone())


def cancellation_on_connection(conn, user_id, conversation_id, run_id):
    """The caller's transaction fences writes; legacy schemas have no intent."""
    if not _has_table(conn, 'agent_run_cancellations'):
        return False
    row = conn.execute('''SELECT c.user_id,c.conversation_id,r.user_id,r.conversation_id
        FROM agent_run_cancellations c LEFT JOIN agent_runs r ON r.run_id=c.run_id
        WHERE c.run_id=?''', (run_id,)).fetchone()
    if row is None:
        return False
    if tuple(row) != (str(user_id), str(conversation_id), str(user_id), str(conversation_id)):
        raise RunCancellationUnavailable()
    return True


def command_cancel_reference(conn, record, run):
    """Optional owned command locator; its presence makes no liveness claim."""
    if (record.get('status') != 'claimed' or run.get('status') != 'running'
            or record.get('run_id') != run.get('run_id')
            or record.get('owner_epoch') != run.get('owner_epoch')
            or not _has_table(conn, 'agent_run_cancellations')):
        return None
    validate_scope(record['user_id'], record['conversation_id'], run['run_id'])
    requested = cancellation_on_connection(conn, record['user_id'], record['conversation_id'], run['run_id'])
    return {'cancel_ref': {'schema_version': 1, 'conversation_id': record['conversation_id'], 'run_id': run['run_id']},
            'cancellation_requested': requested}


def cancellation_requested(path, user_id, conversation_id, run_id):
    """Cold read only. A bound execution cannot ignore unavailable storage."""
    try:
        with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro', uri=True, timeout=2)) as conn:
            conn.execute('PRAGMA query_only=ON')
            conn.execute('BEGIN')
            return cancellation_on_connection(conn, user_id, conversation_id, run_id)
    except (OSError, sqlite3.Error, ValueError, TypeError):
        raise RunCancellationUnavailable() from None


def request_run_cancel(path, user_id, conversation_id, run_id):
    """Persist an owned running Run's intent once; never initialize an old DB."""
    validate_scope(user_id, conversation_id, run_id)
    try:
        with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=rw', uri=True, timeout=5)) as conn:
            conn.execute('BEGIN IMMEDIATE')
            if not _has_table(conn, 'agent_runs') or not _has_table(conn, 'agent_run_cancellations'):
                raise RunCancellationUnavailable()
            row = conn.execute('SELECT status FROM agent_runs WHERE run_id=? AND user_id=? AND conversation_id=?',
                               (run_id, user_id, conversation_id)).fetchone()
            if row is None:
                return None
            status = row[0]
            if status not in _STATUSES:
                raise RunCancellationUnavailable()
            exists = cancellation_on_connection(conn, user_id, conversation_id, run_id)
            if status == 'running' and not exists:
                conn.execute('INSERT INTO agent_run_cancellations(run_id,user_id,conversation_id) VALUES(?,?,?)',
                             (run_id, user_id, conversation_id))
                exists = True
            request_status = ('requested' if status == 'running' else
                              'acknowledged' if status == 'cancelled' and exists else 'not_running')
            result = {'ok': True, 'run_id': run_id, 'conversation_id': conversation_id,
                'run_status': status, 'request_status': request_status, 'cancellation_requested': exists,
                'cancellation_mode': 'next_integrated_checkpoint', 'underlying_calls_stopped': None,
                'committed_artifacts_rolled_back': False}
            conn.commit()
            return result
    except (OSError, sqlite3.Error):
        raise RunCancellationUnavailable() from None
