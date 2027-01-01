"""Durable, minimal execution metadata in the task-state database.

Raw prompts, profiles, raw provider results and exception messages are not accepted.
Public observations use a separate bounded, strictly normalized projection.
This journal never replays commands; interruption requires a local exit proof.
"""
from contextlib import ExitStack, closing, contextmanager
import json
import math
import os
import re
import sqlite3
from pathlib import Path
from threading import Lock, get_ident
from uuid import uuid4

from agent.routing.state_version import StateConflict
from agent.run_cancellation import SCHEMA as CANCELLATION_SCHEMA


OWNER_EPOCH = uuid4().hex
_TERMINAL = {"done", "partial", "waiting_user", "failed", "cancelled", "conflicted"}
_ERRORS = {"STATE_CONFLICT", "RUN_DEADLINE", "MODEL_CALL_BUDGET", "TOOL_CALL_BUDGET",
           "CANCELLED", "ERROR", "RUN_JOURNAL_UNAVAILABLE", "LLM_WAIT_TIMEOUT", "LLM_CAPACITY"}
_STEPS = {"profile", "memory", "intent", "plan", "review", "energy_planning", "travel_planning",
          "llm", "tool", "rag", "done", "react", "location", "recommendations", "template", "skill", "command"}
_STATUSES = {"running", "done", "waiting_user", "error", "partial", "skipped", "cancelled"}
_SCHEMA = """
CREATE TABLE IF NOT EXISTS agent_runs (
 run_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, conversation_id TEXT NOT NULL,
 owner_epoch TEXT NOT NULL, status TEXT NOT NULL, error_code TEXT,
 budget_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS agent_run_steps (
 run_id TEXT NOT NULL, step_index INTEGER NOT NULL, step_id TEXT NOT NULL,
 category TEXT NOT NULL, status TEXT NOT NULL, duration_ms REAL,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 PRIMARY KEY(run_id,step_index)
);
CREATE TABLE IF NOT EXISTS agent_state_commits (
 run_id TEXT NOT NULL, state_revision INTEGER NOT NULL, guarded INTEGER NOT NULL,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(run_id,state_revision)
);
CREATE INDEX IF NOT EXISTS idx_agent_runs_owner ON agent_runs(user_id,conversation_id,status);
CREATE TABLE IF NOT EXISTS agent_run_observations (
 observation_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, task_id TEXT NOT NULL,
 task_version INTEGER NOT NULL, kind TEXT NOT NULL, day INTEGER NOT NULL,
 position INTEGER NOT NULL, input_signature TEXT NOT NULL,
 payload_json TEXT NOT NULL, payload_sha256 TEXT NOT NULL,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_agent_observations_run ON agent_run_observations(run_id);
CREATE TABLE IF NOT EXISTS agent_public_plan_snapshots (
 snapshot_id TEXT PRIMARY KEY, run_id TEXT NOT NULL UNIQUE, task_id TEXT NOT NULL,
 task_version INTEGER NOT NULL, state_revision INTEGER NOT NULL,
 payload_json TEXT NOT NULL, payload_sha256 TEXT NOT NULL,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
""" + CANCELLATION_SCHEMA


class RunJournalUnavailable(RuntimeError):
    code = "RUN_JOURNAL_UNAVAILABLE"

    def __init__(self):
        super().__init__("运行记录暂时无法保存，本轮未发布完成状态。")


