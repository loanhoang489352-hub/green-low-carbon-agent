"""Selective migration regressions using synthetic databases only.

This module never imports the application or opens the live data directories.
"""
from __future__ import annotations

import base64
import errno
import hashlib
import importlib.util
import json
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography.fernet import Fernet


OWNER = "owner-synthetic-id"
OTHER = "other-synthetic-id"
USERNAME = "rdkzqd"
OLD = "2026-10-01T08:00:00"
NEW = "2026-10-09T09:00:00"
PASSWORD_HASH = "synthetic-password-hash-do-not-print"
PERSONAL_KEY = "synthetic-personal-api-key-do-not-print"


def _db(root, name, sql, statements=()):
    root.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(root / name) as conn:
        conn.executescript(sql)
        for statement, values in statements:
            conn.execute(statement, values)


def _rows(root, db, table):
    path = root / db
    if not path.exists():
        return []
    with sqlite3.connect(path) as conn:
        conn.row_factory = sqlite3.Row
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
            return []
        return [dict(row) for row in conn.execute(f'SELECT * FROM "{table}"')]


def _dump(root):
    result = {}
    for path in root.rglob("*"):
        if path.is_file() and path.suffix == ".db":
            with sqlite3.connect(path) as conn:
                result[str(path.relative_to(root))] = "\n".join(conn.iterdump())
        elif path.is_file() and not path.name.endswith(("-wal", "-shm")):
            result[str(path.relative_to(root))] = path.read_bytes()
    return result


def _fernet_from_secret(secret):
    key = base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest())
    return Fernet(key)


@pytest.fixture(scope="module")
def migrate():
    script = Path(__file__).resolve().parents[1] / "scripts" / "migrate_account.py"
    spec = importlib.util.spec_from_file_location("isolated_account_migration", script)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module.migrate_account


