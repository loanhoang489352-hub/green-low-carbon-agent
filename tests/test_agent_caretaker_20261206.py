"""Synthetic source databases for the structured agent caretaker queue."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
import sqlite3

import pytest

from observability.agent_caretaker import AgentCaretaker


PRIVATE_MARKERS = (
    "private-user-id", "private-conversation-id", "private feedback comment",
    "private street address", "sk-private-api-key",
)


def _run_db(data_dir: Path) -> Path:
    path = data_dir / "dialogue_state.db"
    with sqlite3.connect(path) as db:
        db.executescript("""
            CREATE TABLE agent_runs (
                run_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, conversation_id TEXT NOT NULL,
                owner_epoch TEXT NOT NULL, status TEXT NOT NULL, error_code TEXT,
                budget_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE agent_run_steps (
                run_id TEXT NOT NULL, step_index INTEGER NOT NULL, step_id TEXT NOT NULL,
                category TEXT NOT NULL, status TEXT NOT NULL, duration_ms REAL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY(run_id, step_index)
            );
        """)
    return path


def _add_failed_run(path: Path, run_id: str, *, steps: tuple[tuple[int, str, str], ...] = (),
                    status: str = "failed", error_code: str = "ERROR") -> None:
    with sqlite3.connect(path) as db:
        db.execute(
            "INSERT INTO agent_runs(run_id,user_id,conversation_id,owner_epoch,status,error_code) "
            "VALUES(?,?,?,?,?,?)",
            (run_id, PRIVATE_MARKERS[0], PRIVATE_MARKERS[1], "synthetic-owner", status, error_code),
        )
        for index, category, status in steps:
            db.execute(
                "INSERT INTO agent_run_steps(run_id,step_index,step_id,category,status) VALUES(?,?,?,?,?)",
                (run_id, index, f"synthetic-step-{index}", category, status),
            )


def _inbox_db(data_dir: Path) -> Path:
    path = data_dir / "agent_experience.db"
    with sqlite3.connect(path) as db:
        db.executescript("""
            CREATE TABLE improvement_inbox (
                feedback_id INTEGER PRIMARY KEY, run_id TEXT NOT NULL,
                status TEXT NOT NULL, last_observed_step TEXT NOT NULL,
                source_digest TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
        """)
    return path


def _audit_db(data_dir: Path) -> Path:
    path = data_dir / "accounts.db"
    with sqlite3.connect(path) as db:
        db.executescript("""
            CREATE TABLE audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT,
                action TEXT NOT NULL, target TEXT, ip TEXT, user_agent TEXT,
                status_code INTEGER, detail TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
        """)
    return path


def _issues(caretaker: AgentCaretaker) -> list[dict]:
    status = caretaker.status(limit=100)
    assert isinstance(status["issues"], list)
    return status["issues"]


def _event_count(issue: dict) -> int:
    return issue["event_count"]


def _assert_no_private_data(data_dir: Path, *results: dict) -> None:
    public = json.dumps(results, ensure_ascii=False)
    for marker in PRIVATE_MARKERS:
        assert marker not in public
    queue_path = data_dir / "agent_caretaker.db"
    if queue_path.is_file():
        stored = queue_path.read_bytes()
        for marker in PRIVATE_MARKERS:
            assert marker.encode() not in stored


def _published_evidence(project_root: Path, issue_key: str, *,
                        receipt_status: str = "published", receipt_run: str = "synthetic-current-run",
                        current_run: str = "synthetic-current-run", validation: str = "passed",
                        deployment: str = "published", marker_key: str | None = None,
                        wrong_hash: bool = False) -> Path:
    receipt_path = project_root / ".dev-run" / "caretaker-test" / "publication.json"
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    receipt_path.write_text(json.dumps({"status": receipt_status, "new_run_id": receipt_run}), encoding="utf-8")
    current_state = project_root / ".public-run" / "state.json"
    current_state.parent.mkdir(parents=True, exist_ok=True)
    current_state.write_text(json.dumps({"status": "running", "run_id": current_run}), encoding="utf-8")
    digest = "0" * 64 if wrong_hash else sha256(receipt_path.read_bytes()).hexdigest()
    evidence_path = project_root / "docs" / "operations" / "synthetic-caretaker-fix.md"
    evidence_path.parent.mkdir(parents=True, exist_ok=True)
    evidence_path.write_text(
        f"Caretaker-Issue: {marker_key or issue_key}\n"
        f"Caretaker-Validation: {validation}\n"
        f"Caretaker-Deployment: {deployment}\n"
        "Caretaker-Receipt: .dev-run/caretaker-test/publication.json\n"
        f"Caretaker-Receipt-SHA256: {digest}\n",
        encoding="utf-8",
    )
    return evidence_path


def test_failed_run_uses_first_error_step_and_repeat_scan_is_idempotent(tmp_path: Path) -> None:
    run_db = _run_db(tmp_path)
    _inbox_db(tmp_path)
    _audit_db(tmp_path)
    _add_failed_run(run_db, "synthetic-run-1", steps=((0, "plan", "done"),
                                                      (1, "llm", "error"),
                                                      (2, "tool", "error")))
    caretaker = AgentCaretaker(data_dir=tmp_path)
    first = caretaker.scan(hours=168)
    first_issues = _issues(caretaker)
    assert len(first_issues) == 1
    issue = first_issues[0]
    assert issue["stage"] == "llm"
    assert issue["stage_basis"] == "first_error_step"
    assert _event_count(issue) == 1

    second = caretaker.scan(hours=168)
    assert _issues(caretaker) == first_issues
    _assert_no_private_data(tmp_path, first, second, caretaker.status())


def test_failed_run_without_error_step_stays_unknown(tmp_path: Path) -> None:
    run_db = _run_db(tmp_path)
    _inbox_db(tmp_path)
    _audit_db(tmp_path)
    _add_failed_run(run_db, "synthetic-run-no-step", steps=((0, "plan", "done"),))
    caretaker = AgentCaretaker(data_dir=tmp_path)
    caretaker.scan()
    issues = _issues(caretaker)
    assert len(issues) == 1
    assert issues[0]["stage"] == "unknown"


def test_interrupted_run_is_collected_as_its_own_fixed_code(tmp_path: Path) -> None:
    run_db = _run_db(tmp_path)
    _inbox_db(tmp_path)
    _audit_db(tmp_path)
    _add_failed_run(run_db, "synthetic-interrupted", status="interrupted",
                    error_code="OWNER_EXITED", steps=((0, "tool", "error"),))
    caretaker = AgentCaretaker(data_dir=tmp_path, project_root=tmp_path)
    result = caretaker.scan()
    assert result["sources"]["runs"] == "ok"
    issues = _issues(caretaker)
    assert len(issues) == 1
    assert issues[0]["code"] == "RUN_INTERRUPTED"
    assert issues[0]["stage"] == "tool"
    _assert_no_private_data(tmp_path, result, caretaker.status())


def test_grouped_events_keep_earliest_and_latest_times(tmp_path: Path) -> None:
    run_db = _run_db(tmp_path)
    _inbox_db(tmp_path)
    _audit_db(tmp_path)
    earlier = (datetime.now(timezone.utc) - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S")
    later = (datetime.now(timezone.utc) - timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S")
    for run_id, seen_at in (("synthetic-early", earlier), ("synthetic-late", later)):
        _add_failed_run(run_db, run_id, steps=((0, "llm", "error"),))
        with sqlite3.connect(run_db) as db:
            db.execute("UPDATE agent_runs SET updated_at=? WHERE run_id=?", (seen_at, run_id))

    caretaker = AgentCaretaker(data_dir=tmp_path)
    caretaker.scan()
    issues = _issues(caretaker)
    assert len(issues) == 1
    assert issues[0]["event_count"] == 2
    assert issues[0]["first_seen"] == earlier
    assert issues[0]["last_seen"] == later


def test_retracted_dislike_is_not_active(tmp_path: Path) -> None:
    _run_db(tmp_path)
    inbox = _inbox_db(tmp_path)
    _audit_db(tmp_path)
    with sqlite3.connect(inbox) as db:
        db.execute(
            "INSERT INTO improvement_inbox(feedback_id,run_id,status,last_observed_step,source_digest) "
            "VALUES(?,?,?,?,?)",
            (1, "synthetic-feedback-run", "pending", "review", "a" * 64),
        )
    caretaker = AgentCaretaker(data_dir=tmp_path)
    caretaker.scan()
    pending = _issues(caretaker)
    assert len(pending) == 1
    _assert_no_private_data(tmp_path, caretaker.status())

    with sqlite3.connect(inbox) as db:
        db.execute("UPDATE improvement_inbox SET status='retracted' WHERE feedback_id=1")
    caretaker.scan()
    current = _issues(caretaker)
    assert not [issue for issue in current if issue["active_events"] > 0]


def test_resolved_feedback_reopens_after_retraction_and_new_pending(tmp_path: Path) -> None:
    _run_db(tmp_path)
    inbox = _inbox_db(tmp_path)
    _audit_db(tmp_path)
    with sqlite3.connect(inbox) as db:
        db.execute(
            "INSERT INTO improvement_inbox(feedback_id,run_id,status,last_observed_step,source_digest) "
            "VALUES(?,?,?,?,?)",
            (1, "synthetic-feedback-run", "pending", "review", "c" * 64),
        )
    caretaker = AgentCaretaker(data_dir=tmp_path, project_root=tmp_path)
    caretaker.scan()
    key = _issues(caretaker)[0]["issue_key"]
    evidence = _published_evidence(tmp_path, key)
    caretaker.transition(key, "claim")
    caretaker.transition(key, "resolve", evidence_path=evidence)
    assert _issues(caretaker)[0]["status"] == "resolved"

    with sqlite3.connect(inbox) as db:
        db.execute("UPDATE improvement_inbox SET status='retracted' WHERE feedback_id=1")
    caretaker.scan()
    assert _issues(caretaker)[0]["active_events"] == 0

    with sqlite3.connect(inbox) as db:
        db.execute("UPDATE improvement_inbox SET status='pending' WHERE feedback_id=1")
    caretaker.scan()
    reopened = _issues(caretaker)[0]
    assert reopened["issue_key"] == key
    assert reopened["status"] == "open"
    assert reopened["active_events"] == 1
    assert reopened["event_count"] == 1


def test_feedback_step_change_reclassifies_without_creating_active_duplicate(tmp_path: Path) -> None:
    _run_db(tmp_path)
    inbox = _inbox_db(tmp_path)
    _audit_db(tmp_path)
    with sqlite3.connect(inbox) as db:
        db.execute(
            "INSERT INTO improvement_inbox(feedback_id,run_id,status,last_observed_step,source_digest) "
            "VALUES(?,?,?,?,?)",
            (1, "synthetic-feedback-run", "pending", "review", "a" * 64),
        )
    caretaker = AgentCaretaker(data_dir=tmp_path, project_root=tmp_path)
    caretaker.scan()
    assert len([item for item in _issues(caretaker) if item["active_events"]]) == 1
    with sqlite3.connect(inbox) as db:
        db.execute("UPDATE improvement_inbox SET last_observed_step='tool' WHERE feedback_id=1")
    caretaker.scan()
    issues = _issues(caretaker)
    active = [item for item in issues if item["active_events"]]
    assert len(active) == 1 and active[0]["stage"] == "tool"
    review = next(item for item in issues if item["stage"] == "review")
    assert review["active_events"] == 0
    assert review["status"] == "superseded"
    assert active[0]["stage_basis"] == "last_observed_step"

    # A -> B -> A must revive the original issue; its old superseded state
    # cannot hide a currently active correction.
    with sqlite3.connect(inbox) as db:
        db.execute("UPDATE improvement_inbox SET last_observed_step='review' WHERE feedback_id=1")
    caretaker.scan()
    returned = _issues(caretaker)
    active = [item for item in returned if item["active_events"]]
    assert len(active) == 1 and active[0]["stage"] == "review"
    assert active[0]["issue_key"] == review["issue_key"]
    assert active[0]["status"] == "open"
    tool = next(item for item in returned if item["stage"] == "tool")
    assert tool["active_events"] == 0 and tool["status"] == "superseded"
    before_repeat = returned
    caretaker.scan()
    assert _issues(caretaker) == before_repeat
    _assert_no_private_data(tmp_path, caretaker.status())


def test_http_5xx_is_collected_without_detail_and_missing_sources_are_reported(tmp_path: Path) -> None:
    _run_db(tmp_path)
    _inbox_db(tmp_path)
    audit = _audit_db(tmp_path)
    with sqlite3.connect(audit) as db:
        db.execute(
            "INSERT INTO audit_log(user_id,action,target,ip,user_agent,status_code,detail) "
            "VALUES(?,?,?,?,?,?,?)",
            (PRIVATE_MARKERS[0], "chat_enhanced", "/api/chat/enhanced", "192.0.2.4",
             "synthetic-agent", 503, PRIVATE_MARKERS[3] + " " + PRIVATE_MARKERS[4]),
        )
    caretaker = AgentCaretaker(data_dir=tmp_path)
    result = caretaker.scan()
    issues = _issues(caretaker)
    assert len(issues) == 1
    assert issues[0]["code"]
    _assert_no_private_data(tmp_path, result, caretaker.status())

    missing = tmp_path / "empty"
    missing.mkdir()
    missing_result = AgentCaretaker(data_dir=missing).scan()
    assert "missing" in json.dumps(missing_result["sources"], ensure_ascii=False)
    assert missing_result["coverage"] == "degraded"
    assert not _issues(AgentCaretaker(data_dir=missing))


def test_resolved_issue_reopens_on_new_matching_event(tmp_path: Path) -> None:
    run_db = _run_db(tmp_path)
    _inbox_db(tmp_path)
    _audit_db(tmp_path)
    _add_failed_run(run_db, "synthetic-run-before", steps=((0, "llm", "error"),))
    caretaker = AgentCaretaker(data_dir=tmp_path, project_root=tmp_path)
    caretaker.scan()
    issue = _issues(caretaker)[0]
    issue_key = issue["issue_key"]
    assert isinstance(issue_key, str) and issue_key

    evidence = _published_evidence(tmp_path, issue_key)
    caretaker.transition(issue_key, "claim")
    caretaker.transition(issue_key, "resolve", evidence_path=str(evidence))
    assert _issues(caretaker)[0]["status"] in ("resolved", "closed")

    _add_failed_run(run_db, "synthetic-run-after", steps=((0, "llm", "error"),))
    caretaker.scan()
    reopened = _issues(caretaker)[0]
    assert reopened["status"] in ("open", "new", "pending")
    assert _event_count(reopened) == 2
    _assert_no_private_data(tmp_path, caretaker.status())


@pytest.mark.parametrize("change", [
    {"marker_key": "0" * 24},
    {"validation": "failed"},
    {"deployment": "pending"},
    {"receipt_status": "staged"},
    {"wrong_hash": True},
    {"current_run": "another-run"},
])
def test_resolve_rejects_unverified_or_unpublished_evidence(tmp_path: Path, change: dict) -> None:
    run_db = _run_db(tmp_path)
    _inbox_db(tmp_path)
    _audit_db(tmp_path)
    _add_failed_run(run_db, "synthetic-run", steps=((0, "llm", "error"),))
    caretaker = AgentCaretaker(data_dir=tmp_path, project_root=tmp_path)
    caretaker.scan()
    key = _issues(caretaker)[0]["issue_key"]
    caretaker.transition(key, "claim")
    evidence = _published_evidence(tmp_path, key, **change)
    with pytest.raises(ValueError):
        caretaker.transition(key, "resolve", evidence_path=evidence)
    assert _issues(caretaker)[0]["status"] == "triaging"


def test_dismiss_requires_issue_marker_and_fixed_reason(tmp_path: Path) -> None:
    run_db = _run_db(tmp_path)
    _inbox_db(tmp_path)
    _audit_db(tmp_path)
    _add_failed_run(run_db, "synthetic-run", steps=((0, "llm", "error"),))
    caretaker = AgentCaretaker(data_dir=tmp_path, project_root=tmp_path)
    caretaker.scan()
    key = _issues(caretaker)[0]["issue_key"]
    evidence = tmp_path / "docs" / "operations" / "synthetic-dismiss.md"
    evidence.parent.mkdir(parents=True, exist_ok=True)
    evidence.write_text(f"Caretaker-Issue: {key}\nCaretaker-Dismiss-Reason: invalid_reason\n", encoding="utf-8")
    with pytest.raises(ValueError):
        caretaker.transition(key, "dismiss", evidence_path=evidence)
    evidence.write_text(f"Caretaker-Issue: {key}\nCaretaker-Dismiss-Reason: false_positive\n", encoding="utf-8")
    assert caretaker.transition(key, "dismiss", evidence_path=evidence)["status"] == "dismissed"


def test_uninitialized_status_does_not_create_database_and_truncation_degrades(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    caretaker = AgentCaretaker(data_dir=data_dir, project_root=tmp_path)
    status = caretaker.status()
    assert status["coverage"] == "uninitialized"
    assert status["issues"] == []
    assert not (data_dir / "agent_caretaker.db").exists()

    data_dir.mkdir()
    run_db = _run_db(data_dir)
    _inbox_db(data_dir)
    _audit_db(data_dir)
    _add_failed_run(run_db, "synthetic-first", steps=((0, "llm", "error"),))
    _add_failed_run(run_db, "synthetic-second", steps=((0, "llm", "error"),))
    scan = caretaker.scan(limit=1)
    assert scan["sources"]["runs"] == "truncated"
    assert scan["coverage"] == "degraded"
    assert caretaker.status()["coverage"] == "degraded"


def test_old_successful_scan_is_stale_not_complete(tmp_path: Path) -> None:
    _run_db(tmp_path)
    _inbox_db(tmp_path)
    _audit_db(tmp_path)
    caretaker = AgentCaretaker(data_dir=tmp_path, project_root=tmp_path)
    assert caretaker.scan()["coverage"] == "complete"
    assert caretaker.status()["coverage"] == "complete"
    old = (datetime.now(timezone.utc) - timedelta(minutes=31)).strftime("%Y-%m-%d %H:%M:%S")
    with sqlite3.connect(tmp_path / "agent_caretaker.db") as db:
        db.execute("UPDATE caretaker_meta SET value=? WHERE key='last_scan'", (old,))
    stale = caretaker.status()
    assert stale["coverage"] == "stale"
    assert stale["last_scan"] == old


def test_local_inspect_returns_at_most_five_run_references_without_persisting_raw_ids(
        tmp_path: Path, capsys) -> None:
    run_db = _run_db(tmp_path)
    _inbox_db(tmp_path)
    _audit_db(tmp_path)
    run_ids = [f"synthetic-private-run-{index}" for index in range(6)]
    for run_id in run_ids:
        _add_failed_run(run_db, run_id, steps=((0, "llm", "error"),))
    caretaker = AgentCaretaker(data_dir=tmp_path, project_root=tmp_path)
    caretaker.scan()
    status = caretaker.status()
    assert len(status["issues"]) == 1
    key = status["issues"][0]["issue_key"]
    references = caretaker.inspect(key)["references"]
    assert len(references) == 5
    assert all(ref["source"] == "run" and ref["run_id"] in run_ids for ref in references)
    assert len({ref["run_id"] for ref in references}) == 5
    with pytest.raises(ValueError):
        caretaker.inspect(key, limit=6)

    public_status = json.dumps(status, ensure_ascii=False)
    queue_bytes = (tmp_path / "agent_caretaker.db").read_bytes()
    for run_id in run_ids:
        assert run_id not in public_status
        assert run_id.encode() not in queue_bytes
    _assert_no_private_data(tmp_path, status, caretaker.inspect(key))

    from scripts.agent_caretaker import main
    assert main(["inspect", key, "--limit", "5", "--data-dir", str(tmp_path)]) == 0
    output = capsys.readouterr()
    assert len(json.loads(output.out)["references"]) == 5
    assert output.err == ""


def test_local_inspect_locates_feedback_and_audit_ids_without_user_text(tmp_path: Path) -> None:
    _run_db(tmp_path)
    inbox = _inbox_db(tmp_path)
    audit = _audit_db(tmp_path)
    with sqlite3.connect(inbox) as db:
        db.execute(
            "INSERT INTO improvement_inbox(feedback_id,run_id,status,last_observed_step,source_digest) "
            "VALUES(?,?,?,?,?)",
            (37, "synthetic-feedback-run", "pending", "review", "b" * 64),
        )
    with sqlite3.connect(audit) as db:
        db.execute(
            "INSERT INTO audit_log(id,user_id,action,target,status_code,detail) "
            "VALUES(?,?,?,?,?,?)",
            (73, PRIVATE_MARKERS[0], "chat_enhanced", "/api/chat/enhanced", 503,
             PRIVATE_MARKERS[3] + " " + PRIVATE_MARKERS[4]),
        )
    caretaker = AgentCaretaker(data_dir=tmp_path, project_root=tmp_path)
    caretaker.scan()
    issues = _issues(caretaker)
    assert len(issues) == 2
    by_code = {issue["code"]: issue["issue_key"] for issue in issues}
    feedback_refs = caretaker.inspect(by_code["NEGATIVE_FEEDBACK"])["references"]
    audit_refs = caretaker.inspect(by_code["HTTP_5XX"])["references"]
    assert feedback_refs == [{"source": "feedback", "feedback_id": 37,
                              "run_id": "synthetic-feedback-run"}]
    assert audit_refs == [{"source": "audit", "audit_id": 73}]
    _assert_no_private_data(tmp_path, caretaker.status(), {"feedback": feedback_refs, "audit": audit_refs})
    public_status = json.dumps(caretaker.status(), ensure_ascii=False)
    queue_bytes = (tmp_path / "agent_caretaker.db").read_bytes()
    assert "synthetic-feedback-run" not in public_status
    assert b"synthetic-feedback-run" not in queue_bytes


def test_cli_emits_json_and_invalid_transition_is_nonzero(tmp_path: Path, capsys) -> None:
    from scripts.agent_caretaker import main

    assert main(["status", "--data-dir", str(tmp_path)]) == 0
    output = capsys.readouterr()
    assert isinstance(json.loads(output.out), dict)
    assert output.err == ""

    assert main(["--data-dir", str(tmp_path), "resolve", "unknown-key", "--evidence", "missing.md"]) != 0
    output = capsys.readouterr()
    assert output.out == ""
    assert json.loads(output.err)["ok"] is False
