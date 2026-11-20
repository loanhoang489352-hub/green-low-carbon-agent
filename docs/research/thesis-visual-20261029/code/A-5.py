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