def _budget(value):
    result = {}
    for key in ("model_calls", "max_model_calls", "tool_calls", "max_tool_calls", "provider_attempts", "llm_transport_attempts", "llm_in_flight", "llm_streams_in_flight", "llm_async_in_flight", "tool_in_flight"):
        number = value.get(key)
        if type(number) is int and number >= 0:
            result[key] = number
    if 'tool_in_flight' in result:
        if value.get('tool_wait_scope') == 'bound_tool_runtime_futures':
            result['tool_wait_scope'] = 'bound_tool_runtime_futures'
            result['tool_count_observed_at'] = 'snapshot_creation'
        else:
            result.pop('tool_in_flight')
    if ('model_calls' in result and
            value.get('model_call_scope') == 'domain_reservations_and_configured_native_entries'):
        result['model_call_scope'] = 'domain_reservations_and_configured_native_entries'
    if 'provider_attempts' in result:
        result['provider_attempt_scope'] = 'travel_http_hooks'
    if 'llm_transport_attempts' in result:
        result['llm_transport_scope'] = 'configured_client_hooks_including_auth'
    if 'llm_in_flight' in result and value.get('llm_wait_scope') == 'bound_sync_client_operations':
        result['llm_wait_scope'] = 'bound_sync_client_operations'
    if 'llm_streams_in_flight' in result and value.get('llm_stream_scope') == 'bound_sdk_stream_lifecycles':
        result['llm_stream_scope'] = 'bound_sdk_stream_lifecycles'
    if 'llm_async_in_flight' in result and value.get('llm_async_scope') == 'bound_openai_async_operations':
        result['llm_async_scope'] = 'bound_openai_async_operations'
    seconds = value.get("timeout_seconds")
    if type(seconds) in (int, float) and math.isfinite(seconds) and seconds >= 0:
        result["timeout_seconds"] = seconds
    if type(value.get("deadline_exceeded")) is bool:
        result["deadline_exceeded"] = value["deadline_exceeded"]
    stop = value.get('stop_code')
    if type(stop) is str and stop in {'MODEL_CALL_BUDGET', 'TOOL_CALL_BUDGET', 'RUN_DEADLINE', 'CANCELLED', 'LLM_WAIT_TIMEOUT', 'LLM_CAPACITY'}:
        result['stop_code'] = stop
    result["deadline_mode"] = "cooperative"
    return json.dumps(result, separators=(",", ":"))


