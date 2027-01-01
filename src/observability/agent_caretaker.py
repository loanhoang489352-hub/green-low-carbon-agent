"""Privacy-bounded issue queue for the online Agent caretaker.

Only structured Run, feedback-inbox and audit fields are read. The queue has
no prompts, user IDs, conversation IDs, locations or raw exception messages.
The service records evidence; a separate, gated development worker repairs it.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3


_ERROR_CODES = {
    "STATE_CONFLICT", "RUN_DEADLINE", "MODEL_CALL_BUDGET",
    "TOOL_CALL_BUDGET", "CANCELLED", "ERROR", "RUN_JOURNAL_UNAVAILABLE",
    "LLM_WAIT_TIMEOUT", "LLM_CAPACITY", "OWNER_EXITED",
}
_STAGES = {
    "profile", "memory", "intent", "plan", "review", "energy_planning",
    "travel_planning", "llm", "tool", "rag", "done", "react", "location",
    "recommendations", "template", "skill", "command",
}
_ACTIONS = {
    "RUN_FAILED": "reproduce_first_error_step",
    "RUN_PARTIAL": "check_partial_contract",
    "RUN_CONFLICTED": "reproduce_state_conflict",
    "RUN_INTERRUPTED": "inspect_owned_process_exit",
    "NEGATIVE_FEEDBACK": "review_feedback_and_terminal_run",
    "HTTP_5XX": "reproduce_api_boundary",
}
_SCHEMA = """
CREATE TABLE IF NOT EXISTS caretaker_issues (
 issue_key TEXT PRIMARY KEY, code TEXT NOT NULL, detail_code TEXT NOT NULL,
 stage TEXT NOT NULL, stage_basis TEXT NOT NULL, status TEXT NOT NULL,
 severity TEXT NOT NULL, next_action TEXT NOT NULL,
 event_count INTEGER NOT NULL, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL,
 updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS caretaker_events (
 source TEXT NOT NULL, source_digest TEXT NOT NULL, issue_key TEXT NOT NULL,
 event_at TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1,
 PRIMARY KEY(source,source_digest)
);
CREATE INDEX IF NOT EXISTS idx_caretaker_events_issue ON caretaker_events(issue_key,active);
CREATE TABLE IF NOT EXISTS caretaker_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS caretaker_transitions (
 id INTEGER PRIMARY KEY AUTOINCREMENT, issue_key TEXT NOT NULL,
 action TEXT NOT NULL, evidence_ref TEXT, evidence_digest TEXT,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


def _digest(value: str) -> str:
    return sha256(value.encode("utf-8")).hexdigest()


def _fixed(value, allowed: set[str]) -> str:
    return value if isinstance(value, str) and value in allowed else "unknown"


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _read_only(path: Path):
    if not path.is_file():
        return None
    connection = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)
    connection.row_factory = sqlite3.Row
    return connection


class AgentCaretaker:
    """Collect, deduplicate and track structured faults without executing fixes."""

    def __init__(self, data_dir=None, project_root=None):
        if data_dir is None:
            from paths import DATA_DIR
            data_dir = DATA_DIR
        if project_root is None:
            from paths import PROJECT_ROOT
            project_root = PROJECT_ROOT
        self.data_dir = Path(data_dir)
        self.path = self.data_dir / "agent_caretaker.db"
        self.project_root = Path(project_root).resolve()

    def _connect(self):
        self.data_dir.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=5)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=5000")
        conn.executescript(_SCHEMA)
        return conn

    def _source(self, filename: str, query: str, params: tuple):
        try:
            connection = _read_only(self.data_dir / filename)
            if connection is None:
                return [], "missing"
            with closing(connection):
                return connection.execute(query, params).fetchall(), "ok"
        except sqlite3.Error:
            return [], "error"

    def _run_events(self, cutoff: str, limit: int):
        query = """
        SELECT r.run_id,r.status,r.error_code,r.updated_at,
          (SELECT s.category FROM agent_run_steps s
           WHERE s.run_id=r.run_id AND s.status='error'
           ORDER BY s.step_index LIMIT 1) AS first_error_step
        FROM agent_runs r
        WHERE r.updated_at>=? AND
          (r.status IN ('failed','conflicted','interrupted') OR
           (r.status='partial' AND r.error_code IS NOT NULL))
        ORDER BY r.updated_at DESC LIMIT ?
        """
        rows, status = self._source("dialogue_state.db", query, (cutoff, limit + 1))
        events = []
        for row in rows[:limit]:
            code = {"failed": "RUN_FAILED", "partial": "RUN_PARTIAL",
                    "conflicted": "RUN_CONFLICTED",
                    "interrupted": "RUN_INTERRUPTED"}.get(row["status"])
            if code is None:
                continue
            stage = _fixed(row["first_error_step"], _STAGES)
            events.append({"source": "run", "source_digest": _digest("run:" + str(row["run_id"])),
                           "code": code, "detail_code": _fixed(row["error_code"], _ERROR_CODES),
                           "stage": stage,
                           "stage_basis": "first_error_step" if stage != "unknown" else "unknown",
                           "event_at": row["updated_at"]})
        return events, "truncated" if status == "ok" and len(rows) > limit else status

    def _feedback_events(self, cutoff: str, limit: int):
        query = """
        SELECT source_digest,status,last_observed_step,created_at,updated_at
        FROM improvement_inbox WHERE updated_at>=?
        ORDER BY updated_at DESC LIMIT ?
        """
        rows, status = self._source("agent_experience.db", query, (cutoff, limit + 1))
        events = []
        for row in rows[:limit]:
            if row["status"] not in ("pending", "retracted"):
                continue
            source_digest = row["source_digest"]
            if not isinstance(source_digest, str) or not re.fullmatch(r"[0-9a-f]{64}", source_digest):
                continue
            events.append({"source": "feedback", "source_digest": source_digest,
                           "code": "NEGATIVE_FEEDBACK", "detail_code": "dislike",
                           "stage": _fixed(row["last_observed_step"], _STAGES),
                           "stage_basis": "last_observed_step", "event_at": row["created_at"],
                           "active": row["status"] == "pending"})
        return events, "truncated" if status == "ok" and len(rows) > limit else status

    def _audit_events(self, cutoff: str, limit: int):
        query = """
        SELECT id,status_code,created_at FROM audit_log
        WHERE created_at>=? AND status_code BETWEEN 500 AND 599
        ORDER BY created_at DESC LIMIT ?
        """
        rows, status = self._source("accounts.db", query, (cutoff, limit + 1))
        events = [{"source": "audit", "source_digest": _digest("audit:" + str(row["id"])),
                   "code": "HTTP_5XX", "detail_code": str(row["status_code"]),
                   "stage": "api", "stage_basis": "http_status", "event_at": row["created_at"]}
                  for row in rows[:limit]]
        return events, "truncated" if status == "ok" and len(rows) > limit else status

    @staticmethod
    def _issue_key(event):
        # A bounded, non-reversible category key, never derived from user text.
        return _digest("|".join((event["code"], event["detail_code"],
                                 event["stage"], event["stage_basis"])))[:24]

    @staticmethod
    def _severity(code: str, count: int) -> str:
        if count >= 3 and code in ("RUN_FAILED", "RUN_CONFLICTED", "RUN_INTERRUPTED", "HTTP_5XX"):
            return "critical"
        return "medium" if code == "RUN_PARTIAL" else "high"

    def scan(self, *, hours: int = 168, limit: int = 5000) -> dict:
        if type(hours) is not int or not 1 <= hours <= 720:
            raise ValueError("hours must be 1..720")
        if type(limit) is not int or not 1 <= limit <= 5000:
            raise ValueError("limit must be 1..5000")
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")
        batches = dict(zip(("runs", "feedback", "audit"),
                           (self._run_events(cutoff, limit),
                            self._feedback_events(cutoff, limit),
                            self._audit_events(cutoff, limit))))
        sources = {name: batch[1] for name, batch in batches.items()}
        new_events = 0
        with closing(self._connect()) as conn, conn:
            for events, _ in batches.values():
                for event in events:
                    key = self._issue_key(event)
                    source, source_digest = event["source"], event["source_digest"]
                    existing = conn.execute(
                        "SELECT issue_key,active FROM caretaker_events WHERE source=? AND source_digest=?",
                        (source, source_digest)).fetchone()
                    active = int(event.get("active", True))
                    if existing:
                        if existing["issue_key"] != key:
                            conn.execute("UPDATE caretaker_events SET issue_key=?,active=? "
                                         "WHERE source=? AND source_digest=?",
                                         (key, active, source, source_digest))
                            conn.execute("""
                                UPDATE caretaker_issues SET status='superseded',updated_at=CURRENT_TIMESTAMP
                                WHERE issue_key=? AND status IN ('open','triaging','retracted')
                                AND NOT EXISTS (SELECT 1 FROM caretaker_events e
                                  WHERE e.issue_key=caretaker_issues.issue_key AND e.active=1)
                                """, (existing["issue_key"],))
                            if not active:
                                continue
                        elif existing["active"] != active:
                            conn.execute("UPDATE caretaker_events SET active=? WHERE source=? AND source_digest=?",
                                         (active, source, source_digest))
                            if active:
                                conn.execute("UPDATE caretaker_issues SET status='open',updated_at=CURRENT_TIMESTAMP "
                                             "WHERE issue_key=? AND status IN "
                                             "('retracted','resolved','dismissed','superseded')", (key,))
                            continue
                        else:
                            continue
                    else:
                        if not active:
                            continue
                        conn.execute("INSERT INTO caretaker_events(source,source_digest,issue_key,event_at,active) "
                                     "VALUES(?,?,?,?,1)", (source, source_digest, key, event["event_at"]))
                    old = conn.execute("SELECT event_count FROM caretaker_issues WHERE issue_key=?", (key,)).fetchone()
                    count = (old[0] if old else 0) + 1
                    conn.execute("""
                        INSERT INTO caretaker_issues(issue_key,code,detail_code,stage,stage_basis,status,
                          severity,next_action,event_count,first_seen,last_seen)
                        VALUES(?,?,?,?,?,'open',?,?,?,?,?)
                        ON CONFLICT(issue_key) DO UPDATE SET
                          status=CASE WHEN caretaker_issues.status IN ('resolved','dismissed','retracted','superseded')
                                      THEN 'open' ELSE caretaker_issues.status END,
                          severity=excluded.severity,event_count=excluded.event_count,
                          first_seen=MIN(caretaker_issues.first_seen,excluded.first_seen),
                          last_seen=MAX(caretaker_issues.last_seen,excluded.last_seen),
                          updated_at=CURRENT_TIMESTAMP
                        """, (key, event["code"], event["detail_code"], event["stage"],
                              event["stage_basis"], self._severity(event["code"], count),
                              _ACTIONS[event["code"]], count, event["event_at"], event["event_at"]))
                    new_events += 1
            conn.execute("""
                UPDATE caretaker_issues SET status='retracted',updated_at=CURRENT_TIMESTAMP
                WHERE code='NEGATIVE_FEEDBACK' AND status IN ('open','triaging')
                AND NOT EXISTS (SELECT 1 FROM caretaker_events e
                                WHERE e.issue_key=caretaker_issues.issue_key AND e.active=1)
                """)
            for k, v in (("last_scan", _utc_now()), ("sources", json.dumps(sources, sort_keys=True))):
                conn.execute("INSERT INTO caretaker_meta(key,value) VALUES(?,?) "
                             "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, v))
            open_issues = conn.execute("SELECT count(*) FROM caretaker_issues "
                                       "WHERE status IN ('open','triaging')").fetchone()[0]
        coverage = "complete" if all(state == "ok" for state in sources.values()) else "degraded"
        return {"new_events": new_events, "sources": sources,
                "coverage": coverage, "open_issues": open_issues}

    def status(self, *, limit: int = 20) -> dict:
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("limit must be 1..100")
        empty = {"last_scan": None, "sources": {}, "coverage": "uninitialized",
                 "counts": {}, "issues": []}
        try:
            conn = _read_only(self.path)
        except (sqlite3.Error, OSError):
            return {**empty, "coverage": "unavailable"}
        if conn is None:
            return empty
        try:
            with closing(conn):
                meta = dict(conn.execute("SELECT key,value FROM caretaker_meta").fetchall())
                rows = conn.execute("""
                SELECT i.issue_key,i.code,i.detail_code,i.stage,i.stage_basis,i.status,
                  i.severity,i.next_action,i.event_count,i.first_seen,i.last_seen,
                  (SELECT count(*) FROM caretaker_events e
                   WHERE e.issue_key=i.issue_key AND e.active=1) AS active_events
                FROM caretaker_issues i
                ORDER BY CASE i.status WHEN 'open' THEN 0 WHEN 'triaging' THEN 1 ELSE 2 END,
                         CASE i.severity WHEN 'critical' THEN 0 WHEN 'high' THEN 1 ELSE 2 END,
                         i.last_seen DESC LIMIT ?
                """, (limit,)).fetchall()
                totals = dict(conn.execute("SELECT status,count(*) FROM caretaker_issues GROUP BY status").fetchall())
            sources = json.loads(meta.get("sources", "{}"))
        except (sqlite3.Error, ValueError, TypeError):
            return {**empty, "coverage": "unavailable"}
        last_scan = meta.get("last_scan")
        if not last_scan:
            coverage = "uninitialized"
        else:
            try:
                observed = datetime.strptime(last_scan, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
                age = datetime.now(timezone.utc) - observed
                if age > timedelta(minutes=30) or age < -timedelta(minutes=5):
                    coverage = "stale"
                elif sources and all(state == "ok" for state in sources.values()):
                    coverage = "complete"
                else:
                    coverage = "degraded"
            except (ValueError, TypeError):
                coverage = "unavailable"
        return {"last_scan": meta.get("last_scan"), "sources": sources,
                "coverage": coverage, "counts": totals, "issues": [dict(row) for row in rows]}

    def inspect(self, issue_key: str, *, limit: int = 5) -> dict:
        """Resolve a few opaque source hashes locally; never expose this in HTTP."""
        if not isinstance(issue_key, str) or not re.fullmatch(r"[0-9a-f]{24}", issue_key):
            raise ValueError("invalid issue key")
        if type(limit) is not int or not 1 <= limit <= 5:
            raise ValueError("limit must be 1..5")
        conn = _read_only(self.path)
        if conn is None:
            raise ValueError("caretaker queue is uninitialized")
        with closing(conn):
            if not conn.execute("SELECT 1 FROM caretaker_issues WHERE issue_key=?", (issue_key,)).fetchone():
                raise ValueError("issue does not exist")
            events = conn.execute("SELECT source,source_digest FROM caretaker_events "
                                  "WHERE issue_key=? AND active=1 ORDER BY event_at DESC LIMIT ?",
                                  (issue_key, limit)).fetchall()
        run_hashes = {row["source_digest"] for row in events if row["source"] == "run"}
        feedback_hashes = {row["source_digest"] for row in events if row["source"] == "feedback"}
        audit_hashes = {row["source_digest"] for row in events if row["source"] == "audit"}
        found = {}
        if run_hashes:
            rows, _ = self._source("dialogue_state.db",
                                   "SELECT run_id FROM agent_runs ORDER BY updated_at DESC LIMIT 5000", ())
            found.update({("run", _digest("run:" + str(row["run_id"]))):
                          {"source": "run", "run_id": row["run_id"]}
                          for row in rows if _digest("run:" + str(row["run_id"])) in run_hashes})
        if feedback_hashes:
            placeholders = ",".join("?" for _ in feedback_hashes)
            rows, _ = self._source("agent_experience.db",
                                   "SELECT feedback_id,run_id,source_digest FROM improvement_inbox "
                                   f"WHERE source_digest IN ({placeholders})",
                                   tuple(feedback_hashes))
            found.update({("feedback", row["source_digest"]):
                          {"source": "feedback", "feedback_id": row["feedback_id"],
                           "run_id": row["run_id"]} for row in rows})
        if audit_hashes:
            rows, _ = self._source("accounts.db",
                                   "SELECT id FROM audit_log ORDER BY created_at DESC LIMIT 5000", ())
            found.update({("audit", _digest("audit:" + str(row["id"]))):
                          {"source": "audit", "audit_id": row["id"]}
                          for row in rows if _digest("audit:" + str(row["id"])) in audit_hashes})
        references = [found[(row["source"], row["source_digest"])] for row in events
                      if (row["source"], row["source_digest"]) in found]
        return {"issue_key": issue_key, "references": references,
                "unresolved": len(events) - len(references)}

    def _evidence(self, issue_key, action, evidence_path):
        if not evidence_path:
            raise ValueError("resolution requires an operations evidence file")
        operations = (self.project_root / "docs" / "operations").resolve()
        path = Path(evidence_path).resolve()
        if operations not in path.parents or path.suffix.lower() != ".md" or not path.is_file():
            raise ValueError("evidence must be an existing docs/operations markdown file")
        if path.stat().st_size > 1_000_000:
            raise ValueError("evidence file is too large")
        content = path.read_text(encoding="utf-8")
        if not re.search(r"(?m)^Caretaker-Issue:\s*" + re.escape(issue_key) + r"\s*$", content):
            raise ValueError("operations evidence is not bound to this issue")
        if action == "dismiss":
            if not re.search(r"(?m)^Caretaker-Dismiss-Reason:\s*"
                             r"(false_positive|out_of_scope|duplicate|withdrawn)\s*$", content):
                raise ValueError("dismissal requires a fixed reason")
        else:
            if not re.search(r"(?m)^Caretaker-Validation:\s*passed\s*$", content) or not re.search(
                    r"(?m)^Caretaker-Deployment:\s*published\s*$", content):
                raise ValueError("verified deployment evidence is required")
            receipt_match = re.search(r"(?m)^Caretaker-Receipt:\s*(\S+)\s*$", content)
            digest_match = re.search(r"(?m)^Caretaker-Receipt-SHA256:\s*([0-9a-f]{64})\s*$", content)
            if not receipt_match or not digest_match:
                raise ValueError("bounded release receipt evidence is required")
            receipt_rel = Path(receipt_match.group(1))
            receipt_path = (self.project_root / receipt_rel).resolve()
            release_dir = (self.project_root / ".dev-run").resolve()
            if receipt_rel.is_absolute() or release_dir not in receipt_path.parents or not receipt_path.is_file():
                raise ValueError("release receipt must be under .dev-run")
            if sha256(receipt_path.read_bytes()).hexdigest() != digest_match.group(1):
                raise ValueError("release receipt digest mismatch")
            try:
                receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
                state = json.loads((self.project_root / ".public-run" / "state.json").read_text(encoding="utf-8"))
            except (OSError, ValueError) as error:
                raise ValueError("managed runtime evidence unavailable") from error
            if (receipt.get("status") != "published" or not receipt.get("new_run_id")
                    or state.get("run_id") != receipt["new_run_id"] or state.get("status") != "running"):
                raise ValueError("published receipt does not match active runtime")
        return path.relative_to(self.project_root).as_posix(), sha256(path.read_bytes()).hexdigest()

    def transition(self, issue_key: str, action: str, evidence_path=None) -> dict:
        if not isinstance(issue_key, str) or not re.fullmatch(r"[0-9a-f]{24}", issue_key):
            raise ValueError("invalid issue key")
        if action not in ("claim", "resolve", "dismiss"):
            raise ValueError("invalid transition")
        reference, evidence_digest = ((None, None) if action == "claim" else
                                      self._evidence(issue_key, action, evidence_path))
        target = {"claim": "triaging", "resolve": "resolved", "dismiss": "dismissed"}[action]
        with closing(self._connect()) as conn, conn:
            row = conn.execute("SELECT status FROM caretaker_issues WHERE issue_key=?", (issue_key,)).fetchone()
            if row is None:
                raise ValueError("issue does not exist")
            if action == "claim" and row["status"] not in ("open", "triaging"):
                raise ValueError("only open issues can be claimed")
            if action != "claim" and row["status"] not in ("open", "triaging"):
                raise ValueError("issue is not active")
            conn.execute("UPDATE caretaker_issues SET status=?,updated_at=CURRENT_TIMESTAMP "
                         "WHERE issue_key=?", (target, issue_key))
            conn.execute("INSERT INTO caretaker_transitions(issue_key,action,evidence_ref,evidence_digest) "
                         "VALUES(?,?,?,?)", (issue_key, action, reference, evidence_digest))
        return {"issue_key": issue_key, "status": target, "evidence_ref": reference,
                "evidence_digest": evidence_digest}