@pytest.fixture
def migration_data(tmp_path):
    source, target = tmp_path / "source", tmp_path / "target"
    source.mkdir()
    target.mkdir()
    account_sql = """
        CREATE TABLE accounts(account_id TEXT PRIMARY KEY, username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL, created_at TEXT NOT NULL, last_login TEXT,
            is_active INTEGER DEFAULT 1);
        CREATE TABLE account_profiles(account_id TEXT PRIMARY KEY, user_id TEXT UNIQUE NOT NULL,
            created_at TEXT NOT NULL);
        CREATE TABLE user_sessions(session_id TEXT PRIMARY KEY, account_id TEXT NOT NULL,
            created_at TEXT NOT NULL, expires_at TEXT NOT NULL, is_valid INTEGER DEFAULT 1);
        CREATE TABLE sessions(session_id TEXT PRIMARY KEY, account_id TEXT, user_id TEXT,
            created_at TEXT NOT NULL, expires_at TEXT NOT NULL);
        CREATE TABLE audit_log(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT,
            action TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE user_llm_keys(user_id TEXT PRIMARY KEY, api_key_encrypted TEXT NOT NULL,
            provider TEXT NOT NULL, model TEXT, updated_at TEXT NOT NULL);
    """
    _db(source, "accounts.db", account_sql)
    _db(target, "accounts.db", account_sql,
        [("INSERT INTO audit_log(user_id,action,created_at) VALUES(?,?,?)",
          ("existing-public-user", "target-preserve", NEW))])
    source_secret = "source-synthetic-encryption-secret"
    target_secret = "target-independent-synthetic-encryption-secret"
    source_env, target_env = tmp_path / "source.env", tmp_path / "target.env"
    source_env.write_text(f"LLM_KEY_MASTER_SECRET={source_secret}\n", encoding="utf-8")
    target_env.write_text(f"LLM_KEY_MASTER_SECRET={target_secret}\n", encoding="utf-8")
    source_token = _fernet_from_secret(source_secret).encrypt(PERSONAL_KEY.encode()).decode()
    with sqlite3.connect(source / "accounts.db") as conn:
        for uid, username in ((OWNER, USERNAME), (OTHER, "another-synthetic-user")):
            conn.execute("INSERT INTO accounts VALUES(?,?,?,?,?,?)", (uid, username, PASSWORD_HASH, OLD, OLD, 1))
            conn.execute("INSERT INTO account_profiles VALUES(?,?,?)", (uid, uid, OLD))
            conn.execute("INSERT INTO user_sessions VALUES(?,?,?,?,?)", (f"session-{uid}", uid, OLD, NEW, 1))
            conn.execute("INSERT INTO sessions VALUES(?,?,?,?,?)", (f"legacy-{uid}", uid, uid, OLD, NEW))
            conn.execute("INSERT INTO audit_log(user_id,action,created_at) VALUES(?,?,?)", (uid, "source-only", OLD))
            conn.execute("INSERT INTO user_llm_keys VALUES(?,?,?,?,?)", (uid, source_token, "deepseek", "deepseek-chat", OLD))
    _db(source, "user_profiles.db", """
        CREATE TABLE user_profiles(user_id TEXT PRIMARY KEY,profile_data TEXT,created_at TEXT,
            updated_at TEXT,last_interaction TEXT,conversation_count INTEGER);
        CREATE TABLE profiles(user_id TEXT PRIMARY KEY,basic_info TEXT,updated_at TEXT);
        CREATE TABLE profile_graph_nodes(user_id TEXT,node_id TEXT,payload TEXT,
            PRIMARY KEY(user_id,node_id));
        CREATE TABLE profile_graph_edges(user_id TEXT,source TEXT,target TEXT,relation TEXT,
            payload TEXT,PRIMARY KEY(user_id,source,target,relation));
        CREATE TABLE profile_fact_evidence(user_id TEXT,field TEXT,version INTEGER,value_json TEXT,
            source TEXT,status TEXT,observed_at TEXT,PRIMARY KEY(user_id,field,version));
    """)
    with sqlite3.connect(source / "user_profiles.db") as conn:
        for uid in (OWNER, OTHER):
            profile = json.dumps({"user_id": uid, "basic_info": {"region": "synthetic-city"},
                                  "onboarding_completed": True, "family_size": 5})
            conn.execute("INSERT INTO user_profiles VALUES(?,?,?,?,?,?)", (uid, profile, OLD, OLD, OLD, 4))
            conn.execute("INSERT INTO profiles VALUES(?,?,?)", (uid, "{}", OLD))
            conn.execute("INSERT INTO profile_graph_nodes VALUES(?,?,?)", (uid, f"node-{uid}", profile))
            conn.execute("INSERT INTO profile_graph_edges VALUES(?,?,?,?,?)", (uid, uid, f"node-{uid}", "has", "{}"))
            conn.execute("INSERT INTO profile_fact_evidence VALUES(?,?,?,?,?,?,?)", (uid, "family_size", 1, "5", "synthetic", "confirmed", OLD))
    _db(source, "short_term.db", """
        CREATE TABLE conversations(conversation_id TEXT PRIMARY KEY,payload TEXT NOT NULL,updated_at TEXT NOT NULL);
        CREATE TABLE conversation_meta(conversation_id TEXT PRIMARY KEY,user_id TEXT,message_count INTEGER,
            last_activity TEXT,created_at TEXT);
    """)
    with sqlite3.connect(source / "short_term.db") as conn:
        for uid in (OWNER, OTHER):
            conn.execute("INSERT INTO conversation_meta VALUES(?,?,?,?,?)", (f"conv-{uid}", uid, 2, OLD, OLD))
            conn.execute("INSERT INTO conversations VALUES(?,?,?)", (f"conv-{uid}", json.dumps([{"role": "user", "content": f"synthetic-history-{uid}"}]), OLD))
        # No owning meta means this conversation must never cross environments.
        conn.execute("INSERT INTO conversations VALUES(?,?,?)", ("orphan-conversation", "[]", OLD))
    owned = {
        "long_term_memory.db": ["user_memories", "user_preferences"],
        "behavior_tracker.db": ["behavior_events", "user_goals", "user_achievements", "carbon_footprint_log"],
        "energy_actions.db": ["energy_plans", "energy_completions", "energy_daily_streak"],
        "households.db": ["household_profiles", "household_plans", "energy_weeks", "energy_week_history"],
        "dialogue_state.db": ["dialogue_state"],
        "feedback.db": ["message_feedback"],
    }
    for db, tables in owned.items():
        for table in tables:
            _db(source, db, f'CREATE TABLE IF NOT EXISTS "{table}" (id INTEGER PRIMARY KEY AUTOINCREMENT,user_id TEXT NOT NULL,payload TEXT,updated_at TEXT);',
                [(f'INSERT INTO "{table}"(user_id,payload,updated_at) VALUES(?,?,?)', (uid, f"synthetic-{table}-{uid}", OLD)) for uid in (OWNER, OTHER)])
    report = Path("reports") / "by-user" / OWNER / "2026" / "10" / "owner-report.html"
    date_report = Path("reports") / "by-date" / "2026-10-09" / report.name
    for relative in (report, date_report):
        path = source / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("<html>synthetic owner report</html>", encoding="utf-8")
    for relative in (Path("reports/by-user") / OTHER / "other-report.html",
                     Path("reports/by-date/2026-10-09/other-report.html"),
                     Path("reports/by-date/2026-10-08/owner-report.html")):
        path = source / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("<html>unrelated report</html>", encoding="utf-8")
    return SimpleNamespace(source=source, target=target, source_env=source_env, target_env=target_env,
                           source_secret=source_secret, target_secret=target_secret,
                           backup_root=tmp_path / "backups", owned=owned,
                           report=report, date_report=date_report, source_token=source_token)


