"""Observe durable protocol data before considering an incompatible legacy executor.

This snapshot does not quiesce writers, authorize a start, or validate a release.
Only fixed schema metadata and row-presence projections are read.
"""
from contextlib import closing
from pathlib import Path
import re
import sqlite3


_TABLES = {
    'runs': ('agent_runs', 'run_id user_id conversation_id owner_epoch status error_code budget_json created_at updated_at'),
    'steps': ('agent_run_steps', 'run_id step_index step_id category status duration_ms created_at updated_at'),
    'state_commits': ('agent_state_commits', 'run_id state_revision guarded created_at'),
    'observations': ('agent_run_observations', 'observation_id run_id task_id task_version kind day position input_signature payload_json payload_sha256 created_at'),
    'public_snapshots': ('agent_public_plan_snapshots', 'snapshot_id run_id task_id task_version state_revision payload_json payload_sha256 created_at'),
    'run_cancellations': ('agent_run_cancellations', 'run_id user_id conversation_id requested_at'),
    'commands': ('agent_commands', 'user_id command_id request_hash claim_token owner_epoch status conversation_id run_id result_hash error_code created_at updated_at'),
    'job_receipts': ('agent_job_receipts', 'job_id user_id owner_epoch status created_at started_at completed_at'),
    'job_commands': ('agent_job_commands', 'job_id user_id command_id request_hash'),
    'job_cancellations': ('agent_job_cancellations', 'job_id user_id command_id requested_at'),
    'owners': ('agent_run_owners', 'owner_epoch protocol_version host_key lease_key created_at'),
}


def legacy_execution_probe(database):
    """Fail closed on unavailable/unknown state; never read or return user values."""
    observed = {key: 'unknown' for key in _TABLES}
    unknown_objects = None
    database_observation = 'unavailable'
    try:
        if not isinstance(database, (str, Path)) or not str(database):
            raise ValueError('explicit database path required')
        uri = Path(database).resolve().as_uri() + '?mode=ro'
        with closing(sqlite3.connect(uri, uri=True, timeout=0.2)) as conn:
            conn.execute('PRAGMA query_only=ON')
            conn.execute('PRAGMA trusted_schema=OFF')
            conn.execute('BEGIN')
            rows = conn.execute("SELECT lower(name),type,sql FROM sqlite_schema WHERE lower(substr(name,1,6))='agent_' AND type IN ('table','view') ORDER BY lower(name) LIMIT 64").fetchall()
            objects = {row[0]: row[1:] for row in rows}
            known = {value[0] for value in _TABLES.values()}
            unknown_objects = bool(set(objects) - known)
            database_observation = 'incomplete_read_only_snapshot'
            for key, (table, columns) in _TABLES.items():
                if table not in objects:
                    observed[key] = 'absent'
                    continue
                kind, sql = objects[table]
                if kind != 'table' or not isinstance(sql, str) or re.match(r'CREATE\s+TABLE\b', sql, re.I) is None:
                    continue
                present = {row[1] for row in conn.execute('PRAGMA table_info("' + table + '")')}
                if not set(columns.split()).issubset(present):
                    continue
                observed[key] = 'present' if conn.execute('SELECT 1 FROM "' + table + '" LIMIT 1').fetchone() else 'empty'
            database_observation = 'read_only_snapshot'
    except (OSError, sqlite3.Error, ValueError, TypeError):
        # A missing file is unknown. Never create a database or expose its path/error.
        pass
    if 'present' in observed.values():
        status, reason = 'blocked', 'durable_protocol_data_present'
    elif unknown_objects is not False or 'unknown' in observed.values() or database_observation != 'read_only_snapshot':
        status, reason = 'unknown', 'protocol_state_unknown'
    else:
        status, reason = 'no_recorded_protocol_data', 'no_recorded_protocol_data'
    return {
        'schema_version': 1,
        'target_execution_protocol': 'legacy_without_durable_execution',
        'status': status,
        'reason': reason,
        'protocol_data': observed,
        'unknown_protocol_objects': unknown_objects,
        'database_observation': database_observation,
        'observation_scope': 'durable_execution_protocol_presence',
        'point_in_time': True,
        'writers_quiesced': False,
        'legacy_start_authorized': False,
    }


class LegacyExecutionStartBlocked(RuntimeError):
    """A fixed public refusal, without database paths or private diagnostics."""

    def __init__(self, *, protocol_data_present):
        self.code = ('LEGACY_EXECUTION_PROTOCOL_BLOCKED' if protocol_data_present
                     else 'LEGACY_EXECUTION_PROTOCOL_UNKNOWN')
        super().__init__(self.code)


def reject_incompatible_legacy_start(database):
    """Veto this startup on present/unknown data; absence is not a release permit.

    Only the reviewed legacy entry calls this. It does not quiesce writers,
    initialize a database, or establish compatibility for a durable executor.
    """
    report = legacy_execution_probe(database)
    if report['status'] != 'no_recorded_protocol_data':
        raise LegacyExecutionStartBlocked(protocol_data_present=report['status'] == 'blocked') from None
