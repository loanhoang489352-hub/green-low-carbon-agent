"""Evidence-gated, account-scoped long-term memory records.

Legacy raw memories are intentionally not imported. Procedural rules require an
external evaluation receipt, so a single dialogue cannot change agent policy.
"""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from contextlib import contextmanager, closing

import paths

KINDS = frozenset({'semantic', 'episodic', 'procedural'})
_CHAT_SOURCE = re.compile(r'conversation:([0-9a-f]{24})(?::([0-9a-f]{64}))?')
STATUSES = frozenset({'active', 'superseded', 'forgotten'})
_FIELD_CUES = {
    'family_size': ('家庭人数', '家里几人', '一家几口', '家有几口', '几口人'),
    'home_size_sqm': ('房屋面积', '住房面积', '居住面积', '房子面积', '平米', '平方米'),
    'monthly_electricity_bill': ('电费', '用电', '电量', '节电'),
    'monthly_water_bill': ('水费', '用水', '节水'),
    'monthly_gas_bill': ('燃气费', '用气', '燃气'),
    'appliances': ('家电', '电器', '空调', '冰箱', '热水器'),
    'commute_mode': ('通勤方式', '上班出行', '通勤'),
    'commute_distance_km': ('通勤距离', '上班距离', '通勤'),
    'region': ('城市', '地区', '所在地', '住在'),
}


