"""Per-user saved utility-weight preferences (explicit, owner-scoped, normalised).

Stores the 4-D weight vector a user chose with the in-chat preference mixer.
Energy axes: cost / carbon / comfort / effort. Travel axes: cost / carbon / time / comfort.
Only the authenticated owner can read or write their own rows.
"""
from __future__ import annotations

import math
import sqlite3
import threading
import time
from pathlib import Path
from typing import Dict, Mapping, Optional

DOMAIN_AXES = {
    "energy": ("cost", "carbon", "comfort", "effort"),
    "travel": ("cost", "carbon", "time", "comfort"),
}
_MIN_WEIGHT = 0.0
_lock = threading.Lock()


class PreferenceConflict(Exception):
    pass


class UtilityPrefError(ValueError):
    pass


def normalize(domain: str, raw: Mapping[str, object]) -> Dict[str, float]:
    axes = DOMAIN_AXES.get(domain)
    if axes is None:
        raise UtilityPrefError("unknown_domain")
    if not isinstance(raw, Mapping):
        raise UtilityPrefError("weights_must_be_object")
    cleaned: Dict[str, float] = {}
    for axis in axes:
        value = raw.get(axis, 0.0)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise UtilityPrefError("invalid_weight")
        cleaned[axis] = max(_MIN_WEIGHT, float(value))
    total = sum(cleaned.values())
    if total <= 0:
        raise UtilityPrefError("weights_sum_zero")
    out = {axis: round(cleaned[axis] / total, 4) for axis in axes}
    drift = round(1.0 - sum(out.values()), 4)
    if drift:
        top = max(axes, key=lambda a: out[a])
        out[top] = round(out[top] + drift, 4)
    return out


class UtilityPrefStore:
    def __init__(self, path: Optional[Path] = None) -> None:
        if path is None:
            from paths import DATA_DIR
            path = Path(DATA_DIR) / "utility_prefs.db"
        self.path = Path(path)

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=5)
        conn.execute(
            "CREATE TABLE IF NOT EXISTS utility_prefs ("
            "user_id TEXT NOT NULL, domain TEXT NOT NULL, weights TEXT NOT NULL, "
            "updated_at REAL NOT NULL, PRIMARY KEY(user_id, domain))"
        )
        return conn

    def get(self, user_id: str, domain: str, *, provenance=None) -> Optional[Dict[str, float]]:
        import json
        if domain not in DOMAIN_AXES or not user_id or not self.path.exists():
            return None
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT weights, updated_at FROM utility_prefs WHERE user_id=? AND domain=?",
                (str(user_id), domain),
            ).fetchone()
        finally:
            conn.close()
        if not row:
            return None
        if (provenance and provenance.get("source") == "chat_explicit"
                and provenance.get("attribution") == "explicit_preference"):
            from datetime import datetime
            try:
                stamp = provenance["created_at"]
                when = datetime.fromisoformat(stamp)
                # Legacy events had synthetic noon UTC. On that day trust the precise slider save.
                newer = (when.date() > datetime.fromtimestamp(row[1]).date()
                         if stamp.endswith("T12:00:00+00:00") else when.timestamp() > row[1])
                if newer:
                    return None
            except (KeyError, ValueError, TypeError, OverflowError, OSError):
                pass
        try:
            return normalize(domain, json.loads(row[0]))
        except (ValueError, TypeError):
            return None

    def snapshot(self, user_id, domain):
        import json
        if not user_id or domain not in DOMAIN_AXES or not self.path.exists():
            return None, None
        conn = self._connect()
        try:
            row = conn.execute("SELECT weights,updated_at FROM utility_prefs WHERE user_id=? AND domain=?",
                               (str(user_id), domain)).fetchone()
            return (normalize(domain, json.loads(row[0])), row[1]) if row else (None, None)
        finally:
            conn.close()

    def set(self, user_id: str, domain: str, weights: Mapping[str, object]) -> Dict[str, float]:
        return self.commit(user_id, domain, weights)[0]

    def commit(self, user_id, domain, weights, expected=...):
        import json
        if not user_id:
            raise UtilityPrefError("owner_required")
        clean = normalize(domain, weights)
        with _lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute("SELECT updated_at FROM utility_prefs WHERE user_id=? AND domain=?",
                                   (str(user_id), domain)).fetchone()
                previous = row[0] if row else None
                if expected is not ... and expected != previous:
                    raise PreferenceConflict()
                revision = max(time.time(), (previous or 0) + .000001)
                conn.execute(
                    "INSERT INTO utility_prefs(user_id, domain, weights, updated_at) VALUES(?,?,?,?) "
                    "ON CONFLICT(user_id, domain) DO UPDATE SET weights=excluded.weights, updated_at=excluded.updated_at",
                    (str(user_id), domain, json.dumps(clean, sort_keys=True), revision),
                )
                conn.commit()
            finally:
                conn.close()
        return clean, revision

    def delete(self, user_id: str, domain: str) -> None:
        if domain not in DOMAIN_AXES or not user_id or not self.path.exists():
            return
        conn = self._connect()
        try:
            conn.execute("DELETE FROM utility_prefs WHERE user_id=? AND domain=?", (str(user_id), domain))
            conn.commit()
        finally:
            conn.close()


def load_saved_weights(user_id: str, domain: str, *, provenance=None) -> Optional[Dict[str, float]]:
    """Never raises; used by planners as a soft default."""
    try:
        return UtilityPrefStore().get(str(user_id or ""), domain, provenance=provenance)
    except Exception:
        return None


__all__ = ["UtilityPrefStore", "UtilityPrefError", "DOMAIN_AXES", "normalize", "load_saved_weights"]
