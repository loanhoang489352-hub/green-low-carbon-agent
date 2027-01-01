"""
短期记忆模块(P5-G: SQLite 持久化)
管理会话级别的短期记忆和对话历史

特性:
- 进程重启后会话不丢(SQLite 持久化)
- 内存缓存 + 写穿,热路径仍是 O(1) dict 读
- 公共 API 与重构前完全兼容(测试 / scheduler 都不需改)
"""

from __future__ import annotations

import json
import hashlib
import re
import sqlite3
import threading
from copy import deepcopy
from contextlib import closing
from pathlib import Path
from typing import List, Dict, Any, Optional
from datetime import datetime, timedelta


# P5-F: 模块级 logger
try:
    from observability import get_logger

    _logger = get_logger("memory.short_term")
except Exception:
    import logging

    _logger = logging.getLogger("memory.short_term")


class ShortTermMemory:
    """
    短期记忆管理器(持久化版本)

    P5-G 之前:全内存 defaultdict,进程重启 = 数据丢失
    P5-G 之后:SQLite 持久化 + 内存缓存,公共 API 不变
    """

    # 配置
    MAX_CONVERSATION_LENGTH = 50  # 热缓存容量；完整归档不按消息条数截断
    MAX_ARCHIVE_BYTES = 16 * 1024 * 1024  # 与现有只读历史展示容量一致
    # 对话消息历史 = 管理后台「查看用户会话」读取的**持久化归档**,不是热缓存。
    # 之前用 7 天 TTL,每 6 小时被 scheduler 清一遍,导致 /admin 只能看到最近 7 天、
    # 且早于 7 天的会话被静默删除(而 dialogue_state 无 TTL 会残留,数量对不上)。
    # 原文归档与热窗口独立，继续沿用现有180天保留/显式删除策略。
    CONVERSATION_TTL_DAYS = 180  # 对话归档保留天数(工作记忆的热缓存另有 WORKING_MEMORY_SIZE 截断)
    WORKING_MEMORY_SIZE = 5  # 工作记忆大小(最近 N 轮)

    def __init__(self, db_path: Optional[str] = None):
        # 决定 DB 路径(可选注入用于测试)
        if db_path is None:
            from paths import SHORT_TERM_DB

            db_path = str(SHORT_TERM_DB)
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        # P6.E.2: 连接池接入 — 同线程 60s 内复用连接
        self._pool_get_conn = None  # lazy init
        self._release = lambda c: None  # 池化连接由 db.connection 管 TTL

        # 内存缓存(加速热路径读;scheduler/cascaded_recall 等读频繁)
        # 注意:内部用 _cache,公共方法仍以 self.conversations 形式暴露(向后兼容)
        # 但为了一致性,公共 API 也读 _cache
        self._cache: Dict[str, List[Dict]] = {}
        self.metadata: Dict[str, Dict] = {}  # 公共属性,scheduler 读
        self.working_memory: Dict[str, List[Dict]] = {}
        self._write_lock = threading.RLock()

        self._init_db()
        self._load_from_db()

    def _get_conn(self):
        """P6.E.2: 连接池获取(同线程 60s 内复用)"""
        from db.connection import get_connection

        return get_connection(str(self.db_path))
        _logger.info("[STM] 持久化初始化完成,db=%s,加载 %d 个会话", self.db_path, len(self._cache))

    # ============================================================
    # SQLite 持久化层
    # ============================================================

    def _init_db(self) -> None:
        """初始化 DB 表(WAL 模式 + busy_timeout)"""
        conn = self._get_conn()
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS conversations (
                conversation_id TEXT PRIMARY KEY,
                payload TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS conversation_meta (
                conversation_id TEXT PRIMARY KEY,
                user_id TEXT,
                message_count INTEGER DEFAULT 0,
                last_activity TEXT,
                created_at TEXT
            );
            CREATE TABLE IF NOT EXISTS agent_command_outbox (
                event_id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                command_id TEXT NOT NULL,
                claim_token TEXT NOT NULL,
                request_hash TEXT NOT NULL,
                owner_epoch TEXT NOT NULL,
                run_id TEXT NOT NULL,
                conversation_id TEXT NOT NULL,
                result_hash TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','delivered','blocked')),
                blocked_code TEXT,
                created_at TEXT NOT NULL,
                delivered_at TEXT,
                UNIQUE(user_id, command_id)
            );
            CREATE INDEX IF NOT EXISTS idx_agent_command_outbox_pending
                ON agent_command_outbox(user_id, status, created_at, event_id);
        """)
        conn.commit()
        self._release(conn)

    def _load_from_db(self) -> None:
        """从 DB 加载到内存缓存(只在 __init__ 调一次)"""
        try:
            conn = self._get_conn()
            conn.row_factory = sqlite3.Row
            for row in conn.execute("SELECT conversation_id, payload FROM conversations"):
                try:
                    self._cache[row["conversation_id"]] = self._decode_archive(row["payload"])[-self.MAX_CONVERSATION_LENGTH:]
                except (ValueError, TypeError, RecursionError):
                    continue
            for row in conn.execute(
                "SELECT conversation_id, user_id, message_count, last_activity, created_at "
                "FROM conversation_meta"
            ):
                self.metadata[row["conversation_id"]] = {
                    "user_id": row["user_id"],
                    "message_count": row["message_count"] or 0,
                    "last_activity": row["last_activity"],
                    "created_at": row["created_at"],
                }
            self._release(conn)
        except Exception as e:
            _logger.warning("[STM] 从 DB 加载失败,当作空 STM 处理: %s", e)

    def _persist_messages(self, cid: str) -> None:
        """Compatibility refresh; a hot cache must never replace the archive."""
        self._persist_both(cid, metadata=self.metadata.get(cid))

    def _persist_meta(self, cid: str) -> None:
        """Bind/refresh metadata without replacing durable messages."""
        self._persist_both(cid, metadata=self.metadata.get(cid))

    def _decode_archive(self, payload):
        if not isinstance(payload, str) or len(payload.encode('utf-8')) > self.MAX_ARCHIVE_BYTES:
            raise ValueError('invalid archive size')
        value = json.loads(payload)
        if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
            raise ValueError('invalid archive structure')
        return value

    def _persist_both(self, cid: str, *, messages=None, metadata=None) -> bool:
        """Append to the current durable archive, then refresh the bounded cache.

        The database write lock, not an instance's potentially stale cache, owns
        the append and the ownership/count checks. ``messages=None`` is metadata
        only; supplied messages are new additions, never a replacement window.
        """
        outbox_events = []
        for item in messages or []:
            item_metadata = item.get('metadata') or {}
            if not isinstance(item_metadata, dict):
                return False
            event = item_metadata.pop('command_outbox', None)
            if event is None:
                continue
            required = {'schema_version', 'event_id', 'user_id', 'command_id', 'claim_token',
                        'request_hash', 'owner_epoch', 'run_id', 'conversation_id', 'result_hash'}
            if not isinstance(event, dict) or set(event) != required or type(event.get('schema_version')) is not int or event['schema_version'] != 1:
                return False
            if item.get('role') != 'assistant' or any(not isinstance(event.get(key), str) or not event[key] for key in required - {'schema_version'}):
                return False
            for key in ('event_id', 'request_hash', 'result_hash'):
                if re.fullmatch(r'[a-f0-9]{64}', event[key]) is None:
                    return False
            if event['conversation_id'] != cid or (metadata or {}).get('user_id') not in (None, '', event['user_id']):
                return False
            identity = {key: event[key] for key in sorted(required - {'schema_version', 'event_id'})}
            expected_id = hashlib.sha256(json.dumps(identity, ensure_ascii=False, sort_keys=True,
                                                   separators=(',', ':'), allow_nan=False).encode('utf-8')).hexdigest()
            marker = item_metadata.get('command_marker')
            artifact = item_metadata.get('command_result')
            expected_marker = {key: event[key] for key in ('command_id', 'claim_token', 'run_id')}
            if (expected_id != event['event_id'] or marker != expected_marker
                    or not isinstance(artifact, dict) or artifact.get('schema_version') != 1
                    or artifact.get('command_id') != event['command_id']
                    or artifact.get('claim_token') != event['claim_token']
                    or artifact.get('run_id') != event['run_id']
                    or artifact.get('payload_sha256') != event['result_hash']
                    or not isinstance(artifact.get('payload'), dict)
                    or artifact['payload'].get('conversation_id') != cid
                    or artifact['payload'].get('message') != item.get('content')):
                return False
            outbox_events.append(tuple(event[key] for key in (
                'event_id', 'user_id', 'command_id', 'claim_token', 'request_hash',
                'owner_epoch', 'run_id', 'conversation_id', 'result_hash')))
        conn = None
        try:
            conn = self._get_conn()
            with conn:
                conn.execute('BEGIN IMMEDIATE')
                row = conn.execute('SELECT payload FROM conversations WHERE conversation_id=?', (cid,)).fetchone()
                old = self._decode_archive(row[0]) if row is not None else []
                saved = conn.execute('SELECT user_id,message_count,last_activity,created_at '
                                     'FROM conversation_meta WHERE conversation_id=?', (cid,)).fetchone()
                incoming = metadata or {}
                md = (dict(zip(('user_id', 'message_count', 'last_activity', 'created_at'), saved))
                      if saved is not None else {})
                owner = incoming.get('user_id')
                if md.get('user_id') not in (None, '', owner) and owner not in (None, ''):
                    raise ValueError('conversation ownership conflict')
                md['user_id'] = md.get('user_id') or owner
                count = md.get('message_count') or 0
                if type(count) is not int or count < 0:
                    raise ValueError('invalid archive count')
                additions = messages or []
                archive = [*old, *additions]
                payload = json.dumps(archive, ensure_ascii=False, allow_nan=False)
                if len(payload.encode('utf-8')) > self.MAX_ARCHIVE_BYTES:
                    raise ValueError('archive capacity exceeded')
                hot = deepcopy(archive[-self.MAX_CONVERSATION_LENGTH:])
                working = hot[-self.WORKING_MEMORY_SIZE * 2:]
                now = datetime.now().isoformat()
                md['message_count'] = max(count, len(old)) + len(additions)
                md['created_at'] = md.get('created_at') or now
                md['last_activity'] = now if additions else md.get('last_activity') or now
                conn.execute(
                    "INSERT OR REPLACE INTO conversations (conversation_id, payload, updated_at) VALUES (?, ?, ?)",
                    (cid, payload, now),
                )
                conn.execute(
                    "INSERT OR REPLACE INTO conversation_meta "
                    "(conversation_id, user_id, message_count, last_activity, created_at) VALUES (?, ?, ?, ?, ?)",
                    (cid, md.get("user_id"), md.get("message_count", 0), md.get("last_activity"), md.get("created_at")),
                )
                for event in outbox_events:
                    existing = conn.execute(
                        'SELECT event_id,user_id,command_id,claim_token,request_hash,owner_epoch,run_id,conversation_id,result_hash '
                        'FROM agent_command_outbox WHERE event_id=?', (event[0],)).fetchone()
                    if existing is not None:
                        if tuple(existing) != event:
                            raise ValueError('command outbox identity conflict')
                        continue
                    conn.execute(
                        'INSERT INTO agent_command_outbox(event_id,user_id,command_id,claim_token,request_hash,owner_epoch,run_id,conversation_id,result_hash,created_at) '
                        'VALUES(?,?,?,?,?,?,?,?,?,?)',
                        (*event, now))
            self._cache[cid] = hot
            self.metadata[cid] = md
            self.working_memory[cid] = working
            return True
        except Exception as e:
            _logger.warning("[STM] 会话事务提交失败: %s", type(e).__name__)
            return False
        finally:
            if conn is not None:
                self._release(conn)

    def _delete_from_db(self, cid: str) -> bool:
        conn = None
        try:
            conn = self._get_conn()
            with conn:
                conn.execute('BEGIN IMMEDIATE')
                conn.execute("UPDATE agent_command_outbox SET status='blocked',blocked_code='ARCHIVE_DELETED' WHERE conversation_id=? AND status='pending'",
                             (cid,))
                conn.execute("DELETE FROM agent_command_outbox WHERE conversation_id=? AND status='delivered'",
                             (cid,))
                conn.execute("DELETE FROM conversations WHERE conversation_id = ?", (cid,))
                conn.execute("DELETE FROM conversation_meta WHERE conversation_id = ?", (cid,))
            return True
        except Exception as e:
            _logger.warning("[STM] 删 DB 失败 cid=%s: %s", cid, e)
            return False
        finally:
            if conn is not None:
                self._release(conn)

    # ============================================================
    # 公共 API(签名与 P5-G 之前完全一致)
    # ============================================================

    def add_message(
        self,
        conversation_id: str,
        role: str,
        content: str,
        metadata: Optional[Dict] = None,
    ) -> bool:
        """添加一条消息；失败返回False，未提交内容不进入已保存缓存。"""
        return self.add_messages(conversation_id, [{"role": role, "content": content, "metadata": metadata or {}}])

    def add_messages(self, conversation_id: str, messages: List[Dict], user_id: str = None) -> bool:
        """Atomically append a turn and its metadata; never report partial success."""
        if not messages:
            return True
        with self._write_lock:
            old_meta = self.metadata.get(conversation_id)
            md = deepcopy(old_meta or {})
            if user_id is not None:
                if md.get("user_id") not in (None, "", user_id):
                    return False
                md["user_id"] = user_id
            now = datetime.now().isoformat()
            md.setdefault("created_at", now)
            md.setdefault("user_id", None)
            md["message_count"] = md.get("message_count", 0) + len(messages)
            md["last_activity"] = now
            try:
                if not isinstance(messages, list) or any(
                    not isinstance(item, dict) or not isinstance(item.get('role'), str)
                    or not isinstance(item.get('content'), str) for item in messages
                ):
                    return False
                additions = [{"role": item["role"], "content": item["content"],
                              "timestamp": item.get("timestamp", now), "metadata": deepcopy(item.get("metadata") or {})}
                             for item in messages]
            except (TypeError, ValueError, RecursionError):
                return False
            return self._persist_both(conversation_id, messages=additions, metadata=md)

    def list_pending_command_outbox(self, user_id, *, limit=4):
        if not isinstance(user_id, str) or not user_id or type(limit) is not int or not 1 <= limit <= 16:
            raise ValueError('invalid outbox query')
        conn = None
        try:
            conn = self._get_conn()
            conn.row_factory = sqlite3.Row
            return [dict(row) for row in conn.execute(
                "SELECT event_id,user_id,command_id,claim_token,request_hash,owner_epoch,run_id,conversation_id,result_hash,status "
                "FROM agent_command_outbox WHERE user_id=? AND status='pending' ORDER BY created_at,event_id LIMIT ?",
                (user_id, limit)).fetchall()]
        except Exception as error:
            _logger.warning('[STM] 命令回执队列读取失败: %s', type(error).__name__)
            raise RuntimeError('Command outbox unavailable') from None
        finally:
            if conn is not None:
                self._release(conn)

    def mark_command_outbox(self, event, *, status, code=None):
        if status not in ('delivered', 'blocked') or not isinstance(event, dict):
            return False
        expected = tuple(event.get(key) for key in (
            'event_id', 'user_id', 'command_id', 'claim_token', 'request_hash',
            'owner_epoch', 'run_id', 'conversation_id', 'result_hash'))
        if any(not isinstance(value, str) or not value for value in expected):
            return False
        conn = None
        try:
            conn = self._get_conn()
            with conn:
                conn.execute('BEGIN IMMEDIATE')
                row = conn.execute(
                    'SELECT event_id,user_id,command_id,claim_token,request_hash,owner_epoch,run_id,conversation_id,result_hash,status '
                    'FROM agent_command_outbox WHERE event_id=? AND user_id=? AND command_id=?',
                    (event['event_id'], event['user_id'], event['command_id'])).fetchone()
                if row is None or tuple(row[:9]) != expected:
                    return False
                if row['status'] == status:
                    return True
                if row['status'] != 'pending':
                    return False
                if status == 'delivered':
                    conn.execute('UPDATE agent_command_outbox SET status=?,delivered_at=CURRENT_TIMESTAMP,blocked_code=NULL WHERE event_id=? AND status=?',
                                 (status, event['event_id'], 'pending'))
                else:
                    if not isinstance(code, str) or not re.fullmatch(r'[A-Z_]{1,40}', code):
                        return False
                    conn.execute('UPDATE agent_command_outbox SET status=?,blocked_code=? WHERE event_id=? AND status=?',
                                 (status, code, event['event_id'], 'pending'))
            return True
        except Exception as error:
            _logger.warning('[STM] 命令回执状态保存失败: %s', type(error).__name__)
            return False
        finally:
            if conn is not None:
                self._release(conn)

    def attach_command_result(self, conversation_id, user_id, value) -> bool:
        """Attach once to an owned archived assistant; never append another turn."""
        conn = None
        with self._write_lock:
            try:
                marker = {key: value[key] for key in ('command_id', 'claim_token', 'run_id')}
                conn = self._get_conn()
                with conn:
                    conn.execute('BEGIN IMMEDIATE')
                    row = conn.execute('SELECT c.payload FROM conversations c JOIN conversation_meta m ON m.conversation_id=c.conversation_id WHERE c.conversation_id=? AND m.user_id=?',
                                       (conversation_id, str(user_id))).fetchone()
                    if row is None:
                        return False
                    messages = self._decode_archive(row[0])
                    matches = [item for item in messages if item.get('role') == 'assistant'
                               and (item.get('metadata') or {}).get('command_marker') == marker]
                    if (len(matches) != 1 or value['payload'].get('conversation_id') != conversation_id
                            or value['payload'].get('message') != matches[0].get('content')):
                        return False
                    previous = matches[0]['metadata'].get('command_result')
                    if previous is not None and previous != value:
                        return False
                    matches[0]['metadata']['command_result'] = deepcopy(value)
                    payload = json.dumps(messages, ensure_ascii=False, allow_nan=False)
                    if len(payload.encode('utf-8')) > self.MAX_ARCHIVE_BYTES:
                        return False
                    conn.execute('UPDATE conversations SET payload=? WHERE conversation_id=?',
                                 (payload, conversation_id))
                self._cache[conversation_id] = messages[-self.MAX_CONVERSATION_LENGTH:]
                self._update_working_memory(conversation_id)
                return True
            except Exception as error:
                _logger.warning('[STM] 命令产物保存失败: %s', type(error).__name__)
                return False
            finally:
                if conn is not None:
                    self._release(conn)

    def read_command_result(self, conversation_id, user_id, marker):
        """Read a committed owned artifact through the bounded read-only archive."""
        try:
            messages = self.get_archived_history(conversation_id, user_id=str(user_id))
            matches = []
            for item in messages:
                if item.get('role') != 'assistant' or item.get('metadata') is None:
                    continue
                metadata = item['metadata']
                if not isinstance(metadata, dict):
                    raise ValueError('invalid command metadata')
                if metadata.get('command_marker') == marker:
                    matches.append(item)
            if len(matches) != 1:
                return None
            artifact = matches[0]['metadata'].get('command_result')
            return deepcopy(artifact) if isinstance(artifact, dict) else None
        except Exception as error:
            _logger.warning('[STM] 命令产物读取失败: %s', type(error).__name__)
            return None

    def _update_working_memory(self, conversation_id: str) -> None:
        """更新工作记忆(派生自 _cache)"""
        messages = self._cache.get(conversation_id, [])
        # 保留最近的消息
        self.working_memory[conversation_id] = messages[-self.WORKING_MEMORY_SIZE * 2 :]

    def get_conversation_history(
        self,
        conversation_id: str,
        limit: Optional[int] = None,
    ) -> List[Dict]:
        """获取对话历史"""
        messages = list(self._cache.get(conversation_id, []))

        if limit:
            return messages[-limit:]

        return messages

    def get_working_memory(self, conversation_id: str) -> List[Dict]:
        """获取工作记忆(最近几轮对话的上下文)"""
        return self.working_memory.get(conversation_id, [])

    def get_archived_history(self, conversation_id: str, *, user_id: str,
                             offset: int = 0, limit: Optional[int] = None) -> List[Dict]:
        """Read owned durable messages without writer/cache initialization or refresh.

        Unknown and foreign conversations share a fixed failure. Archive failures
        are explicit; silently falling back to a hot window would hide data loss.
        """
        if not isinstance(user_id, str) or not user_id:
            raise ValueError('A conversation owner is required')
        if (type(offset) is not int or offset < 0
                or limit is not None and (type(limit) is not int or limit < 0)):
            raise ValueError('Invalid history pagination')
        if not self.db_path.is_file():
            raise LookupError('Conversation history unavailable')
        try:
            with closing(sqlite3.connect(self.db_path.resolve().as_uri() + '?mode=ro', uri=True, timeout=2)) as conn:
                conn.execute('PRAGMA query_only=ON')
                row = conn.execute('SELECT CASE WHEN length(CAST(c.payload AS BLOB))<=? THEN c.payload END '
                                   'FROM conversations c JOIN conversation_meta m '
                                   'ON m.conversation_id=c.conversation_id '
                                   'WHERE c.conversation_id=? AND m.user_id=?',
                                   (self.MAX_ARCHIVE_BYTES, conversation_id, user_id)).fetchone()
                if row is None:
                    raise LookupError('Conversation history unavailable')
                archive = self._decode_archive(row[0])
                return archive[offset:] if limit is None else archive[offset:offset + limit]
        except (sqlite3.Error, OSError, ValueError, TypeError, RecursionError):
            raise RuntimeError('Conversation archive unavailable') from None

    def get_context_for_llm(self, conversation_id: str) -> str:
        """为 LLM 生成上下文字符串"""
        working = self.get_working_memory(conversation_id)

        if not working:
            return ""

        context_parts = []
        for msg in working:
            role = "用户" if msg["role"] == "user" else "助手"
            context_parts.append(f"{role}: {msg['content']}")

        return "\n".join(context_parts)

    def search_conversations(
        self,
        user_id: str = None,
        keyword: str = None,
        limit: int = 10,
    ) -> List[Dict]:
        """搜索对话"""
        results = []

        for conv_id, metadata in self.metadata.items():
            if user_id and metadata.get("user_id") != user_id:
                continue

            if keyword:
                messages = self._cache.get(conv_id, [])
                has_keyword = any(keyword in msg.get("content", "") for msg in messages)
                if not has_keyword:
                    continue

            results.append(
                {
                    "conversation_id": conv_id,
                    "metadata": metadata,
                    "preview": self._cache.get(conv_id, [{}])[-1].get("content", "")[:100],
                }
            )

        # 按最后活动时间排序
        results.sort(
            key=lambda x: x["metadata"].get("last_activity", ""),
            reverse=True,
        )

        return results[:limit]

    def list_conversations(self, user_id: str, limit: int = 30) -> List[Dict]:
        """列出某用户的会话(按最后活动时间降序),供「历史对话」侧栏使用。

        2026-10 内测:UI/API 从来没有会话列表,用户无法查看/继续历史会话。
        数据源是持久化的 conversation_meta(last_activity/message_count 已落库),
        因此重启后仍可列出。
        """
        if not user_id:
            return []
        owned = [
            (cid, md) for cid, md in self.metadata.items()
            if md.get("user_id") == user_id
        ]
        owned.sort(key=lambda item: item[1].get("last_activity") or "", reverse=True)
        out = []
        for cid, md in owned[: max(1, int(limit))]:
            out.append({
                "conversation_id": cid,
                "message_count": md.get("message_count", 0),
                "created_at": md.get("created_at"),
                "last_activity": md.get("last_activity"),
                "preview": self.get_conversation_preview(cid),
            })
        return out

    def get_conversation_preview(self, conversation_id: str, max_chars: int = 40) -> str:
        """会话标题:优先取**第一条**用户消息(像标题),没有则退到最后一条。"""
        owner = (self.metadata.get(conversation_id) or {}).get('user_id')
        messages = (self.get_archived_history(conversation_id, user_id=owner) if owner
                    else self._cache.get(conversation_id) or [])
        for m in messages:
            if m.get("role") == "user" and str(m.get("content", "")).strip():
                return str(m["content"]).strip().replace("\n", " ")[:max_chars]
        if messages:
            return str(messages[-1].get("content", "")).strip().replace("\n", " ")[:max_chars]
        return ""

    def set_conversation_user(self, conversation_id: str, user_id: str) -> bool:
        """绑定会话归属(幂等,仅写穿 meta)。

        历史会话列表按 user_id 过滤,而 `add_message` 建 meta 时 user_id 为 None;
        调用方(如 chat_enhanced)必须显式绑定,否则该会话在列表里永远见不到。
        """
        if not conversation_id or not user_id:
            return False
        with self._write_lock:
            md = deepcopy(self.metadata.get(conversation_id) or {})
            if md.get("user_id") not in (None, "", user_id):
                return False
            md["user_id"] = user_id
            md.setdefault("message_count", len(self._cache.get(conversation_id, [])))
            md.setdefault("created_at", datetime.now().isoformat())
            if not self._persist_both(conversation_id, metadata=md):
                return False
            return True

    def delete_conversation(self, conversation_id: str) -> bool:
        """删除对话(内存 + DB 同步)"""
        with self._write_lock:
            if not self._delete_from_db(conversation_id):
                return False
            self._cache.pop(conversation_id, None)
            self.metadata.pop(conversation_id, None)
            self.working_memory.pop(conversation_id, None)
            from memory.session_state import SessionStateStore
            SessionStateStore(self.db_path).forget_conversation(conversation_id)
            return True

    def cleanup_expired(self) -> int:
        """Expire durable history without racing a newer instance's commit.

        Read and delete under the same database write lock. RAM timestamps are
        only a local projection and may predate another writer's saved turn.
        """
        with self._write_lock:
            conn = None
            expired_ids = []
            try:
                conn = self._get_conn()
                with conn:
                    conn.execute('BEGIN IMMEDIATE')
                    expired_threshold = datetime.now() - timedelta(days=self.CONVERSATION_TTL_DAYS)
                    rows = conn.execute('SELECT conversation_id, last_activity FROM conversation_meta').fetchall()
                    for conv_id, last_activity in rows:
                        if not isinstance(last_activity, str) or not last_activity:
                            continue
                        try:
                            expired = datetime.fromisoformat(last_activity) < expired_threshold
                        except (ValueError, TypeError):
                            continue  # Unknown/ambiguous time is never evidence of expiry.
                        if expired:
                            conn.execute("UPDATE agent_command_outbox SET status='blocked',blocked_code='ARCHIVE_EXPIRED' WHERE conversation_id=? AND status='pending'",
                                         (conv_id,))
                            conn.execute("DELETE FROM agent_command_outbox WHERE conversation_id=? AND status='delivered'",
                                         (conv_id,))
                            conn.execute('DELETE FROM conversations WHERE conversation_id=?', (conv_id,))
                            conn.execute('DELETE FROM conversation_meta WHERE conversation_id=?', (conv_id,))
                            expired_ids.append(conv_id)
            except Exception as error:
                _logger.warning('[STM] 过期归档清理未提交: %s', type(error).__name__)
                return 0
            finally:
                if conn is not None:
                    self._release(conn)
            for conv_id in expired_ids:
                self._cache.pop(conv_id, None)
                self.metadata.pop(conv_id, None)
                self.working_memory.pop(conv_id, None)
            from memory.session_state import SessionStateStore
            SessionStateStore(self.db_path).cleanup_expired()
            return len(expired_ids)

    def get_stats(self) -> Dict[str, Any]:
        """获取统计信息"""
        total_messages = sum(len(msgs) for msgs in self._cache.values())

        return {
            "total_conversations": len(self._cache),
            "total_messages": total_messages,
            "avg_messages_per_conversation": (
                total_messages / len(self._cache) if self._cache else 0
            ),
            "active_conversations": sum(
                1
                for m in self.metadata.values()
                if (
                    datetime.now()
                    - datetime.fromisoformat(m.get("last_activity", datetime.now().isoformat()))
                ).days
                < 1
            ),
        }

    def extract_preferences(self, conversation_id: str) -> Dict[str, Any]:
        """从对话中提取偏好信息"""
        messages = self._cache.get(conversation_id, [])

        preferences = {
            "interests": [],
            "questions": [],
            "actions": [],
            "feedback": [],
        }

        for msg in messages:
            content = msg.get("content", "")
            msg_meta = msg.get("metadata", {})
            intent = msg_meta.get("intent", "")

            if msg["role"] == "user":
                if intent == "knowledge_query":
                    preferences["questions"].append(content)
                elif intent == "action_report":
                    preferences["actions"].append(content)
                elif intent in ["feedback", "suggestion_accept", "suggestion_reject"]:
                    preferences["feedback"].append(content)

        return preferences


# ============================================================
# 单例工厂
# ============================================================
_short_term_instance: Optional["ShortTermMemory"] = None
_short_term_lock = threading.Lock()


def get_short_term_memory() -> "ShortTermMemory":
    """获取共享的 ShortTermMemory 单例。

    GreenAgent / LangGraphAgent / MemoryConsolidator 必须共享同一个实例,
    否则会出现写入与读取不在同一对象上的数据竞争,导致记忆丢失。
    """
    global _short_term_instance
    if _short_term_instance is None:
        with _short_term_lock:
            if _short_term_instance is None:
                _short_term_instance = ShortTermMemory()
    return _short_term_instance


def reset_short_term_memory() -> None:
    """重置单例(仅供测试使用)。"""
    global _short_term_instance
    with _short_term_lock:
        _short_term_instance = None
