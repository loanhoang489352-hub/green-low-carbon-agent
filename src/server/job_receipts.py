"""Durable polling-job admissions, without executable payloads or result copies."""
from contextlib import closing, contextmanager
from pathlib import Path
import re
import sqlite3

from server.errors import APIError


_SCHEMA = '''CREATE TABLE IF NOT EXISTS agent_job_receipts (
 job_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, owner_epoch TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('accepted','running','done','failed','cancelled')),
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 started_at TEXT, completed_at TEXT
);'''


class JobReceiptUnavailable(APIError):
    def __init__(self):
        super().__init__('DEPENDENCY_DOWN', '本轮接收回执暂时无法保存或核验，请查看对话记录后再操作。')


def unavailable():
    return JobReceiptUnavailable()


class JobReceiptStore:
    def __init__(self, state_store, *, owner_epoch=None):
        from agent.run_journal import OWNER_EPOCH
        self.store = state_store
        self.owner_epoch = OWNER_EPOCH if owner_epoch is None else owner_epoch

    @contextmanager
    def connection(self):
        try:
            with closing(self.store._connect()) as conn:
                conn.row_factory = sqlite3.Row
                conn.executescript(_SCHEMA)
                yield conn
        except (OSError, sqlite3.Error):
            raise unavailable() from None

    def accept(self, user_id, job_id, command=None):
        link = None
        if command is not None:
            from agent.job_admissions import command_fields
            try:
                link = command_fields(command)
            except ValueError:
                raise unavailable() from None
        with self.connection() as conn:
            from agent.run_ownership import register_owner
            register_owner(conn, self.owner_epoch)
            if link is not None:
                from agent.job_admissions import LINK_SCHEMA
                from agent.job_cancellation import SCHEMA as CANCELLATION_SCHEMA
                conn.executescript(LINK_SCHEMA + CANCELLATION_SCHEMA)
            conn.execute('BEGIN IMMEDIATE')
            conn.execute('INSERT INTO agent_job_receipts(job_id,user_id,owner_epoch,status) VALUES(?,?,?,\'accepted\')',
                         (job_id, str(user_id), self.owner_epoch))
            if link is not None:
                conn.execute('INSERT INTO agent_job_commands(job_id,user_id,command_id,request_hash) VALUES(?,?,?,?)',
                             (job_id, str(user_id), *link))
            conn.commit()

    def cancel_requested(self, user_id, job_id):
        from agent.job_cancellation import requested_for_job
        try:
            with closing(sqlite3.connect(self.store.path.resolve().as_uri()+'?mode=ro', uri=True, timeout=2)) as conn:
                conn.row_factory = sqlite3.Row
                conn.execute('PRAGMA query_only=ON')
                conn.execute('BEGIN')
                return requested_for_job(conn, user_id, job_id)
        except (OSError, sqlite3.Error, ValueError):
            raise unavailable() from None

    def running(self, user_id, job_id):
        with self.connection() as conn:
            result = conn.execute("UPDATE agent_job_receipts SET status='running',started_at=CURRENT_TIMESTAMP WHERE job_id=? AND user_id=? AND owner_epoch=? AND status='accepted'",
                                  (job_id, str(user_id), self.owner_epoch))
            if result.rowcount != 1:
                raise unavailable()
            conn.commit()

    def finish(self, user_id, job_id, status):
        if status not in ('done', 'failed', 'cancelled'):
            raise unavailable()
        with self.connection() as conn:
            result = conn.execute("UPDATE agent_job_receipts SET status=?,completed_at=CURRENT_TIMESTAMP WHERE job_id=? AND user_id=? AND owner_epoch=? AND status IN ('accepted','running')",
                                  (status, job_id, str(user_id), self.owner_epoch))
            if result.rowcount != 1:
                raise unavailable()
            conn.commit()

    def read(self, user_id, job_id):
        """Read an existing receipt only; never initialize an agent or database."""
        path = Path(self.store.path)
        if (not isinstance(job_id, str) or re.fullmatch(r'[A-Za-z0-9_-]{32}', job_id) is None
                or not path.is_file()):
            return None
        try:
            with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=2)) as conn:
                conn.row_factory = sqlite3.Row
                conn.execute('PRAGMA query_only=ON')
                conn.execute('BEGIN')
                if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='agent_job_receipts'").fetchone() is None:
                    return None
                record = conn.execute('SELECT status,owner_epoch FROM agent_job_receipts WHERE job_id=? AND user_id=?',
                                      (job_id, str(user_id))).fetchone()
                if record is None:
                    return None
                state = record['status']
                if state in ('accepted', 'running'):
                    from agent.run_ownership import owner_state
                    with owner_state(conn, record['owner_epoch']) as owner:
                        state = 'interrupted' if owner == 'exited' else 'unavailable'
                messages = {
                    'interrupted': ('JOB_INTERRUPTED', '服务在本轮结束前退出，本轮不会自动重试。请查看对话记录后重新发送明确请求。'),
                    'unavailable': ('JOB_STATE_UNAVAILABLE', '当前无法读取本轮的内存状态，请查看对话记录；不会自动重复执行。'),
                    'done': ('JOB_RESULT_UNAVAILABLE', '本轮已结束，临时结果已不可取，请查看对话记录。'),
                    'failed': ('JOB_FAILED', '本轮未能完成，请查看对话记录后再操作。'),
                    'cancelled': (None, None),
                }
                if state not in messages:
                    raise unavailable()
                code, message = messages[state]
                receipt = {'state': state, 'business_replayed': False}
                if state == 'interrupted':
                    receipt['resume_mode'] = 'new_explicit_turn'
                return {'job_id': job_id, 'status': 'cancelled' if state == 'cancelled' else 'failed',
                        'queued': False, 'cursor': 0, 'events': [], 'result': None,
                        'error': {'code': code, 'message': message} if code else None,
                        'receipt': receipt}
        except (OSError, sqlite3.Error):
            raise unavailable() from None


def create_job_receipt_store():
    from agent.routing.demand import DialogueStateStore
    return JobReceiptStore(DialogueStateStore())