def _run(migrate, data, apply=True):
    return migrate(data.source, data.target, USERNAME, apply=apply,
                   backup_root=data.backup_root, source_env=data.source_env, target_env=data.target_env)


def test_preview_is_read_only_and_does_not_leak_secrets(migrate, migration_data, capsys):
    data = migration_data
    before_source, before_target = _dump(data.source), _dump(data.target)
    result = _run(migrate, data, apply=False)
    assert _dump(data.source) == before_source
    assert _dump(data.target) == before_target
    output = json.dumps(result, ensure_ascii=False) + str(capsys.readouterr())
    for secret in (PASSWORD_HASH, PERSONAL_KEY, data.source_secret, data.target_secret, data.source_token):
        assert secret not in output


def test_only_selected_account_profile_graph_and_owned_history_are_copied(migrate, migration_data):
    data = migration_data
    before_source = _dump(data.source)
    _run(migrate, data)
    accounts = _rows(data.target, "accounts.db", "accounts")
    assert [(row["account_id"], row["username"], row["password_hash"]) for row in accounts] == [(OWNER, USERNAME, PASSWORD_HASH)]
    assert [row["user_id"] for row in _rows(data.target, "accounts.db", "account_profiles")] == [OWNER]
    for table in ("user_profiles", "profiles", "profile_graph_nodes", "profile_graph_edges", "profile_fact_evidence"):
        rows = _rows(data.target, "user_profiles.db", table)
        assert len(rows) == 1
        assert rows[0]["user_id"] == OWNER
    assert [row["conversation_id"] for row in _rows(data.target, "short_term.db", "conversations")] == [f"conv-{OWNER}"]
    assert [row["user_id"] for row in _rows(data.target, "short_term.db", "conversation_meta")] == [OWNER]
    for db, tables in data.owned.items():
        for table in tables:
            rows = _rows(data.target, db, table)
            assert len(rows) == 1, (db, table)
            assert rows[0]["user_id"] == OWNER
    assert _dump(data.source) == before_source


def test_sessions_and_source_audit_are_excluded_target_audit_preserved(migrate, migration_data):
    _run(migrate, migration_data)
    target = migration_data.target
    assert _rows(target, "accounts.db", "user_sessions") == []
    assert _rows(target, "accounts.db", "sessions") == []
    assert [row["action"] for row in _rows(target, "accounts.db", "audit_log")] == ["target-preserve"]


def test_missing_target_tables_reuse_source_ddl(migrate, migration_data):
    data = migration_data
    _run(migrate, data)
    with sqlite3.connect(data.source / "user_profiles.db") as source, sqlite3.connect(data.target / "user_profiles.db") as target:
        for table in ("user_profiles", "profiles", "profile_graph_nodes", "profile_graph_edges", "profile_fact_evidence"):
            assert list(source.execute(f'PRAGMA table_info("{table}")')) == list(target.execute(f'PRAGMA table_info("{table}")'))


