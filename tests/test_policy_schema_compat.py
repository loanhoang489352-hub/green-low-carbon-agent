"""Policy schema regression uses only temporary SQLite databases and files."""
import hashlib
import sqlite3

from db_schema import POLICY_TABLES, SCHEMAS, ensure_policy_schema
from policy.updater import PolicyUpdater


OLD_POLICY_SQL = """CREATE TABLE policies (
    id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL,
    source TEXT NOT NULL, url TEXT, content TEXT NOT NULL,
    publish_date TEXT, fetched_at TEXT NOT NULL, UNIQUE(title, source)
)"""
OLD_LOG_SQL = """CREATE TABLE update_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, source TEXT NOT NULL,
    checked_at TEXT NOT NULL, has_update INTEGER DEFAULT 0, error TEXT
)"""


def make_legacy(db_path):
    with sqlite3.connect(db_path) as conn:
        conn.execute(OLD_POLICY_SQL)
        conn.execute(OLD_LOG_SQL)
        conn.execute("INSERT INTO policies(id,title,source,url,content,publish_date,fetched_at) VALUES (42,?,?,?,?,?,?)",
                     ("已有政策", "synthetic source", "https://example.invalid/policy", "原有正文", "2026-10-01", "2026-10-02T03:00:00"))
        conn.execute("INSERT INTO update_logs(id,source,checked_at,has_update,error) VALUES (7,?,?,1,?)",
                     ("synthetic source", "2026-10-02T03:00:00", "old synthetic error"))


def snapshot(db_path):
    with sqlite3.connect(db_path) as conn:
        return (conn.execute("SELECT * FROM policies ORDER BY id").fetchall(),
                conn.execute("SELECT * FROM update_logs ORDER BY id").fetchall())


def test_fresh_registry_schema_and_updater_agree(tmp_path):
    db_path = tmp_path / "fresh.db"
    tables = next(tables for _, name, tables in SCHEMAS if name == "policy_updates")
    assert tables is POLICY_TABLES
    with sqlite3.connect(db_path) as conn:
        for _, sql in tables:
            conn.execute(sql)
        columns = {row[1] for row in conn.execute("PRAGMA table_info(policies)")}
        assert {"policy_id", "category", "source_url", "status", "created_at", "updated_at"} <= columns
    updater = PolicyUpdater(db_path, tmp_path / "kb")
    assert updater.get_latest_policies() == []
    policy_id = updater.add_policy("synthetic policy", "synthetic content", "能源政策", "synthetic source",
                                   publish_date="2026-10-09", key_points=["synthetic point"])
    assert updater.get_latest_policies()[0]["id"] == policy_id
    assert updater.get_policy_by_id(policy_id)["content"] == "synthetic content"
    updater._log_update("synthetic source", added=2)
    with sqlite3.connect(db_path) as conn:
        assert conn.execute("SELECT items_added FROM update_logs").fetchone() == (2,)


def test_legacy_migration_preserves_rows_and_compatible_writes(tmp_path):
    db_path = tmp_path / "legacy.db"
    make_legacy(db_path)
    updater = PolicyUpdater(db_path, tmp_path / "kb")
    policies = updater.get_latest_policies()
    assert len(policies) == 1
    expected_id = hashlib.md5("已有政策2026-10-01".encode()).hexdigest()[:16]
    assert policies[0]["id"] == expected_id
    detail = updater.get_policy_by_id(expected_id)
    assert detail["title"] == "已有政策"
    assert detail["content"] == "原有正文"
    assert detail["source_url"] == "https://example.invalid/policy"
    assert detail["created_at"] == "2026-10-02T03:00:00"
    assert detail["updated_at"] == "2026-10-02T03:00:00"
    assert detail["key_points"] == []
    with sqlite3.connect(db_path) as conn:
        assert conn.execute("SELECT id, url, fetched_at FROM policies").fetchone() == (42, "https://example.invalid/policy", "2026-10-02T03:00:00")
        assert conn.execute("SELECT id, checked_at, created_at, error, error_message FROM update_logs").fetchone() == (7, "2026-10-02T03:00:00", "2026-10-02T03:00:00", "old synthetic error", "old synthetic error")
    # Old fetched_at/checked_at remain NOT NULL: subsequent writes must include them.
    new_id = updater.add_policy("new synthetic policy", "new content", "交通政策", "new source")
    assert updater.get_policy_by_id(new_id)["content"] == "new content"
    updater._log_update("new source", added=1)
    with sqlite3.connect(db_path) as conn:
        assert conn.execute("SELECT fetched_at FROM policies WHERE policy_id = ?", (new_id,)).fetchone()[0]
        new_log = conn.execute("SELECT checked_at, created_at, has_update, items_added FROM update_logs WHERE id != 7").fetchone()
        assert new_log[0] == new_log[1]
        assert new_log[2:] == (1, 1)
    # Updating the same title/source with another date must not hit the old UNIQUE constraint.
    assert updater.add_policy("已有政策", "更新正文", "能源政策", "synthetic source",
                              publish_date="2026-10-09") == expected_id
    assert len(updater.get_latest_policies()) == 2
    assert updater.get_policy_by_id(expected_id)["content"] == "更新正文"


