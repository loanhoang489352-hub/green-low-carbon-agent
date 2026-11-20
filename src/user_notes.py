"""Private, user-authored excerpts, stored separately from inferred profile facts.

Notes are plain text. Saving an assistant excerpt does not automatically turn it
into a confirmed user fact or feed it back into the profile-mining prompt.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import threading
import uuid

MAX_CONTENT_LENGTH = 12000
MAX_TITLE_LENGTH = 120
MAX_NOTES_PER_USER = 2000


class NotesLimitError(ValueError):
    pass


class NotesStore:
    def __init__(self, db_path: Path | str):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS user_notes (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    conversation_id TEXT,
                    message_id TEXT,
                    source_type TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(user_id, content_hash)
                );
                CREATE INDEX IF NOT EXISTS idx_user_notes_owner_created
                    ON user_notes(user_id, created_at DESC);
            """)

    @contextmanager
    def _connection(self):
        connection = sqlite3.connect(str(self.db_path), timeout=5)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout=5000")
        try:
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    @staticmethod
    def _public_note(row):
        return {key: row[key] for key in (
            "id", "title", "content", "conversation_id", "message_id",
            "source_type", "created_at",
        )}

    def add(self, user_id: str, content: str, *, title: str = "",
            conversation_id: str | None = None, message_id: str | None = None,
            source_type: str = "selection") -> tuple[dict, bool]:
        if not isinstance(content, str) or not content.strip():
            raise ValueError("笔记内容不能为空")
        content = content.strip()
        if len(content) > MAX_CONTENT_LENGTH:
            raise ValueError(f"笔记最多 {MAX_CONTENT_LENGTH} 个字符")
        if not isinstance(title, str) or len(title) > MAX_TITLE_LENGTH:
            raise ValueError(f"笔记标题最多 {MAX_TITLE_LENGTH} 个字符")
        if source_type not in {"selection", "message", "manual"}:
            raise ValueError("笔记来源无效")
        if not user_id:
            raise ValueError("笔记需要用户身份")
        # This is only source metadata. Opening the conversation still goes
        # through the existing authenticated, owner-checked history endpoint.
        for source_id in (conversation_id, message_id):
            if source_id is not None and (
                not isinstance(source_id, str) or len(source_id) > 160
                or any(ord(char) < 32 for char in source_id)
            ):
                raise ValueError("笔记来源标识无效")
        title = title.strip() or content.splitlines()[0][:60]
        digest = hashlib.sha256(json.dumps(
            [content, conversation_id, message_id], ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")).hexdigest()
        with self._connection() as connection:
            # Serialize duplicate detection + quota + insert, including concurrent
            # saves, instead of checking the quota outside the write transaction.
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                "SELECT * FROM user_notes WHERE user_id=? AND content_hash=?",
                (user_id, digest),
            ).fetchone()
            if existing:
                return self._public_note(existing), False
            count = connection.execute(
                "SELECT COUNT(*) FROM user_notes WHERE user_id=?", (user_id,),
            ).fetchone()[0]
            if count >= MAX_NOTES_PER_USER:
                raise NotesLimitError("笔记已达上限，请先删除不需要的笔记")
            note_id = uuid.uuid4().hex
            connection.execute("""
                INSERT INTO user_notes (
                    id,user_id,title,content,conversation_id,message_id,
                    source_type,content_hash,created_at
                ) VALUES (?,?,?,?,?,?,?,?,?)
            """, (note_id, user_id, title, content, conversation_id, message_id,
                  source_type, digest, datetime.now(timezone.utc).isoformat()))
            row = connection.execute(
                "SELECT * FROM user_notes WHERE id=? AND user_id=?", (note_id, user_id),
            ).fetchone()
            return self._public_note(row), True

    def list(self, user_id: str, *, limit: int = 50, offset: int = 0) -> dict:
        limit = max(1, min(100, int(limit)))
        offset = max(0, int(offset))
        with self._connection() as connection:
            rows = connection.execute("""
                SELECT * FROM user_notes WHERE user_id=?
                ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?
            """, (user_id, limit, offset)).fetchall()
            total = connection.execute(
                "SELECT COUNT(*) FROM user_notes WHERE user_id=?", (user_id,),
            ).fetchone()[0]
        return {"notes": [self._public_note(row) for row in rows],
                "total": total, "limit": limit, "offset": offset}

    def delete(self, user_id: str, note_id: str) -> bool:
        with self._connection() as connection:
            cursor = connection.execute(
                "DELETE FROM user_notes WHERE id=? AND user_id=?", (note_id, user_id),
            )
            return cursor.rowcount > 0


_store = None
_store_lock = threading.Lock()


def get_notes_store() -> NotesStore:
    global _store
    if _store is None:
        with _store_lock:
            if _store is None:
                from paths import DATA_DIR
                _store = NotesStore(DATA_DIR / "notes.db")
    return _store