def test_personal_key_reencrypted_with_independent_target_secret(migrate, migration_data):
    data = migration_data
    _run(migrate, data)
    keys = _rows(data.target, "accounts.db", "user_llm_keys")
    assert len(keys) == 1
    assert keys[0]["user_id"] == OWNER
    token = keys[0]["api_key_encrypted"]
    assert token != data.source_token
    assert _fernet_from_secret(data.target_secret).decrypt(token.encode()).decode() == PERSONAL_KEY
    assert not (data.target / ".llm_key_secret").exists()


def test_file_master_key_is_not_shared_and_new_target_key_is_generated(migrate, migration_data):
    data = migration_data
    source_key = Fernet.generate_key()
    (data.source / ".llm_key_secret").write_bytes(source_key)
    data.source_env.write_text("", encoding="utf-8")
    data.target_env.write_text("", encoding="utf-8")
    with sqlite3.connect(data.source / "accounts.db") as conn:
        conn.execute("UPDATE user_llm_keys SET api_key_encrypted=? WHERE user_id=?",
                     (Fernet(source_key).encrypt(PERSONAL_KEY.encode()).decode(), OWNER))
    _run(migrate, data)
    target_key = (data.target / ".llm_key_secret").read_bytes().strip()
    assert target_key != source_key
    token = _rows(data.target, "accounts.db", "user_llm_keys")[0]["api_key_encrypted"]
    assert Fernet(target_key).decrypt(token.encode()).decode() == PERSONAL_KEY
    assert (data.source / ".llm_key_secret").read_bytes() == source_key


def test_existing_target_file_key_and_other_users_key_are_preserved(migrate, migration_data):
    data = migration_data
    target_key = Fernet.generate_key()
    target_token = Fernet(target_key).encrypt(b"another-synthetic-public-key").decode()
    (data.target / ".llm_key_secret").write_bytes(target_key)
    data.target_env.write_text("", encoding="utf-8")
    with sqlite3.connect(data.target / "accounts.db") as conn:
        conn.execute("INSERT INTO user_llm_keys VALUES(?,?,?,?,?)",
                     ("unrelated-public-user", target_token, "deepseek", "deepseek-chat", NEW))
    _run(migrate, data)
    assert (data.target / ".llm_key_secret").read_bytes() == target_key
    keys = {row["user_id"]: row for row in _rows(data.target, "accounts.db", "user_llm_keys")}
    assert keys["unrelated-public-user"]["api_key_encrypted"] == target_token
    assert Fernet(target_key).decrypt(keys[OWNER]["api_key_encrypted"].encode()).decode() == PERSONAL_KEY


def test_undecryptable_key_fails_before_any_target_commit(migrate, migration_data):
    data = migration_data
    with sqlite3.connect(data.source / "accounts.db") as conn:
        conn.execute("UPDATE user_llm_keys SET api_key_encrypted=? WHERE user_id=?", ("invalid-ciphertext", OWNER))
    before = _dump(data.target)
    with pytest.raises(Exception):
        _run(migrate, data)
    assert _dump(data.target) == before


def test_report_files_copy_only_owner_and_matching_by_date_contents(migrate, migration_data):
    data = migration_data
    _run(migrate, data)
    assert (data.target / data.report).read_bytes() == (data.source / data.report).read_bytes()
    assert (data.target / data.date_report).read_bytes() == (data.source / data.date_report).read_bytes()
    copied = {p.relative_to(data.target).as_posix() for p in (data.target / "reports").rglob("*") if p.is_file()}
    assert copied == {data.report.as_posix(), data.date_report.as_posix()}


def test_second_apply_is_idempotent(migrate, migration_data):
    data = migration_data
    _run(migrate, data)
    first = _dump(data.target)
    _run(migrate, data)
    assert _dump(data.target) == first


def test_newer_target_owned_rows_are_preserved(migrate, migration_data):
    data = migration_data
    _run(migrate, data)
    with sqlite3.connect(data.target / "user_profiles.db") as conn:
        conn.execute("UPDATE user_profiles SET profile_data=?,updated_at=? WHERE user_id=?", ('{"newer_public_profile": true}', NEW, OWNER))
    with sqlite3.connect(data.target / "short_term.db") as conn:
        conn.execute("UPDATE conversations SET payload=?,updated_at=? WHERE conversation_id=?", ('[{"content":"newer public history"}]', NEW, f"conv-{OWNER}"))
    with sqlite3.connect(data.target / "accounts.db") as conn:
        conn.execute("UPDATE accounts SET password_hash=?,last_login=? WHERE account_id=?", ("newer-public-password-hash", NEW, OWNER))
    _run(migrate, data)
    assert _rows(data.target, "user_profiles.db", "user_profiles")[0]["profile_data"] == '{"newer_public_profile": true}'
    assert _rows(data.target, "short_term.db", "conversations")[0]["payload"] == '[{"content":"newer public history"}]'
    assert _rows(data.target, "accounts.db", "accounts")[0]["password_hash"] == "newer-public-password-hash"


