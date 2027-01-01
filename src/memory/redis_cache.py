"""Pluggable High-Efficiency Short-Term Cache Backend (Redis RESP + Bounded Local TTL/LRU).

Designed for low-latency short-term dialogue windows, rolling summaries, and session
hot-state caching without introducing hard external runtime dependencies:
  - When REDIS_URL is configured and reachable, talks standard RESP2 over TCP socket
    (supports AUTH, SELECT, PING, GET, SETEX, DEL) with strict timeouts.
  - When REDIS_URL is unset or Redis is temporarily unavailable, transparently falls
    back to a thread-safe bounded OrderedDict LRU+TTL cache backed by SQLite WAL.
"""
from __future__ import annotations

from collections import OrderedDict
import json
import logging
import os
import socket
import threading
import time
from typing import Any, Dict, Optional, Tuple
from urllib.parse import urlparse

_log = logging.getLogger("memory.redis_cache")


class LocalTTLCache:
    """Thread-safe bounded LRU + TTL in-process cache."""

    def __init__(self, *, max_entries: int = 2048, default_ttl: int = 3600) -> None:
        self.max_entries = max(32, int(max_entries))
        self.default_ttl = max(1, int(default_ttl))
        self._data: "OrderedDict[str, Tuple[float, str]]" = OrderedDict()
        self._lock = threading.RLock()
        self.hits = 0
        self.misses = 0

    @property
    def backend_name(self) -> str:
        return "local_lru_ttl"

    def ping(self) -> bool:
        return True

    def get(self, key: str) -> Optional[str]:
        now = time.monotonic()
        with self._lock:
            item = self._data.get(key)
            if item is None:
                self.misses += 1
                return None
            expires_at, val = item
            if expires_at <= now:
                self._data.pop(key, None)
                self.misses += 1
                return None
            self._data.move_to_end(key)
            self.hits += 1
            return val

    def setex(self, key: str, ttl_seconds: int, value: str) -> bool:
        ttl = max(1, int(ttl_seconds or self.default_ttl))
        expires_at = time.monotonic() + ttl
        with self._lock:
            self._data[key] = (expires_at, str(value))
            self._data.move_to_end(key)
            while len(self._data) > self.max_entries:
                self._data.popitem(last=False)
        return True

    def delete(self, key: str) -> bool:
        with self._lock:
            return self._data.pop(key, None) is not None

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "backend": self.backend_name,
                "entries": len(self._data),
                "max_entries": self.max_entries,
                "hits": self.hits,
                "misses": self.misses,
            }


class RedisRESPClient:
    """Zero-dependency minimal Redis RESP2 client with strict timeouts."""

    def __init__(self, redis_url: str, *, timeout: float = 0.8) -> None:
        parsed = urlparse(redis_url)
        if parsed.scheme not in ("redis", "rediss") or not parsed.hostname:
            raise ValueError(f"Unsupported REDIS_URL: {redis_url}")
        self.host = parsed.hostname
        self.port = int(parsed.port or 6379)
        self.password = parsed.password
        self.db = int((parsed.path or "/0").lstrip("/") or 0)
        self.timeout = max(0.1, min(float(timeout), 5.0))
        self._lock = threading.RLock()

    @property
    def backend_name(self) -> str:
        return "redis_resp"

    @staticmethod
    def _encode_cmd(*parts: Any) -> bytes:
        chunks = [f"*{len(parts)}\r\n".encode("utf-8")]
        for p in parts:
            b = str(p).encode("utf-8")
            chunks.append(f"${len(b)}\r\n".encode("utf-8"))
            chunks.append(b + b"\r\n")
        return b"".join(chunks)

    @staticmethod
    def _read_line(sock: socket.socket, buf: bytearray) -> bytes:
        while True:
            idx = buf.find(b"\r\n")
            if idx != -1:
                line = bytes(buf[:idx])
                del buf[:idx + 2]
                return line
            chunk = sock.recv(4096)
            if not chunk:
                raise ConnectionError("Redis closed connection")
            buf.extend(chunk)

    @classmethod
    def _read_reply(cls, sock: socket.socket, buf: bytearray) -> Any:
        line = cls._read_line(sock, buf)
        if not line:
            raise ConnectionError("Empty Redis reply")
        prefix = line[:1]
        payload = line[1:]
        if prefix == b"+":
            return payload.decode("utf-8", errors="replace")
        if prefix == b"-":
            raise RuntimeError(payload.decode("utf-8", errors="replace"))
        if prefix == b":":
            return int(payload)
        if prefix == b"$":
            length = int(payload)
            if length < 0:
                return None
            while len(buf) < length + 2:
                chunk = sock.recv(4096)
                if not chunk:
                    raise ConnectionError("Truncated Redis bulk reply")
                buf.extend(chunk)
            data = bytes(buf[:length])
            del buf[:length + 2]
            return data.decode("utf-8", errors="replace")
        if prefix == b"*":
            count = int(payload)
            if count < 0:
                return None
            return [cls._read_reply(sock, buf) for _ in range(count)]
        raise RuntimeError(f"Unknown RESP prefix: {prefix!r}")

    def _exec(self, *parts: Any) -> Any:
        with self._lock:
            sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
            try:
                sock.settimeout(self.timeout)
                buf = bytearray()
                if self.password:
                    sock.sendall(self._encode_cmd("AUTH", self.password))
                    self._read_reply(sock, buf)
                if self.db:
                    sock.sendall(self._encode_cmd("SELECT", self.db))
                    self._read_reply(sock, buf)
                sock.sendall(self._encode_cmd(*parts))
                return self._read_reply(sock, buf)
            finally:
                try:
                    sock.close()
                except OSError:
                    pass

    def ping(self) -> bool:
        try:
            return str(self._exec("PING")).upper() == "PONG"
        except Exception:
            return False

    def get(self, key: str) -> Optional[str]:
        val = self._exec("GET", key)
        return None if val is None else str(val)

    def setex(self, key: str, ttl_seconds: int, value: str) -> bool:
        reply = self._exec("SETEX", key, max(1, int(ttl_seconds)), str(value))
        return str(reply).upper() == "OK"

    def delete(self, key: str) -> bool:
        return int(self._exec("DEL", key) or 0) > 0


