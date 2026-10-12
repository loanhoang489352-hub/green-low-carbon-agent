"""Atomic, user-isolated interest evidence stored alongside the main profile."""
from datetime import datetime, timezone
from pathlib import Path

from db.connection import get_connection


class ProfileLearningStore:
    def __init__(self, db_path=None):
        if db_path is None:
            from paths import USER_PROFILES_DB
            db_path = USER_PROFILES_DB
        self.db_path = Path(db_path)

    def _connection(self):
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        connection = get_connection(str(self.db_path))
        connection.execute("""CREATE TABLE IF NOT EXISTS profile_interest_learning (
            user_id TEXT NOT NULL, interest_id TEXT NOT NULL, score REAL NOT NULL,
            observations INTEGER NOT NULL DEFAULT 1, updated_at TEXT NOT NULL,
            PRIMARY KEY(user_id,interest_id))""")
        connection.commit()
        return connection

    def adjust(self, user_id, interest_id, delta):
        conn = self._connection()
        now = datetime.now(timezone.utc).isoformat()
        with conn:
            conn.execute("""INSERT INTO profile_interest_learning VALUES(?,?,?,1,?)
                ON CONFLICT(user_id,interest_id) DO UPDATE SET
                score=MAX(0,MIN(1,profile_interest_learning.score+?)),
                observations=profile_interest_learning.observations+1, updated_at=excluded.updated_at""",
                (user_id, interest_id, max(0, min(1, delta)), now, delta))
        return dict(conn.execute("SELECT interest_id,score FROM profile_interest_learning WHERE user_id=?", (user_id,)))

    def scores(self, user_id):
        conn = self._connection()
        return dict(conn.execute("SELECT interest_id,score FROM profile_interest_learning WHERE user_id=?", (user_id,)))

    def clear(self, user_id):
        conn = self._connection()
        with conn:
            conn.execute("DELETE FROM profile_interest_learning WHERE user_id=?", (user_id,))