def test_migration_is_idempotent_and_indexes_follow_columns(tmp_path):
    db_path = tmp_path / "legacy.db"
    make_legacy(db_path)
    with sqlite3.connect(db_path) as conn:
        ensure_policy_schema(conn)
    once = snapshot(db_path)
    with sqlite3.connect(db_path) as conn:
        ensure_policy_schema(conn)
        indexes = {row[1] for row in conn.execute("PRAGMA index_list(policies)")}
        assert {"idx_policies_category", "idx_policies_publish_date", "idx_policies_policy_id"} <= indexes
    assert snapshot(db_path) == once
    PolicyUpdater(db_path, tmp_path / "kb")
    assert snapshot(db_path) == once


def test_registry_startup_upgrades_legacy_before_updater(tmp_path, monkeypatch):
    import db_schema
    db_path = tmp_path / "legacy.db"
    make_legacy(db_path)
    monkeypatch.setattr(db_schema, "SCHEMAS", [(str(db_path), "policy_updates", POLICY_TABLES)])
    monkeypatch.setattr(db_schema, "ensure_data_dirs", lambda: None)
    # Other migrations use unrelated global paths; keep this test policy-only.
    monkeypatch.setattr(db_schema, "_migrate_existing_columns", lambda: None)
    db_schema.init_all_schemas()
    updater = PolicyUpdater(db_path, tmp_path / "kb")
    assert updater.get_latest_policies()[0]["title"] == "已有政策"


def test_legacy_same_title_different_sources_keep_distinct_rows(tmp_path):
    db_path = tmp_path / "legacy.db"
    make_legacy(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute("INSERT INTO policies(title,source,content,publish_date,fetched_at) VALUES (?,?,?,?,?)",
                     ("已有政策", "second synthetic source", "另一正文", "2026-10-01", "2026-10-03T03:00:00"))
    updater = PolicyUpdater(db_path, tmp_path / "kb")
    policies = updater.get_latest_policies()
    assert len(policies) == 2
    assert len({p["id"] for p in policies}) == 2
    assert {p["source"] for p in policies} == {"synthetic source", "second synthetic source"}
    assert {updater.get_policy_by_id(p["id"])["content"] for p in policies} == {"原有正文", "另一正文"}


def test_current_schema_preserves_existing_policy_id_and_inactive_status(tmp_path):
    db_path = tmp_path / "current.db"
    updater = PolicyUpdater(db_path, tmp_path / "kb")
    policy_id = updater.add_policy("synthetic", "existing content", "能源政策", "source", key_points=["saved point"])
    with sqlite3.connect(db_path) as conn:
        conn.execute("UPDATE policies SET status = 'inactive' WHERE policy_id = ?", (policy_id,))
    before = snapshot(db_path)
    updater = PolicyUpdater(db_path, tmp_path / "kb")
    assert snapshot(db_path) == before
    assert updater.get_latest_policies() == []
    assert updater.get_policy_by_id(policy_id)["status"] == "inactive"
    assert updater.get_policy_by_id(policy_id)["key_points"] == ["saved point"]
