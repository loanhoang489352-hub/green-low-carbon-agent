"""
每用户 LLM API key 存储(P17)

修复多租户成本/安全漏洞:此前所有用户共用全局 .env 里的 owner key,
且任意登录用户能通过 /api/settings/api-key 覆盖全局 .env(后写覆盖先写)。

现在:
  - 每个 user_id 存自己的 (provider/model/api_key),Fernet 加密落 accounts.db
  - 主密钥:LLM_KEY_MASTER_SECRET env;未设则用 data/.llm_key_secret(首次自动生成,已被 data/ gitignore)
  - get_llm_client(user_id) 按 user_id 解析;无 key → 严格阻断(不 fallback 到 owner)

依赖 cryptography(已作为传递依赖存在,这里显式使用 Fernet)。
"""
from __future__ import annotations

import base64
import hashlib
import os
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Optional, Tuple

from cryptography.fernet import Fernet, InvalidToken

from paths import ACCOUNTS_DB, DATA_DIR

_fernet: Optional[Fernet] = None
_fernet_lock = threading.Lock()
PROVIDER_DEFAULT_MODELS = {
    "openai": "gpt-4o-mini", "deepseek": "deepseek-chat", "zhipu": "glm-4-flash",
    "ali": "qwen-plus", "minimax": "MiniMax-M3", "baidu": "ernie-4.0-8k",
}


def _derive_key(secret: str) -> bytes:
    """从主密钥字符串派生 32 字节 Fernet key"""
    return base64.urlsafe_b64encode(hashlib.sha256(secret.encode("utf-8")).digest())


def _key_file() -> Path:
    return Path(DATA_DIR) / ".llm_key_secret"


def _load_master_key() -> bytes:
    """主密钥来源:env 优先,否则 data/.llm_key_secret(首次生成并持久化)"""
    secret = os.environ.get("LLM_KEY_MASTER_SECRET", "").strip()
    if secret:
        return _derive_key(secret)
    kf = _key_file()
    if kf.exists():
        key = kf.read_text(encoding="utf-8").strip()
        if key:
            return key.encode("utf-8")
    key = Fernet.generate_key()
    kf.parent.mkdir(parents=True, exist_ok=True)
    kf.write_text(key.decode("utf-8"), encoding="utf-8")
    return key


def _get_fernet() -> Fernet:
    global _fernet
    if _fernet is None:
        with _fernet_lock:
            if _fernet is None:
                _fernet = Fernet(_load_master_key())
    return _fernet


def reset_fernet() -> None:
    """重置缓存(测试用)"""
    global _fernet
    with _fernet_lock:
        _fernet = None


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(str(ACCOUNTS_DB))
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA busy_timeout=5000")
    return c


