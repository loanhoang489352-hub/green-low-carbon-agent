"""
技能市场持久化层(SQLite)

表:
  skill_installs —— 已安装技能包(名字 / 版本 / 来源 / 校验和 / 启用位 / 清单 JSON)
  skill_market_state —— 市场级 KV(远程目录缓存、上次刷新时间等)

为什么不用 JSON 文件:安装/卸载是低频写,但读取(每次列目录)很频繁,
而且需要和 runs/skill 的其它状态一起做原子更新 —— SQLite 的 WAL 事务更省心。
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from paths import SKILL_MARKET_DB

_LOCK = threading.RLock()

_SCHEMA = [
    """
    CREATE TABLE IF NOT EXISTS skill_installs (
        name TEXT PRIMARY KEY,
        version TEXT NOT NULL DEFAULT '0.0.0',
        source TEXT NOT NULL DEFAULT '',
        installed_at REAL NOT NULL DEFAULT 0,
        updated_at REAL NOT NULL DEFAULT 0,
        enabled INTEGER NOT NULL DEFAULT 1,
        checksum TEXT NOT NULL DEFAULT '',
        path TEXT NOT NULL DEFAULT '',
        manifest TEXT NOT NULL DEFAULT '{}',
        status TEXT NOT NULL DEFAULT 'installed'
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS skill_market_state (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL DEFAULT '',
        updated_at REAL NOT NULL DEFAULT 0
    )
    """,
]


def _connect() -> sqlite3.Connection:
    Path(SKILL_MARKET_DB).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(SKILL_MARKET_DB), timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def init_schema() -> None:
    """幂等初始化(启动时调用)。"""
    with _LOCK:
        conn = _connect()
        try:
            for sql in _SCHEMA:
                conn.execute(sql)
            conn.commit()
        finally:
            conn.close()


def _row_to_record(row: sqlite3.Row) -> Dict[str, Any]:
    try:
        manifest = json.loads(row["manifest"] or "{}")
    except (TypeError, ValueError):
        manifest = {}
    return {
        "name": row["name"],
        "version": row["version"],
        "source": row["source"],
        "installed_at": row["installed_at"],
        "updated_at": row["updated_at"],
        "enabled": bool(row["enabled"]),
        "checksum": row["checksum"],
        "path": row["path"],
        "manifest": manifest,
        "status": row["status"],
    }


def list_installs() -> List[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            rows = conn.execute(
                "SELECT * FROM skill_installs ORDER BY installed_at DESC"
            ).fetchall()
        finally:
            conn.close()
    return [_row_to_record(row) for row in rows]


def get_install(name: str) -> Optional[Dict[str, Any]]:
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute(
                "SELECT * FROM skill_installs WHERE name = ?", (name,)
            ).fetchone()
        finally:
            conn.close()
    return _row_to_record(row) if row else None


def upsert_install(record: Dict[str, Any]) -> None:
    now = time.time()
    with _LOCK:
        conn = _connect()
        try:
            conn.execute(
                """
                INSERT INTO skill_installs
                    (name, version, source, installed_at, updated_at, enabled,
                     checksum, path, manifest, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(name) DO UPDATE SET
                    version=excluded.version,
                    source=excluded.source,
                    updated_at=excluded.updated_at,
                    enabled=excluded.enabled,
                    checksum=excluded.checksum,
                    path=excluded.path,
                    manifest=excluded.manifest,
                    status=excluded.status
                """,
                (
                    record["name"],
                    record.get("version", "0.0.0"),
                    record.get("source", ""),
                    float(record.get("installed_at") or now),
                    float(record.get("updated_at") or now),
                    1 if record.get("enabled", True) else 0,
                    record.get("checksum", ""),
                    record.get("path", ""),
                    json.dumps(record.get("manifest") or {}, ensure_ascii=False),
                    record.get("status", "installed"),
                ),
            )
            conn.commit()
        finally:
            conn.close()


def remove_install(name: str) -> bool:
    with _LOCK:
        conn = _connect()
        try:
            cursor = conn.execute("DELETE FROM skill_installs WHERE name = ?", (name,))
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()


def set_enabled(name: str, enabled: bool) -> bool:
    with _LOCK:
        conn = _connect()
        try:
            cursor = conn.execute(
                "UPDATE skill_installs SET enabled = ?, updated_at = ? WHERE name = ?",
                (1 if enabled else 0, time.time(), name),
            )
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()


def set_state(key: str, value: str) -> None:
    with _LOCK:
        conn = _connect()
        try:
            conn.execute(
                """
                INSERT INTO skill_market_state (key, value, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at
                """,
                (key, value, time.time()),
            )
            conn.commit()
        finally:
            conn.close()


def get_state(key: str, default: str = "") -> str:
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute(
                "SELECT value FROM skill_market_state WHERE key = ?", (key,)
            ).fetchone()
        finally:
            conn.close()
    return row["value"] if row else default


__all__ = [
    "init_schema",
    "list_installs",
    "get_install",
    "upsert_install",
    "remove_install",
    "set_enabled",
    "set_state",
    "get_state",
]
