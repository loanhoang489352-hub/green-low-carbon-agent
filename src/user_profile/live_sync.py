"""Committed profiles are authoritative. Only the optional Wiki projection runs later."""
from contextlib import closing
import logging
from pathlib import Path
import sqlite3
import threading
import time
import uuid

log = logging.getLogger(__name__)
_worker = None
_guard = threading.Lock()


class WikiOutbox:
    def __init__(self, store):
        self.store = store
        self.path = Path(store.profiles_db).resolve()
        self.wake = threading.Event()
        self.stopped = threading.Event()
        self.thread = threading.Thread(target=self.run, name="profile-projection", daemon=True)
        with closing(self.connect()) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS profile_projection_queue(
                owner TEXT PRIMARY KEY, version TEXT NOT NULL,
                due REAL NOT NULL, failures INTEGER NOT NULL DEFAULT 0)""")

    def connect(self):
        return sqlite3.connect(self.path, timeout=3, isolation_level=None)

    def enqueue(self, db, owner):
        # Same connection and transaction as the profile write. One slot per owner.
        db.execute("""INSERT INTO profile_projection_queue(owner,version,due)
            VALUES(?,?,?) ON CONFLICT(owner) DO UPDATE SET
            version=excluded.version,due=excluded.due,failures=0""",
            (owner, uuid.uuid4().hex, time.time()))

    def pending(self, owner):
        with closing(self.connect()) as db:
            return db.execute("SELECT 1 FROM profile_projection_queue WHERE owner=?", (owner,)).fetchone() is not None

    def step(self):
        with closing(self.connect()) as db:
            row = db.execute("""SELECT owner,version,failures FROM profile_projection_queue
                            WHERE due<=? ORDER BY due LIMIT 1""", (time.time(),)).fetchone()
        if not row:
            return False
        owner, version, failures = row
        try:
            result = self.store.sync_user(owner)
            if not result.get("ok") and result.get("error") != "profile_not_found":
                raise RuntimeError("projection failed")
        except Exception as exc:
            log.warning("Wiki projection deferred (%s)", type(exc).__name__)
            with closing(self.connect()) as db:
                db.execute("""UPDATE profile_projection_queue SET failures=failures+1,due=?
                    WHERE owner=? AND version=?""", (time.time()+min(300, 2**min(9, failures)), owner, version))
        else:
            with closing(self.connect()) as db:
                db.execute("DELETE FROM profile_projection_queue WHERE owner=? AND version=?", (owner, version))
        return True

    def run(self):
        while not self.stopped.is_set():
            self.wake.clear()
            try:
                if self.step():
                    continue
            except Exception as exc:
                log.warning("Profile queue temporarily unavailable (%s)", type(exc).__name__)
            self.wake.wait(5)


def start():
    global _worker
    from .wiki_store import get_wiki_store
    with _guard:
        if _worker is None:
            store = get_wiki_store()
            if store is not None:
                worker = WikiOutbox(store)
                worker.thread.start()
                _worker = worker


def stop():
    global _worker
    with _guard:
        if _worker:
            _worker.stopped.set()
            _worker.wake.set()
            _worker.thread.join(timeout=2)
            _worker = None


def queue_for(path):
    worker = _worker
    if worker and worker.path == Path(path).resolve():
        return worker
    return None


def writing(store, owner):
    worker = _worker
    return bool(worker and worker.store is store and worker.pending(owner))


def deferred(store, owner):
    worker = _worker
    if not worker or worker.store is not store:
        return False
    if worker.pending(owner):
        return True
    # A committed copy needs no disk rewrite on every question.
    state = store._state(owner)
    return bool(state.get("profile_revision") and not state.get("last_error")
                and state["profile_revision"] == store.current_revision(owner))