def _init_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS user_llm_keys (
            user_id TEXT PRIMARY KEY,
            api_key_encrypted TEXT NOT NULL,
            provider TEXT NOT NULL,
            model TEXT,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute("""
        CREATE TABLE IF NOT EXISTS user_llm_profiles (
            user_id TEXT NOT NULL,
            provider TEXT NOT NULL,
            api_key_encrypted TEXT NOT NULL,
            model TEXT,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (user_id, provider)
        )
    """)
    conn.execute("""
        INSERT OR IGNORE INTO user_llm_profiles
            (user_id, provider, api_key_encrypted, model, updated_at)
        SELECT user_id, provider, api_key_encrypted, model, updated_at FROM user_llm_keys
    """)
    conn.commit()


def save_key(user_id: str, api_key: str, provider: str, model: Optional[str] = None) -> None:
    """加密保存某用户的 LLM key(UPSERT)"""
    enc = _get_fernet().encrypt(api_key.encode("utf-8")).decode("utf-8")
    conn = _conn()
    try:
        _init_table(conn)
        conn.execute(
            "INSERT OR REPLACE INTO user_llm_keys "
            "(user_id, api_key_encrypted, provider, model, updated_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (user_id, enc, provider, model, datetime.now().isoformat()),
        )
        conn.execute(
            "INSERT OR REPLACE INTO user_llm_profiles "
            "(user_id, provider, api_key_encrypted, model, updated_at) VALUES (?, ?, ?, ?, ?)",
            (user_id, provider, enc, model, datetime.now().isoformat()),
        )
        conn.commit()
    finally:
        conn.close()


def save_provider_key(user_id: str, api_key: str, provider: str, model: Optional[str] = None) -> None:
    """Save an owned provider credential without changing the active chat model."""
    enc = _get_fernet().encrypt(api_key.encode("utf-8")).decode("utf-8")
    conn = _conn()
    try:
        _init_table(conn)
        conn.execute(
            "INSERT OR REPLACE INTO user_llm_profiles "
            "(user_id, provider, api_key_encrypted, model, updated_at) VALUES (?, ?, ?, ?, ?)",
            (user_id, provider, enc, model, datetime.now().isoformat()),
        )
        conn.commit()
    finally:
        conn.close()


def get_key(user_id: str) -> Optional[Tuple[str, str, Optional[str]]]:
    """返回 (api_key, provider, model) 或 None(未配置/解密失败)"""
    if not user_id:
        return None
    conn = _conn()
    try:
        _init_table(conn)
        row = conn.execute(
            "SELECT api_key_encrypted, provider, model FROM user_llm_keys WHERE user_id = ?",
            (user_id,),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    try:
        api_key = _get_fernet().decrypt(row[0].encode("utf-8")).decode("utf-8")
    except (InvalidToken, Exception):
        return None
    return api_key, row[1], row[2]


def get_provider_key(user_id: str, provider: str) -> Optional[str]:
    """Read an owned saved credential without switching the active chat model."""
    if not user_id:
        return None
    conn = _conn()
    try:
        _init_table(conn)
        row = conn.execute('SELECT api_key_encrypted FROM user_llm_profiles WHERE user_id=? AND provider=?',
                           (user_id, provider)).fetchone()
        if row is None:
            row = conn.execute('SELECT api_key_encrypted FROM user_llm_keys WHERE user_id=? AND provider=?',
                               (user_id, provider)).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    try:
        return _get_fernet().decrypt(row[0].encode('utf-8')).decode('utf-8')
    except Exception:
        return None


def has_key(user_id: str) -> bool:
    return get_key(user_id) is not None


def delete_key(user_id: str) -> None:
    conn = _conn()
    try:
        _init_table(conn)
        conn.execute("DELETE FROM user_llm_keys WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM user_llm_profiles WHERE user_id = ?", (user_id,))
        conn.commit()
    finally:
        conn.close()


def get_model_settings(user_id: str) -> dict:
    """Public metadata only: neither plaintext nor encrypted credentials leave this API."""
    conn = _conn()
    try:
        _init_table(conn)
        active = conn.execute(
            "SELECT provider, model FROM user_llm_keys WHERE user_id = ?", (user_id,)
        ).fetchone()
        profiles = conn.execute(
            "SELECT provider, model FROM user_llm_profiles WHERE user_id = ? ORDER BY provider",
            (user_id,),
        ).fetchall()
        return {
            "has_key": bool(active),
            "provider": active[0] if active else None,
            "model": (active[1] or PROVIDER_DEFAULT_MODELS.get(active[0])) if active else None,
            "profiles": [{"provider": p, "model": m or PROVIDER_DEFAULT_MODELS.get(p), "has_key": True} for p, m in profiles],
            "defaults": PROVIDER_DEFAULT_MODELS,
        }
    finally:
        conn.close()


def switch_model(user_id: str, provider: str, model: Optional[str] = None) -> None:
    """Activate a saved provider credential without asking for its key again."""
    conn = _conn()
    try:
        _init_table(conn)
        row = conn.execute(
            "SELECT api_key_encrypted, model FROM user_llm_profiles WHERE user_id=? AND provider=?",
            (user_id, provider),
        ).fetchone()
        if row is None:
            raise ValueError("请先为该提供商保存 API Key")
        selected_model = model if model is not None else row[1]
        now = datetime.now().isoformat()
        with conn:
            conn.execute(
                "UPDATE user_llm_profiles SET model=?, updated_at=? WHERE user_id=? AND provider=?",
                (selected_model, now, user_id, provider),
            )
            conn.execute(
                "INSERT OR REPLACE INTO user_llm_keys "
                "(user_id, api_key_encrypted, provider, model, updated_at) VALUES (?,?,?,?,?)",
                (user_id, row[0], provider, selected_model, now),
            )
    finally:
        conn.close()


__all__ = ["save_key", "save_provider_key", "get_key", "get_provider_key", "has_key", "delete_key", "reset_fernet",
           "get_model_settings", "switch_model"]
