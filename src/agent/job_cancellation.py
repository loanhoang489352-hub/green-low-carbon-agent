"""Owned pre-claim cancellation, serialized with first canonical claim."""
from contextlib import closing
from pathlib import Path
import re
import sqlite3

SCHEMA = '''CREATE TABLE IF NOT EXISTS agent_job_cancellations (
 job_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, command_id TEXT NOT NULL,
 requested_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS agent_job_cancellations_owner_command ON agent_job_cancellations(user_id,command_id);
'''
_PHASES = {'accepted', 'running', 'done', 'failed', 'cancelled'}


class JobCancellationUnavailable(ValueError):
    def __init__(self):
        super().__init__('接收阶段停止记录暂时不可用，请重新核对本轮状态。')


def validate_scope(user_id, command_id, job_id):
    if (type(user_id) is not str or not 1 <= len(user_id) <= 256
            or type(command_id) is not str or re.fullmatch('[a-f0-9]{32}', command_id) is None
            or type(job_id) is not str or re.fullmatch('[A-Za-z0-9_-]{32}', job_id) is None):
        raise ValueError('invalid admission cancellation scope')


def _has(conn, name):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def _binding(conn, user_id, command_id, job_id):
    rows = conn.execute('''SELECT link.job_id,link.request_hash,job.status,job.owner_epoch
        FROM agent_job_commands link LEFT JOIN agent_job_receipts job
        ON job.job_id=link.job_id AND job.user_id=link.user_id
        WHERE link.user_id=? AND link.command_id=? LIMIT 2''', (user_id, command_id)).fetchall()
    if not rows:
        return None
    if len(rows) != 1:
        raise JobCancellationUnavailable()
    row = rows[0]
    if row['job_id'] != job_id:
        return None
    if (row['status'] not in _PHASES or not isinstance(row['owner_epoch'], str)
            or not isinstance(row['request_hash'], str) or re.fullmatch('[a-f0-9]{64}', row['request_hash']) is None):
        raise JobCancellationUnavailable()
    return row


def _intent(conn, user_id, command_id, job_id):
    row = conn.execute('SELECT user_id,command_id FROM agent_job_cancellations WHERE job_id=?', (job_id,)).fetchone()
    if row is not None and tuple(row) != (user_id, command_id):
        raise JobCancellationUnavailable()
    return row is not None


def admission_cancel_reference(conn, user_id, command_id, job_id):
    if not _has(conn, 'agent_job_cancellations'):
        return {}
    validate_scope(str(user_id), command_id, job_id)
    binding = _binding(conn, str(user_id), command_id, job_id)
    if binding is None or binding['status'] not in ('accepted', 'running'):
        raise JobCancellationUnavailable()
    return {'admission_cancel_ref': {'schema_version': 1, 'command_id': command_id, 'job_id': job_id},
            'admission_cancellation_requested': _intent(conn, str(user_id), command_id, job_id)}


def requested_for_job(conn, user_id, job_id):
    if not _has(conn, 'agent_job_cancellations'):
        return False
    row = conn.execute('SELECT user_id,command_id FROM agent_job_cancellations WHERE job_id=?', (job_id,)).fetchone()
    if row is None:
        return False
    if row['user_id'] != str(user_id):
        raise JobCancellationUnavailable()
    validate_scope(str(user_id), row['command_id'], job_id)
    binding = _binding(conn, str(user_id), row['command_id'], job_id)
    if binding is None:
        raise JobCancellationUnavailable()
    return _intent(conn, str(user_id), row['command_id'], job_id)


def cancelled_before_claim(conn, user_id, command_id, request_hash):
    """Called only for a missing canonical row, inside its BEGIN IMMEDIATE."""
    if not _has(conn, 'agent_job_cancellations'):
        return None
    rows = conn.execute('''SELECT cancel.job_id,cancel.user_id,cancel.command_id,link.request_hash,job.status
        FROM agent_job_cancellations cancel LEFT JOIN agent_job_commands link
        ON link.job_id=cancel.job_id AND link.user_id=cancel.user_id AND link.command_id=cancel.command_id
        LEFT JOIN agent_job_receipts job ON job.job_id=link.job_id AND job.user_id=link.user_id
        WHERE cancel.user_id=? AND cancel.command_id=? LIMIT 2''', (str(user_id), command_id)).fetchall()
    for row in rows:
        validate_scope(str(user_id), command_id, row['job_id'])
        if (not isinstance(row['request_hash'], str) or re.fullmatch('[a-f0-9]{64}', row['request_hash']) is None
                or row['status'] not in _PHASES):
            raise JobCancellationUnavailable()
        if row['request_hash'] != request_hash:
            return 'conflict'
    return 'cancelled' if rows else None


def request_admission_cancel(path, user_id, command_id, job_id):
    validate_scope(user_id, command_id, job_id)
    try:
        path = Path(path)
        if not path.is_file():
            return None
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=rw', uri=True, timeout=5)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute('BEGIN IMMEDIATE')
            if not all(_has(conn, name) for name in ('agent_job_receipts','agent_job_commands','agent_job_cancellations')):
                raise JobCancellationUnavailable()
            row = _binding(conn, user_id, command_id, job_id)
            if row is None:
                return None
            exists = _intent(conn, user_id, command_id, job_id)
            canonical = (_has(conn, 'agent_commands') and conn.execute(
                'SELECT 1 FROM agent_commands WHERE user_id=? AND command_id=?', (user_id, command_id)).fetchone() is not None)
            state = row['status']
            request_status = 'transitioned' if canonical else 'not_pending'
            if not canonical:
                if state in ('accepted', 'running'):
                    from agent.run_ownership import owner_state
                    with owner_state(conn, row['owner_epoch']) as owner:
                        if owner == 'exited':
                            state = 'interrupted'
                        else:
                            if not exists:
                                conn.execute('INSERT INTO agent_job_cancellations(job_id,user_id,command_id) VALUES(?,?,?)',
                                             (job_id, user_id, command_id))
                                exists = True
                            request_status = 'requested'
                elif state == 'cancelled' and exists:
                    request_status = 'acknowledged'
            result = {'ok': True, 'command_id': command_id, 'job_id': job_id,
                      'admission_status': state, 'request_status': request_status, 'cancellation_requested': exists,
                      'cancellation_mode': 'before_command_claim', 'underlying_calls_stopped': None,
                      'committed_artifacts_rolled_back': False}
            conn.commit()
            return result
    except (OSError, sqlite3.Error):
        raise JobCancellationUnavailable() from None