@pytest.mark.parametrize("account_id,username", [("different-owner", USERNAME), (OWNER, "different-username")])
def test_identity_conflicts_reject_without_modifying_target(migrate, migration_data, account_id, username):
    data = migration_data
    with sqlite3.connect(data.target / "accounts.db") as conn:
        conn.execute("INSERT INTO accounts VALUES(?,?,?,?,?,?)", (account_id, username, "different-public-hash", NEW, NEW, 1))
    before = _dump(data.target)
    with pytest.raises(Exception):
        _run(migrate, data)
    assert _dump(data.target) == before


def test_account_profile_owner_conflict_rejects_before_any_commit(migrate, migration_data):
    data = migration_data
    with sqlite3.connect(data.target / "accounts.db") as conn:
        conn.execute("INSERT INTO account_profiles VALUES(?,?,?)", ("different-account", OWNER, NEW))
    before = _dump(data.target)
    with pytest.raises(Exception):
        _run(migrate, data)
    assert _dump(data.target) == before


def test_backup_contains_committed_wal_rows(migrate, migration_data, monkeypatch):
    data = migration_data
    conn = sqlite3.connect(data.target / "accounts.db")
    module = sys.modules[migrate.__module__]
    original_backup = module.backup_database
    wal_observed_in_backup = []

    def close_writer_after_backup(source, destination):
        original_backup(source, destination)
        if source.resolve() == (data.target / "accounts.db").resolve():
            # The open writer retained its uncheckpointed committed WAL until
            # the backup completed. Release it before changing journal mode.
            with sqlite3.connect(destination) as backup:
                wal_observed_in_backup.extend(row[0] for row in backup.execute("SELECT action FROM audit_log"))
            conn.close()

    monkeypatch.setattr(module, "backup_database", close_writer_after_backup)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA wal_autocheckpoint=0")
        conn.execute("INSERT INTO audit_log(user_id,action,created_at) VALUES(?,?,?)", ("public-owner", "wal-committed", NEW))
        conn.commit()
        assert Path(str(data.target / "accounts.db") + "-wal").stat().st_size > 0
        _run(migrate, data)
    finally:
        conn.close()
    assert "wal-committed" in wal_observed_in_backup
    with sqlite3.connect(data.target / "accounts.db") as target:
        assert target.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    backups = list(data.backup_root.rglob("accounts.db"))
    assert backups
    found = False
    for path in backups:
        with sqlite3.connect(path) as backup:
            actions = [row[0] for row in backup.execute("SELECT action FROM audit_log")]
            if "wal-committed" in actions:
                found = True
                assert backup.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] == 0
    assert found, "backup must include committed rows that were still in the target WAL"


@pytest.mark.parametrize("failure_phase", ["sql", "files"])
def test_failure_rolls_back_all_database_and_new_file_writes(migrate, migration_data, monkeypatch, failure_phase):
    data = migration_data
    # Exercise rollback of a newly generated production master key as well.
    data.target_env.write_text("", encoding="utf-8")
    before = _dump(data.target)
    module = sys.modules[migrate.__module__]
    original = module.existing

    def fail_after_progress(conn, item, row, alias="main"):
        reached = ((failure_phase == "sql" and alias != "main" and item["table"] == "user_profiles")
                   or (failure_phase == "files" and (data.target / data.report).exists()))
        if reached:
            raise RuntimeError("synthetic injected migration failure")
        return original(conn, item, row, alias)

    monkeypatch.setattr(module, "existing", fail_after_progress)
    with pytest.raises(RuntimeError, match="synthetic injected"):
        _run(migrate, data)
    assert _dump(data.target) == before
    assert not (data.target / ".llm_key_secret").exists()
    assert not (data.target / data.report).exists()