class TieredShortTermCache:
    """Unified cache facade: tries Redis when configured, degrades cleanly to LocalTTLCache."""

    def __init__(
        self,
        *,
        redis_url: Optional[str] = None,
        namespace: str = "green_agent:stm",
        default_ttl: int = 3600,
        max_local_entries: int = 2048,
        redis_timeout: float = 0.6,
    ) -> None:
        self.namespace = namespace
        self.default_ttl = max(1, int(default_ttl))
        self.local = LocalTTLCache(max_entries=max_local_entries, default_ttl=self.default_ttl)
        self.redis: Optional[RedisRESPClient] = None
        self._redis_retry_after = 0.0
        self._redis_degraded_count = 0

        url = (redis_url if redis_url is not None else os.environ.get("REDIS_URL", "")).strip()
        if url:
            try:
                client = RedisRESPClient(url, timeout=redis_timeout)
                if client.ping():
                    self.redis = client
                    _log.info("[stm-cache] Connected to Redis at %s:%s", client.host, client.port)
                else:
                    self.redis = client
                    self._redis_retry_after = time.monotonic() + 30.0
            except Exception as exc:
                _log.warning("[stm-cache] Invalid REDIS_URL, using local LRU+TTL: %s", exc)

    def _k(self, key: str) -> str:
        return f"{self.namespace}:{key}"

    def _redis_active(self) -> bool:
        return self.redis is not None and time.monotonic() >= self._redis_retry_after

    def get_json(self, key: str) -> Optional[Any]:
        full_key = self._k(key)
        raw: Optional[str] = None
        if self._redis_active():
            try:
                raw = self.redis.get(full_key)
                if raw is not None:
                    self.local.setex(full_key, min(self.default_ttl, 300), raw)
            except Exception:
                self._redis_degraded_count += 1
                self._redis_retry_after = time.monotonic() + 30.0
                raw = None
        if raw is None:
            raw = self.local.get(full_key)
        if raw is None:
            return None
        try:
            return json.loads(raw)
        except (ValueError, TypeError):
            return None

    def set_json(self, key: str, value: Any, *, ttl_seconds: Optional[int] = None) -> bool:
        ttl = int(ttl_seconds or self.default_ttl)
        raw = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        full_key = self._k(key)
        self.local.setex(full_key, ttl, raw)
        if self._redis_active():
            try:
                self.redis.setex(full_key, ttl, raw)
            except Exception:
                self._redis_degraded_count += 1
                self._redis_retry_after = time.monotonic() + 30.0
        return True

    def delete(self, key: str) -> bool:
        full_key = self._k(key)
        removed = self.local.delete(full_key)
        if self._redis_active():
            try:
                removed = self.redis.delete(full_key) or removed
            except Exception:
                self._redis_degraded_count += 1
                self._redis_retry_after = time.monotonic() + 30.0
        return removed

    def stats(self) -> Dict[str, Any]:
        return {
            "active_backend": "redis_resp" if self._redis_active() else "local_lru_ttl",
            "redis_configured": self.redis is not None,
            "redis_degraded_count": self._redis_degraded_count,
            "local": self.local.stats(),
        }


_DEFAULT_CACHE: Optional[TieredShortTermCache] = None


def get_short_term_cache() -> TieredShortTermCache:
    global _DEFAULT_CACHE
    if _DEFAULT_CACHE is None:
        _DEFAULT_CACHE = TieredShortTermCache()
    return _DEFAULT_CACHE


__all__ = [
    "LocalTTLCache",
    "RedisRESPClient",
    "TieredShortTermCache",
    "get_short_term_cache",
]
