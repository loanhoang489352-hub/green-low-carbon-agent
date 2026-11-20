"""Shared admission metadata protocol; no transport, agent startup or execution."""
import re


LINK_SCHEMA = '''CREATE TABLE IF NOT EXISTS agent_job_commands (
 job_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, command_id TEXT NOT NULL,
 request_hash TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS agent_job_commands_owner_command ON agent_job_commands(user_id,command_id);
'''


def command_fields(value):
    if (not isinstance(value, dict) or set(value) != {'command_id', 'command_fingerprint'}
            or not isinstance(value['command_id'], str) or re.fullmatch('[a-f0-9]{32}', value['command_id']) is None
            or not isinstance(value['command_fingerprint'], str) or re.fullmatch('[a-f0-9]{64}', value['command_fingerprint']) is None):
        raise ValueError('invalid job command binding')
    return value['command_id'], value['command_fingerprint']


def read_command_admission(conn, user_id, command_id):
    """Caller holds one read-only snapshot; limit two detects ambiguity, no writes."""
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name IN ('agent_job_commands','agent_job_receipts')")}
    if 'agent_job_commands' not in tables:
        return None
    base = {'schema_version': 1, 'status': 'unavailable', 'conversation_id': None}
    if 'agent_job_receipts' not in tables:
        row = conn.execute('SELECT 1 FROM agent_job_commands WHERE user_id=? AND command_id=? LIMIT 1',
                           (str(user_id), command_id)).fetchone()
        return base if row is not None else None
    rows = conn.execute('''SELECT link.job_id,link.request_hash,job.owner_epoch,job.status
        FROM agent_job_commands link LEFT JOIN agent_job_receipts job
        ON job.job_id=link.job_id AND job.user_id=link.user_id
        WHERE link.user_id=? AND link.command_id=? LIMIT 2''', (str(user_id), command_id)).fetchall()
    if not rows:
        return None
    if len(rows) != 1:
        return base
    row = rows[0]
    if (not isinstance(row['job_id'], str) or re.fullmatch('[A-Za-z0-9_-]{32}', row['job_id']) is None
            or not isinstance(row['request_hash'], str) or re.fullmatch('[a-f0-9]{64}', row['request_hash']) is None
            or not isinstance(row['owner_epoch'], str)
            or row['status'] not in ('accepted', 'running', 'done', 'failed', 'cancelled')):
        return base
    admission = {'phase': row['status'], 'scope': 'transport_admission_only', 'business_replayed': False}
    if row['status'] in ('accepted', 'running'):
        from agent.run_ownership import owner_state, interruption_summary
        with owner_state(conn, row['owner_epoch']) as owner:
            if owner == 'exited':
                return {**base, 'status': 'interrupted', 'admission': admission,
                        'interruption': interruption_summary(conn), 'archived': False}
        from agent.job_cancellation import admission_cancel_reference
        cancellation = admission_cancel_reference(conn, str(user_id), command_id, row['job_id'])
        return {**base, 'status': 'pending', 'admission': {**admission, 'owner_state': owner}, **cancellation}
    if row['status'] in ('failed', 'cancelled'):
        return {**base, 'status': row['status'], 'admission': admission}
    # A transport completion cannot substitute for the canonical command result.
    return {**base, 'admission': admission}