@pytest.mark.parametrize("db,table", [("behavior_tracker.db", "behavior_events"), ("households.db", "household_plans")])
def test_integer_primary_key_collision_with_other_public_user_is_rejected(migrate, migration_data, db, table):
    data = migration_data
    _db(data.target, db,
        f'CREATE TABLE "{table}" (id INTEGER PRIMARY KEY AUTOINCREMENT,user_id TEXT NOT NULL,payload TEXT,updated_at TEXT);',
        [(f'INSERT INTO "{table}"(id,user_id,payload,updated_at) VALUES(?,?,?,?)',
          (1, "unrelated-public-owner", "preserve existing public row", NEW))])
    before = _dump(data.target)
    with pytest.raises(Exception):
        _run(migrate, data)
    assert _dump(data.target) == before


def test_different_target_report_content_refuses_without_any_writes(migrate, migration_data):
    data = migration_data
    path = data.target / data.report
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("<html>existing public report must be preserved</html>", encoding="utf-8")
    before = _dump(data.target)
    with pytest.raises(Exception):
        _run(migrate, data)
    assert _dump(data.target) == before


def test_only_owner_working_memory_snapshot_is_copied(migrate, migration_data):
    data = migration_data
    path = data.source / "memory_snapshots" / f"{OWNER}.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"user_id": OWNER, "synthetic_workspace": {"current_task": "energy"}}), encoding="utf-8")
    (path.parent / f"{OTHER}.json").write_text(json.dumps({"user_id": OTHER}), encoding="utf-8")
    _run(migrate, data)
    target = data.target / "memory_snapshots" / path.name
    assert target.read_bytes() == path.read_bytes()
    assert not (target.parent / f"{OTHER}.json").exists()
    target.write_text('{"newer_public_workspace": true}', encoding="utf-8")
    _run(migrate, data)
    assert target.read_text(encoding="utf-8") == '{"newer_public_workspace": true}'


def test_account_and_profile_ids_can_differ_without_copying_other_users(migrate, migration_data):
    data = migration_data
    mapped_uid = "legacy-linked-profile-owner"
    with sqlite3.connect(data.source / "accounts.db") as conn:
        conn.execute("UPDATE account_profiles SET user_id=? WHERE account_id=?", (mapped_uid, OWNER))
        conn.execute("UPDATE user_llm_keys SET user_id=? WHERE user_id=?", (mapped_uid, OWNER))
    with sqlite3.connect(data.source / "user_profiles.db") as conn:
        for table in ("user_profiles", "profiles", "profile_graph_nodes", "profile_graph_edges", "profile_fact_evidence"):
            conn.execute(f'UPDATE "{table}" SET user_id=? WHERE user_id=?', (mapped_uid, OWNER))
        row = conn.execute("SELECT profile_data FROM user_profiles WHERE user_id=?", (mapped_uid,)).fetchone()
        profile = json.loads(row[0])
        profile["user_id"] = mapped_uid
        conn.execute("UPDATE user_profiles SET profile_data=? WHERE user_id=?", (json.dumps(profile), mapped_uid))
    with sqlite3.connect(data.source / "short_term.db") as conn:
        conn.execute("UPDATE conversation_meta SET user_id=? WHERE user_id=?", (mapped_uid, OWNER))
    for db, tables in data.owned.items():
        with sqlite3.connect(data.source / db) as conn:
            for table in tables:
                conn.execute(f'UPDATE "{table}" SET user_id=? WHERE user_id=?', (mapped_uid, OWNER))
    (data.source / "reports" / "by-user" / OWNER).rename(data.source / "reports" / "by-user" / mapped_uid)
    _run(migrate, data)
    assert _rows(data.target, "accounts.db", "accounts")[0]["account_id"] == OWNER
    assert _rows(data.target, "accounts.db", "account_profiles")[0]["user_id"] == mapped_uid
    assert [row["user_id"] for row in _rows(data.target, "user_profiles.db", "user_profiles")] == [mapped_uid]
    assert [row["user_id"] for row in _rows(data.target, "short_term.db", "conversation_meta")] == [mapped_uid]
    assert [row["user_id"] for row in _rows(data.target, "accounts.db", "user_llm_keys")] == [mapped_uid]
    assert (data.target / "reports" / "by-user" / mapped_uid / "2026" / "10" / "owner-report.html").is_file()