class StructuredMemory:
    def __init__(self, db_path: str | Path | None = None):
        self.path = Path(paths.LONG_TERM_MEMORY_DB if db_path is None else db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS structured_memories (
                user_id TEXT NOT NULL, kind TEXT NOT NULL, memory_key TEXT NOT NULL,
                value_json TEXT NOT NULL, source_ref TEXT NOT NULL,
                source_updated_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                confidence REAL NOT NULL, scope TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'active', version INTEGER NOT NULL DEFAULT 1,
                PRIMARY KEY (user_id, kind, memory_key))''')
            db.execute('CREATE INDEX IF NOT EXISTS idx_structured_memory_scope '
                       'ON structured_memories(user_id,kind,status,updated_at)')

    @contextmanager
    def _connect(self):
        with closing(sqlite3.connect(self.path, timeout=5)) as db:
            db.execute('PRAGMA busy_timeout=5000')
            db.execute('PRAGMA journal_mode=WAL')
            with db:
                yield db

    def upsert(self, *, user_id: str, kind: str, key: str, value: dict,
               source_ref: str, source_updated_at: str, confidence: float,
               scope: str = 'user', evaluation_ref: str | None = None) -> int:
        if (not user_id or not key or kind not in KINDS or not isinstance(value, dict)
                or not value or not source_ref or not source_updated_at
                or not 0.8 <= confidence <= 1.0 or scope != 'user'):
            raise ValueError('unverified memory record')
        if kind == 'procedural':
            raise ValueError('procedural rules must pass the ExperienceStore holdout gate')
        if kind == 'episodic' and not {'task', 'outcome', 'evidence'} <= value.keys():
            raise ValueError('episodic memory requires task, outcome and evidence')
        if kind == 'semantic' and not {'field', 'value'} <= value.keys():
            raise ValueError('semantic memory requires field and value')
        try:
            source_time = datetime.fromisoformat(source_updated_at.replace('Z', '+00:00'))
        except ValueError as error:
            raise ValueError('memory source timestamp must be ISO 8601') from error
        if source_time.tzinfo is None:
            source_time = source_time.replace(tzinfo=datetime.now().astimezone().tzinfo)
        source_updated_at = source_time.astimezone(timezone.utc).isoformat()
        payload = dict(value)
        if evaluation_ref:
            payload['evaluation_ref'] = evaluation_ref
        encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
        if len(encoded.encode('utf-8')) > 2048 or len(source_ref) > 160 or len(key) > 128:
            raise ValueError('memory record too large')
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as db:
            source = _CHAT_SOURCE.fullmatch(source_ref) if kind == 'semantic' else None
            if source:
                # Serialize with withdrawal. A stale worker can finish before the
                # purge or wait and reject its batch, never reinsert after a purge.
                db.execute('BEGIN IMMEDIATE')
                if (db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='withdrawn_chat_sources'").fetchone()
                        and db.execute('SELECT 1 FROM withdrawn_chat_sources WHERE user_id=? AND digest=?',
                                       (user_id, source[2] or source[1])).fetchone()):
                    raise ValueError('withdrawn conversation source')
            db.execute('''INSERT INTO structured_memories
                (user_id,kind,memory_key,value_json,source_ref,source_updated_at,
                 updated_at,confidence,scope,status,version)
                VALUES (?,?,?,?,?,?,?,?,?,'active',1)
                ON CONFLICT(user_id,kind,memory_key) DO UPDATE SET
                value_json=excluded.value_json, source_ref=excluded.source_ref,
                source_updated_at=excluded.source_updated_at,
                updated_at=excluded.updated_at, confidence=excluded.confidence,
                status='active',version=structured_memories.version+1
                WHERE excluded.source_updated_at > structured_memories.source_updated_at''',
                (user_id, kind, key, encoded, source_ref, source_updated_at,
                 now, confidence, scope))
            return db.execute('SELECT version FROM structured_memories WHERE user_id=? AND kind=? AND memory_key=?',
                              (user_id, kind, key)).fetchone()[0]

    def withdraw_chat_sources(self, user_id: str, digests: set[str]) -> None:
        """Invalidate only matching conversation-derived facts, retaining no plaintext."""
        if not user_id or not digests:
            return
        with self._connect() as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('''CREATE TABLE IF NOT EXISTS withdrawn_chat_sources (
                user_id TEXT NOT NULL, digest TEXT NOT NULL, PRIMARY KEY(user_id,digest))''')
            db.executemany('INSERT OR IGNORE INTO withdrawn_chat_sources VALUES(?,?)',
                           [(user_id, item) for item in digests])
            rows = db.execute("SELECT memory_key,source_ref FROM structured_memories "
                              "WHERE user_id=? AND kind='semantic' AND status='active' "
                              "AND source_ref LIKE 'conversation:%'", (user_id,)).fetchall()
            now = datetime.now(timezone.utc).isoformat()
            for key, ref in rows:
                source = _CHAT_SOURCE.fullmatch(ref)
                if source and (source[2] or source[1]) in digests:
                    db.execute("""UPDATE structured_memories SET status='forgotten',
                        value_json='{}',source_ref='redacted',updated_at=?,version=version+1
                        WHERE user_id=? AND kind='semantic' AND memory_key=?""", (now, user_id, key))

    def recall(self, user_id: str, *, kind: str | None = None, limit: int = 8) -> list[dict]:
        if not user_id or kind not in (None, *KINDS):
            return []
        with self._connect() as db:
            db.row_factory = sqlite3.Row
            rows = db.execute('''SELECT kind,memory_key,value_json,source_ref,source_updated_at,
                updated_at,confidence,version FROM structured_memories
                WHERE user_id=? AND status='active' AND kind!='procedural' AND (? IS NULL OR kind=?)
                ORDER BY updated_at DESC LIMIT ?''', (user_id, kind, kind, max(0, min(limit, 30)))).fetchall()
        return [{**{k: row[k] for k in row.keys() if k != 'value_json'},
                 'value': json.loads(row['value_json'])} for row in rows]

    def search(self, user_id: str, query: str, *, limit: int = 5) -> list[dict]:
        """Cheap deterministic relevance over admitted facts; no raw-history replay."""
        query = str(query or '').lower()
        if not query.strip():
            return []
        rows = self.recall(user_id, limit=30)
        words = set(re.findall(r'[a-z][a-z0-9_]{2,}', query))
        pairs = {query[index:index + 2] for index in range(len(query) - 1)
                 if '\u4e00' <= query[index] <= '\u9fff' and '\u4e00' <= query[index + 1] <= '\u9fff'}
        def score(item):
            key = item['memory_key'].lower()
            value = json.dumps(item['value'], ensure_ascii=False).lower()
            field = key.rsplit('.', 1)[-1]
            cue = 5 if any(term in query for term in _FIELD_CUES.get(field, ())) else 0
            overlap = sum(term in (key + ' ' + value) for term in words)
            overlap += min(3, sum(term in value for term in pairs))
            return cue + overlap
        ranked = sorted(rows, key=lambda item: (score(item), item['updated_at']), reverse=True)
        relevant = [item for item in ranked if score(item) > 0]
        return relevant[:max(0, min(limit, 30))]

    def forget(self, user_id: str, kind: str, key: str) -> bool:
        if not user_id or kind not in KINDS or not key:
            return False
        with self._connect() as db:
            result = db.execute('''UPDATE structured_memories SET status='forgotten',
                value_json='{}', source_ref='redacted',updated_at=?,version=version+1
                WHERE user_id=? AND kind=? AND memory_key=? AND status='active' ''',
                (datetime.now(timezone.utc).isoformat(), user_id, kind, key))
            return result.rowcount == 1