class RunJournal:
    def __init__(self, state_store, *, owner_epoch=OWNER_EPOCH):
        self.store = state_store
        self.path_key = os.path.normcase(str(Path(state_store.path).resolve()))
        self.owner_epoch = owner_epoch
        self._schema_ready = False
        self._schema_lock = Lock()
        self._reader = None
        self._step_writer = None
        self._reader_owner = None

    def bind_reader(self):
        # Only a bound request owns a persistent handle, never a standalone journal.
        self._reader_owner = get_ident()

    def close_reader(self):
        self._reader_owner = None
        if self._step_writer is not None:
            self._step_writer.close()
            self._step_writer = None
        if self._reader is not None:
            self._reader.close()
            self._reader = None

    def _check_reader(self, user_id, conversation_id, run_id):
        from agent.run_cancellation import cancellation_on_connection, RunCancellationUnavailable
        path = Path(self.store.path)
        stat = path.stat()
        identity = stat.st_dev, stat.st_ino
        if self._reader is None:
            self._reader = sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True, timeout=2)
            self._reader.execute('PRAGMA query_only=ON')
            self._reader_identity = identity
        elif self._reader_identity != identity:
            raise RunCancellationUnavailable()
        self._reader.execute('BEGIN')
        try:
            return cancellation_on_connection(self._reader, user_id, conversation_id, run_id)
        finally:
            self._reader.rollback()

    @contextmanager
    def _connection(self):
        try:
            with closing(self.store._connect()) as conn:
                if not self._schema_ready:
                    with self._schema_lock:
                        if not self._schema_ready:
                            conn.executescript(_SCHEMA)
                            self._schema_ready = True
                yield conn
        except (OSError, sqlite3.Error):
            raise RunJournalUnavailable() from None

    def start(self, run_id, user_id, conversation_id):
        with self._connection() as conn:
            from agent.run_ownership import register_owner
            register_owner(conn, self.owner_epoch)
            if conn.execute('SELECT 1 FROM agent_runs WHERE run_id=?', (run_id,)).fetchone():
                raise StateConflict()
        self.reconcile_interrupted(user_id, conversation_id)
        with self._connection() as conn:
            cursor = conn.execute(
                "INSERT INTO agent_runs(run_id,user_id,conversation_id,owner_epoch,status) VALUES(?,?,?,?,'running') ON CONFLICT(run_id) DO NOTHING",
                (run_id, str(user_id), str(conversation_id), self.owner_epoch))
            if cursor.rowcount != 1:
                raise StateConflict()
            conn.commit()

    def reconcile_interrupted(self, user_id, conversation_id, *, limit=20):
        """Bounded same-session archival, never a retry or state/artifact rollback."""
        from agent.run_ownership import owner_state
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError('invalid interruption limit')
        changed = 0
        states = {}
        with self._connection() as conn, ExitStack() as proofs:
            conn.execute('BEGIN IMMEDIATE')
            rows = conn.execute("SELECT run_id,owner_epoch FROM agent_runs WHERE user_id=? AND conversation_id=? AND status='running' AND owner_epoch<>? ORDER BY created_at,run_id LIMIT ?",
                                (str(user_id), str(conversation_id), self.owner_epoch, limit)).fetchall()
            commands = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='agent_commands'").fetchone()
            for run_id, epoch in rows:
                if epoch not in states:
                    states[epoch] = proofs.enter_context(owner_state(conn, epoch))
                state = states[epoch]
                if state != 'exited':
                    continue
                cursor = conn.execute("UPDATE agent_runs SET status='interrupted',error_code='OWNER_EXITED',updated_at=CURRENT_TIMESTAMP WHERE run_id=? AND user_id=? AND conversation_id=? AND owner_epoch=? AND status='running'",
                                     (run_id, str(user_id), str(conversation_id), epoch))
                changed += cursor.rowcount
                if commands:
                    conn.execute("UPDATE agent_commands SET status='interrupted',error_code='OWNER_EXITED',updated_at=CURRENT_TIMESTAMP WHERE run_id=? AND user_id=? AND conversation_id=? AND owner_epoch=? AND status='claimed'",
                                 (run_id, str(user_id), str(conversation_id), epoch))
            conn.commit()
        return changed

    def _require_running(self, conn, run_id, user_id, conversation_id):
        row = conn.execute("SELECT 1 FROM agent_runs WHERE run_id=? AND user_id=? AND conversation_id=? AND owner_epoch=? AND status='running'",
                           (run_id, str(user_id), str(conversation_id), self.owner_epoch)).fetchone()
        if row is None:
            raise StateConflict()
        self.check_cancellation(run_id, user_id, conversation_id, conn=conn)

    def check_cancellation(self, run_id, user_id, conversation_id, *, conn=None):
        from agent.run_cancellation import cancellation_requested, cancellation_on_connection, RunCancellationUnavailable
        try:
            if conn is not None:
                requested = cancellation_on_connection(conn, user_id, conversation_id, run_id)
            elif self._reader_owner == get_ident():
                requested = self._check_reader(user_id, conversation_id, run_id)
            else:
                requested = cancellation_requested(self.store.path, user_id, conversation_id, run_id)
        except (RunCancellationUnavailable, sqlite3.Error, OSError):
            raise RunJournalUnavailable() from None
        if requested:
            from agent.trace import JobCancelled
            raise JobCancelled()

    def append_observation(self, run_id, user_id, conversation_id, *, task_id, task_version, event):
        from agent.travel.observations import encode_observation, MAX_RECORDS, MAX_RUN_BYTES
        from agent.run_context import current_run
        context = current_run()
        if context is not None:
            context.assert_owner(user_id, conversation_id)
            if context.run_id != run_id or context.journal is not self:
                raise StateConflict()
            context.checkpoint()
        try:
            record = encode_observation(task_id, task_version, event, run_id=run_id)
        except (ValueError, TypeError, KeyError, OverflowError):
            raise RunJournalUnavailable() from None
        identity = f'{run_id}:travel:{record["kind"]}:{record["day"]}:{record["position"]}'
        with self._connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            self._require_running(conn, run_id, user_id, conversation_id)
            row = conn.execute('SELECT state FROM dialogue_state WHERE user_id=? AND conversation_id=?',
                               (str(user_id), str(conversation_id))).fetchone()
            try:
                state = json.loads(row[0]) if row else {}
                task = (state.get('task_envelopes') or {}).get('travel') or {}
            except (ValueError, TypeError, AttributeError):
                raise StateConflict() from None
            if (state.get('active_domain') != 'travel' or task.get('status') != 'active'
                    or task.get('user_id') != str(user_id) or task.get('conversation_id') != str(conversation_id)
                    or task.get('task_id') != task_id or type(task.get('version')) is not int
                    or task['version'] != task_version):
                raise StateConflict()
            columns = ('task_id', 'task_version', 'kind', 'day', 'position', 'input_signature', 'payload_json', 'payload_sha256')
            previous = conn.execute('SELECT '+','.join(columns)+' FROM agent_run_observations WHERE observation_id=?',
                                    (identity,)).fetchone()
            values = tuple(record[key] for key in columns)
            if previous is not None:
                if tuple(previous) != values:
                    raise StateConflict()
                if context is not None:
                    context.checkpoint()
                conn.commit()
                return identity
            count, size = conn.execute('SELECT COUNT(*),COALESCE(SUM(length(CAST(payload_json AS BLOB))),0) FROM agent_run_observations WHERE run_id=?',
                                       (run_id,)).fetchone()
            if count >= MAX_RECORDS or size + len(record['payload_json'].encode('utf-8')) > MAX_RUN_BYTES:
                raise RunJournalUnavailable()
            conn.execute('INSERT INTO agent_run_observations(observation_id,run_id,'+','.join(columns)+') VALUES(?,?,?,?,?,?,?,?,?,?)',
                         (identity, run_id, *values))
            if context is not None:
                context.checkpoint()
            conn.commit()
        return identity

    def observations(self, user_id, conversation_id, run_id, *, limit=32):
        """Read scoped public evidence only; never creates a database or schema."""
        from agent.travel.observations import decode_observation, MAX_RECORDS
        if type(limit) is not int or not 1 <= limit <= MAX_RECORDS:
            raise ValueError('invalid observation query limit')
        path = Path(self.store.path)
        if not path.is_file():
            return []
        try:
            with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True, timeout=2)) as conn:
                conn.row_factory = sqlite3.Row
                conn.execute('PRAGMA query_only=ON')
                conn.execute('BEGIN')
                if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='agent_run_observations'").fetchone():
                    return []
                rows = conn.execute('SELECT o.* FROM agent_run_observations o JOIN agent_runs r ON o.run_id=r.run_id WHERE r.run_id=? AND r.user_id=? AND r.conversation_id=? ORDER BY o.day,o.kind,o.position LIMIT ?',
                                    (run_id, str(user_id), str(conversation_id), limit)).fetchall()
                return [decode_observation(dict(row)) for row in rows]
        except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, OverflowError):
            raise RunJournalUnavailable() from None

    def compare_observations(self, user_id, conversation_id, left_run_id, right_run_id):
        """Compare acquired evidence only; missing records never imply plan deletion."""
        from agent.travel.observation_comparison import read_comparison
        return read_comparison(self.store.path, user_id, conversation_id, left_run_id, right_run_id)

    def record_state_commit(self, conn, *, path, run_id, user_id, conversation_id, revision, guarded):
        if os.path.normcase(str(Path(path).resolve())) != self.path_key:
            raise StateConflict()
        self._require_running(conn, run_id, user_id, conversation_id)
        conn.execute("INSERT INTO agent_state_commits(run_id,state_revision,guarded) VALUES(?,?,?)",
                     (run_id, revision, int(guarded)))

    def record_public_plan(self, conn, *, path, run_id, user_id, conversation_id, revision, guarded):
        from agent.run_context import current_run
        from agent.travel.public_plan import project_task, encode_snapshot, load_acquisitions
        context = current_run()
        database = next((row[2] for row in conn.execute('PRAGMA database_list') if row[1] == 'main'), '')
        if (not guarded or not conn.in_transaction or context is None or context.journal is not self
                or context.run_id != run_id or os.path.normcase(str(Path(path).resolve())) != self.path_key
                or not database or os.path.normcase(str(Path(database).resolve())) != self.path_key):
            raise StateConflict()
        context.assert_owner(user_id, conversation_id);context.checkpoint()
        self._require_running(conn, run_id, user_id, conversation_id)
        row = conn.execute('SELECT state,revision FROM dialogue_state WHERE user_id=? AND conversation_id=?',
                           (str(user_id), str(conversation_id))).fetchone()
        try:
            state = json.loads(row[0]) if row else {};task = (state.get('task_envelopes') or {}).get('travel') or {}
        except (ValueError,TypeError,AttributeError):
            raise StateConflict() from None
        if (row is None or row[1] != revision or state.get('active_domain') != 'travel' or task.get('status') != 'active'
                or task.get('user_id') != str(user_id) or task.get('conversation_id') != str(conversation_id)):
            raise StateConflict()
        if conn.execute('SELECT 1 FROM agent_state_commits WHERE run_id=? AND state_revision=? AND guarded=1',
                        (run_id,revision)).fetchone() is None:
            raise RunJournalUnavailable()
        try:
            acquisitions = load_acquisitions(conn, run_id)
            payload = project_task(task, acquisitions, run_id)
            record = encode_snapshot(run_id, task['task_id'], task['version'], revision, payload)
            columns = ('snapshot_id','run_id','task_id','task_version','state_revision','payload_json','payload_sha256')
            previous = conn.execute('SELECT '+','.join(columns)+' FROM agent_public_plan_snapshots WHERE run_id=?',(run_id,)).fetchone()
            values = tuple(record[key] for key in columns)
            if previous is not None:
                if tuple(previous) != values:raise StateConflict()
            else:
                conn.execute('INSERT INTO agent_public_plan_snapshots('+','.join(columns)+') VALUES(?,?,?,?,?,?,?)', values)
        except (OSError,sqlite3.Error,ValueError,TypeError,KeyError,OverflowError,AttributeError):
            raise RunJournalUnavailable() from None
        context.checkpoint()
        return record['snapshot_id']

    def public_plan(self, user_id, conversation_id, run_id):
        """Read final public state only; response delivery remains unknown."""
        from agent.travel.public_plan import read_snapshot
        return read_snapshot(self.store.path, user_id, conversation_id, run_id)

    def compare_public_plans(self, user_id, conversation_id, left_run_id, right_run_id):
        """Compare committed public snapshots, without inferring delivery or deletion."""
        from agent.travel.public_plan_comparison import read_comparison
        return read_comparison(self.store.path, user_id, conversation_id, left_run_id, right_run_id)

    @contextmanager
    def _step_connection(self):
        if self._reader_owner != get_ident():
            with self._connection() as conn:
                yield conn
            return
        try:
            if self._step_writer is None:
                self._step_writer = self.store._connect()
            yield self._step_writer
        except (OSError, sqlite3.Error):
            raise RunJournalUnavailable() from None
        finally:
            if self._step_writer is not None and self._step_writer.in_transaction:
                self._step_writer.rollback()

    def step(self, run_id, user_id, conversation_id, entry):
        index = entry.get("id")
        if type(index) is not int or not 0 <= index < 1024:
            raise ValueError("invalid journal step index")
        category = entry.get("step") if entry.get("step") in _STEPS else "other"
        status = entry.get("status") if entry.get("status") in _STATUSES else "unknown"
        duration = entry.get("duration_ms")
        duration = duration if type(duration) in (int, float) and math.isfinite(duration) and 0 <= duration <= 1e9 else None
        with self._step_connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            self._require_running(conn, run_id, user_id, conversation_id)
            cursor = conn.execute("""INSERT INTO agent_run_steps(run_id,step_index,step_id,category,status,duration_ms)
                SELECT ?,?,?,?,?,? FROM agent_runs
                WHERE run_id=? AND user_id=? AND conversation_id=? AND owner_epoch=? AND status='running'
                ON CONFLICT(run_id,step_index) DO UPDATE SET
                category=excluded.category,status=excluded.status,duration_ms=excluded.duration_ms,updated_at=CURRENT_TIMESTAMP""",
                (run_id, index, run_id + ':' + str(index), category, status, duration,
                 run_id, str(user_id), str(conversation_id), self.owner_epoch))
            if cursor.rowcount != 1:
                raise StateConflict()
            conn.commit()

    def finish(self, run_id, user_id, conversation_id, *, status, budget, error_code=None,
               command=None, before_commit=None):
        if status not in _TERMINAL:
            raise ValueError("invalid journal terminal status")
        if command is not None:
            from agent.commands import CommandConflict
            if (status not in ('done', 'partial', 'waiting_user') or not isinstance(command, dict)
                    or any(command.get(key) != value for key,value in (
                        ('user_id',str(user_id)),('conversation_id',str(conversation_id)),
                        ('run_id',run_id),('owner_epoch',self.owner_epoch)))
                    or any(not isinstance(command.get(key),str) or re.fullmatch(pattern,command[key]) is None
                           for key,pattern in (('command_id',r'[a-f0-9]{32}'),('claim_token',r'[a-f0-9]{32}'),
                                               ('request_hash',r'[a-f0-9]{64}'),('result_hash',r'[a-f0-9]{64}')))):
                raise CommandConflict()
        code = error_code if error_code in _ERRORS else ("ERROR" if error_code else None)
        with self._connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            if status in ('done', 'partial', 'waiting_user'):
                self._require_running(conn, run_id, user_id, conversation_id)
            cursor = conn.execute("UPDATE agent_runs SET status=?,budget_json=?,error_code=?,updated_at=CURRENT_TIMESTAMP WHERE run_id=? AND user_id=? AND conversation_id=? AND owner_epoch=? AND status='running'",
                         (status, _budget(budget), code, run_id, str(user_id), str(conversation_id), self.owner_epoch))
            if cursor.rowcount != 1:
                raise StateConflict()
            if command is not None:
                cursor = conn.execute("""UPDATE agent_commands SET status=?,result_hash=?,updated_at=CURRENT_TIMESTAMP
                    WHERE user_id=? AND command_id=? AND claim_token=? AND request_hash=? AND owner_epoch=?
                    AND run_id=? AND conversation_id=? AND status='claimed' AND (result_hash IS NULL OR result_hash=?)""",
                    (status,command['result_hash'],str(user_id),command['command_id'],command['claim_token'],
                     command['request_hash'],self.owner_epoch,run_id,str(conversation_id),command['result_hash']))
                if cursor.rowcount != 1:
                    raise CommandConflict()
            if before_commit is not None:
                before_commit()
            conn.commit()

    def get(self, user_id, conversation_id, run_id):
        with self._connection() as conn:
            conn.row_factory = sqlite3.Row
            conn.execute('BEGIN')
            row = conn.execute("SELECT * FROM agent_runs WHERE run_id=? AND user_id=? AND conversation_id=?",
                               (run_id, str(user_id), str(conversation_id))).fetchone()
            if row is None:
                return None
            result = dict(row)
            result['budget'] = json.loads(result.pop('budget_json'))
            result['steps'] = [dict(item) for item in conn.execute(
                "SELECT step_id,step_index,category,status,duration_ms FROM agent_run_steps WHERE run_id=? ORDER BY step_index", (run_id,))]
            result['state_commits'] = [dict(item) for item in conn.execute(
                "SELECT state_revision,guarded FROM agent_state_commits WHERE run_id=? ORDER BY state_revision", (run_id,))]
            return result

    def list_unfinished(self, user_id, conversation_id, *, limit=20):
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("invalid journal query limit")
        with self._connection() as conn:
            rows = conn.execute("SELECT run_id,owner_epoch,created_at FROM agent_runs WHERE user_id=? AND conversation_id=? AND status='running' ORDER BY created_at,run_id LIMIT ?",
                                (str(user_id), str(conversation_id), limit)).fetchall()
        return [{"run_id": row[0], "owner_epoch": row[1], "created_at": row[2],
                 "requires_owner_verification": True} for row in rows]