def test_live_wal_connection_blocks_migration_without_modifying_target(migrate, migration_data):
    data = migration_data
    conn = sqlite3.connect(data.target / "accounts.db")
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA wal_autocheckpoint=0")
        conn.execute("INSERT INTO audit_log(user_id,action,created_at) VALUES(?,?,?)", ("public-owner", "live-writer-preserve", NEW))
        conn.commit()
        before_source, before_target = _dump(data.source), _dump(data.target)
        with pytest.raises(Exception):
            _run(migrate, data)
        assert _dump(data.target) == before_target
        assert _dump(data.source) == before_source
        assert not (data.target / data.report).exists()
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    finally:
        conn.close()


def test_environment_master_secrets_are_stripped_before_deriving_key(migrate, migration_data):
    data = migration_data
    data.source_env.write_text(f'LLM_KEY_MASTER_SECRET="  {data.source_secret}  "\n', encoding="utf-8")
    data.target_env.write_text(f'LLM_KEY_MASTER_SECRET="  {data.target_secret}  "\n', encoding="utf-8")
    _run(migrate, data)
    token = _rows(data.target, "accounts.db", "user_llm_keys")[0]["api_key_encrypted"]
    assert _fernet_from_secret(data.target_secret).decrypt(token.encode()).decode() == PERSONAL_KEY


@pytest.mark.parametrize("failure_file", ["master", "report"])
def test_partial_file_disk_full_failure_cleans_files_and_rolls_back(migrate, migration_data, monkeypatch, failure_file):
    data = migration_data
    data.target_env.write_text("", encoding="utf-8")
    before = _dump(data.target)
    original_open = Path.open
    victim = data.target / (".llm_key_secret" if failure_file == "master" else data.report)
    reached_failure = []

    class PartialWrite:
        def __init__(self, stream):
            self.stream = stream

        def __enter__(self):
            self.stream.__enter__()
            return self

        def __exit__(self, *args):
            return self.stream.__exit__(*args)

        def write(self, content):
            self.stream.write(content[:5])
            self.stream.flush()
            reached_failure.append(True)
            raise OSError(errno.ENOSPC, "synthetic disk full")

    def partial_open(path, mode="r", *args, **kwargs):
        stream = original_open(path, mode, *args, **kwargs)
        if path == victim and mode == "xb":
            return PartialWrite(stream)
        return stream

    monkeypatch.setattr(Path, "open", partial_open)
    with pytest.raises(OSError, match="synthetic disk full"):
        _run(migrate, data)
    assert reached_failure
    assert _dump(data.target) == before
    assert not victim.exists()
    assert not (data.target / ".llm_key_secret").exists()


def test_existing_encrypted_target_rows_without_master_refuse_new_master(migrate, migration_data):
    data = migration_data
    data.target_env.write_text("", encoding="utf-8")
    orphan_token = Fernet(Fernet.generate_key()).encrypt(b"synthetic orphan production key").decode()
    with sqlite3.connect(data.target / "accounts.db") as conn:
        conn.execute("INSERT INTO user_llm_keys VALUES(?,?,?,?,?)", ("public-owner", orphan_token, "deepseek", "deepseek-chat", NEW))
    before = _dump(data.target)
    with pytest.raises(Exception):
        _run(migrate, data)
    assert _dump(data.target) == before
    assert not (data.target / ".llm_key_secret").exists()


@pytest.mark.parametrize("apply", [False, True])
def test_same_source_and_target_master_secret_is_rejected(migrate, migration_data, apply):
    data = migration_data
    data.target_env.write_text(f"LLM_KEY_MASTER_SECRET={data.source_secret}\n", encoding="utf-8")
    before = _dump(data.target)
    with pytest.raises(Exception):
        _run(migrate, data, apply=apply)
    assert _dump(data.target) == before


def test_mismatched_working_memory_snapshot_owner_is_rejected(migrate, migration_data):
    data = migration_data
    snapshot = data.source / "memory_snapshots" / f"{OWNER}.json"
    snapshot.parent.mkdir(parents=True)
    snapshot.write_text(json.dumps({"user_id": OTHER, "private_workspace": "synthetic other user's state"}), encoding="utf-8")
    before_source, before_target = _dump(data.source), _dump(data.target)
    with pytest.raises(Exception):
        _run(migrate, data)
    assert _dump(data.target) == before_target
    assert _dump(data.source) == before_source


def test_every_attached_database_uses_full_rollback_journal_and_restores_wal(migrate, migration_data, monkeypatch):
    data = migration_data
    module = sys.modules[migrate.__module__]
    for source_path in data.source.glob("*.db"):
        target_path = data.target / source_path.name
        with sqlite3.connect(source_path) as source, sqlite3.connect(target_path) as target:
            for (ddl,) in source.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
                table = source.execute("SELECT name FROM sqlite_master WHERE sql=?", (ddl,)).fetchone()[0]
                if not target.execute("SELECT 1 FROM sqlite_master WHERE name=?", (table,)).fetchone():
                    target.execute(ddl)
            assert target.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
    original = module.existing
    seen_aliases = set()

    def check_transaction(conn, item, row, alias="main"):
        if conn.in_transaction:
            seen_aliases.add(alias)
            assert conn.execute(f'PRAGMA "{alias}".journal_mode').fetchone()[0] == "delete"
            assert conn.execute(f'PRAGMA "{alias}".synchronous').fetchone()[0] == 2  # FULL
        return original(conn, item, row, alias)

    monkeypatch.setattr(module, "existing", check_transaction)
    result = _run(migrate, data)
    assert len(seen_aliases) == len(module.TABLES)
    assert result["journal_restore_errors"] == []
    for path in data.target.glob("*.db"):
        with sqlite3.connect(path) as conn:
            assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal", path.name


def test_report_link_normalization_is_limited_to_owned_assistant_report_content(migrate, migration_data):
    data = migration_data
    report_url = "/api/reports/" + data.report.relative_to("reports").as_posix()
    origins = ["http://localhost:8000", "http://127.0.0.1:8000", "http://10.61.14.236:8000"]
    valid = [origin + report_url for origin in origins]
    excluded = ["https://other.example" + report_url,
                "http://localhost:8000/api/reports/by-user/" + OTHER + "/other-report.html",
                "http://localhost:8000/api/reports/by-user/" + OWNER + "/missing-report.html",
                valid[0] + ".different-file"]
    messages = [
        {"role": "user", "content": valid[0]},
        {"role": "assistant", "content": "\n".join(f"[报告]({url})" for url in valid + excluded), "report_metadata": {"url": valid[0]}},
        {"role": "system", "content": valid[0]},
    ]
    payload = json.dumps(messages, ensure_ascii=False)
    with sqlite3.connect(data.source / "short_term.db") as conn:
        conn.execute("UPDATE conversations SET payload=? WHERE conversation_id=?", (payload, f"conv-{OWNER}"))
    before_source = _dump(data.source)
    result = _run(migrate, data)
    assert result["report_links_normalized"] == 3
    migrated = json.loads(_rows(data.target, "short_term.db", "conversations")[0]["payload"])
    assert migrated[0] == messages[0]
    assert migrated[2] == messages[2]
    assert migrated[1]["report_metadata"] == messages[1]["report_metadata"]
    assert migrated[1]["content"] == "\n".join(f"[报告]({url})" for url in [report_url] * 3 + excluded)
    assert _dump(data.source) == before_source
    backup = Path(result["backup_dir"]) / "source" / "short_term.db"
    with sqlite3.connect(backup) as conn:
        assert conn.execute("SELECT payload FROM conversations WHERE conversation_id=?", (f"conv-{OWNER}",)).fetchone()[0] == payload


def test_report_link_preview_counts_nested_assistant_links_without_changing_originals(migrate, migration_data):
    data = migration_data
    url = "http://localhost:8000/api/reports/" + data.report.relative_to("reports").as_posix()
    payload = json.dumps({"messages": [{"role": "assistant", "content": url + "\n" + url},
                                     {"role": "user", "content": url}]}, ensure_ascii=False)
    with sqlite3.connect(data.source / "short_term.db") as conn:
        conn.execute("UPDATE conversations SET payload=? WHERE conversation_id=?", (payload, f"conv-{OWNER}"))
    before_source, before_target = _dump(data.source), _dump(data.target)
    result = _run(migrate, data, apply=False)
    assert result["report_links_normalized"] == 2
    assert _dump(data.source) == before_source
    assert _dump(data.target) == before_target
