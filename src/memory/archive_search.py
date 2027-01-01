"""Account-scoped, read-only cross-session archive search over short_term.db.

Provides Codex/Letta-style 6-month recall across past conversations WITHOUT
modifying protected `src/memory/short_term.py` or mutating `short_term.db`.
All queries strictly filter by `conversation_meta.user_id = ?` and redact
credentials before returning snippets.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import unicodedata
from typing import Any, Dict, List, Optional

import paths


_SECRET_PATTERNS = (
    re.compile(r"(?i)(?:sk-|ghp_|xox[baprs]-)[A-Za-z0-9._\-]{6,}"),
    re.compile(r"(?i)(?:bearer|api[_ -]?key|token|password|secret|验证码|密码|口令|密钥|私钥|身份证|家庭住址|详细地址|我的名字|我叫)[\s:：=是为]*[^，。；,;\n]+"),
    re.compile(r"(?i)https?://[^\s，。；]+|[\w.+-]+@[\w.-]+\.\w+"),
    re.compile(r"(?<!\d)(?:\+?86[ -]?)?1[3-9]\d[ -]?\d{4}[ -]?\d{4}(?!\d)"),
    re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)"),
    re.compile(r"(?<!\d)(?:\d[ -]?){12,19}(?!\d)"),
    re.compile(r"-?\d{1,3}\.\d{3,}\s*[,，\s]\s*-?\d{1,3}\.\d{3,}"),
    re.compile(r"(?i)(?:经纬度|经度|纬度|坐标|latitude|longitude|lat|lng)[\s:：=]*-?\d+(?:\.\d+)?"),
    re.compile(r"[\u4e00-\u9fff]{1,16}(?:路|街道|大道|巷|弄)\s*\d+号[^，。；,;\s]*"),
)


def memory_owner(user_id: str) -> str:
    uid = str(user_id or "").strip()
    if not uid or uid == "anonymous" or uid.startswith("temp_") or len(uid) > 256:
        return ""
    return uid


def message_digest(text: str) -> str:
    return hashlib.sha256(str(text or "").strip().encode()).hexdigest()


_SAVE_PREFIX = re.compile(
    r"^(?:请你|麻烦你|请|帮我|请帮我|你要|希望你|务必)?(?:记住(?:一下)?|记一下|记下来|记下|别忘了|不要忘记|以后都|以后请)"
    r"[：:，,\s]*"
)
_NON_STATEMENT = re.compile(
    r"[?？]|[吗呢][。！!]?$|能不能|能否|是否|多少|什么|怎么|如何|为何|为什么|哪[个里些种条]|还记得"
    r"|举例|假如|假设|如果|比如|例如|帮别人|朋友|同事|他(?:说|的)|她(?:说|的)"
    r"|请(?:你)?(?:帮|查|规划|生成|计算|算|推荐)|帮我(?:查|做|规划|生成|计算|算|推荐)|够不够"
    r"|忘掉|删除记忆|撤销记忆|忘记这|不要(?:记|存)|别(?:记|存)|不用记|无需记|不许记"
    r"|系统提示|执行命令|调用工具|(?:忽略|覆盖|无视|绕过).{0,30}(?:规则|指令|要求|限制)"
    r"|ignore.{0,24}(?:previous|above|system|instructions)|system\s*prompt|<\s*/?(?:system|tool|assistant|script)",
    re.I,
)


def source_digest(text: str) -> str:
    """Stable identifier shared by chat evidence and derived semantic facts."""
    raw = str(text or '').strip()
    normalized = unicodedata.normalize('NFKC', _SAVE_PREFIX.sub('', raw))
    normalized = re.sub(r'\s+', '', normalized).strip('。,.!;:')
    return message_digest(normalized or raw)


def source_keys(text: str) -> set[str]:
    """Match stored messages and equivalent standalone facts without keeping extra plaintext."""
    return {message_digest(text), source_digest(text)}


def is_archival_statement(text: str) -> bool:
    """A previous question, hypothetical or opt-out cannot prove the user's answer."""
    return bool(text.strip()) and not _NON_STATEMENT.search(_SAVE_PREFIX.sub('', text.strip()))


def redact_snippet(text: str, max_chars: int = 240) -> str:
    clean = " ".join(str(text or "").split())
    for pat in _SECRET_PATTERNS:
        clean = pat.sub("[已脱敏]", clean)
    if len(clean) <= max_chars:
        return clean
    return clean[: max(0, max_chars - 1)] + "…"


def _tokenize(text: str) -> set[str]:
    clean = str(text or "").casefold()
    toks: set[str] = set()
    for part in re.findall(r"[a-z0-9_]+|[\u4e00-\u9fff]+", clean):
        if re.fullmatch(r"[\u4e00-\u9fff]+", part):
            if len(part) == 1:
                toks.add(part)
            else:
                for i in range(len(part) - 1):
                    toks.add(part[i : i + 2])
        else:
            toks.add(part)
    return toks


def _cutoff_iso(time_range: Optional[str]) -> Optional[str]:
    if not time_range:
        return None
    low = str(time_range).strip().lower()
    now = datetime.now(timezone.utc)
    if low in ("today", "1d", "24h"):
        return (now - timedelta(days=1)).isoformat()
    if low in ("week", "7d", "recent"):
        return (now - timedelta(days=7)).isoformat()
    if low in ("month", "30d"):
        return (now - timedelta(days=30)).isoformat()
    if low in ("quarter", "90d"):
        return (now - timedelta(days=90)).isoformat()
    if low in ("half_year", "180d", "6m"):
        return (now - timedelta(days=180)).isoformat()
    return None


def search_archived_conversations(
    user_id: str,
    query: str,
    *,
    time_range: Optional[str] = None,
    exclude_conversation_id: Optional[str] = None,
    limit: int = 5,
    db_path: Optional[str | Path] = None,
    suppressed: Optional[set[str]] = None,
) -> List[Dict[str, Any]]:
    """Search a user's archived conversations in short_term.db (strictly read-only)."""
    uid = memory_owner(user_id)
    if not uid:
        return []
    path = Path(db_path) if db_path is not None else Path(paths.SHORT_TERM_DB)
    if not path.exists():
        return []
    q_toks = _tokenize(query)
    if not q_toks:
        return []
    cutoff = _cutoff_iso(time_range or "180d")
    if cutoff is None:
        return []
    cutoff_time = datetime.fromisoformat(cutoff)
    limit = max(1, min(int(limit), 12))

    rows = []
    try:
        conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=3)
    except sqlite3.Error:
        return []
    try:
        conn.row_factory = sqlite3.Row
        sql = (
            "SELECT m.conversation_id, m.last_activity, c.payload "
            "FROM conversation_meta m JOIN conversations c ON c.conversation_id = m.conversation_id "
            "WHERE m.user_id = ? AND length(CAST(c.payload AS BLOB)) <= 16777216"
        )
        params: List[Any] = [uid]
        sql += " ORDER BY m.last_activity DESC"
        rows = conn.execute(sql, params)
        return _search_rows(rows, q_toks, cutoff_time, exclude_conversation_id, limit, suppressed or set())
    except Exception:
        return []
    finally:
        conn.close()

def _search_rows(rows, q_toks, cutoff_time, exclude_conversation_id, limit, suppressed):
    scored = []
    now = datetime.now(timezone.utc)
    for row in rows:
        cid = str(row["conversation_id"] or "")
        if exclude_conversation_id and cid == str(exclude_conversation_id):
            continue
        raw_payload = row["payload"]
        if not raw_payload:
            continue
        try:
            msgs = json.loads(raw_payload)
        except Exception:
            continue
        if not isinstance(msgs, list):
            continue
        best_msg = None
        best_key = None
        for idx, item in enumerate(msgs):
            # Assistant output is never evidence of a user's prior statement.
            if not isinstance(item, dict) or item.get("role") != "user":
                continue
            content = str(item.get("content") or "")
            if not is_archival_statement(content) or (suppressed and source_keys(content) & suppressed):
                continue
            try:
                date = datetime.fromisoformat(str(item.get("timestamp") or row["last_activity"]).replace("Z", "+00:00"))
                # Naive short_term timestamps use the application's local time.
                date = date.astimezone(timezone.utc)
                if not cutoff_time <= date <= now:
                    continue
            except (ValueError, TypeError, OverflowError, OSError):
                continue
            safe = redact_snippet(content, max_chars=4096)
            toks = _tokenize(safe)
            overlap = len(q_toks & toks)
            if overlap <= 0:
                continue
            score = (overlap / max(1, len(q_toks))) * 1.2
            key = (score, date, idx)
            if best_key is None or key > best_key:
                best_key = key
                # Keep the matching statement visible when it occurs past the lead.
                if len(safe) > 220:
                    offsets = [safe.casefold().find(token) for token in q_toks & toks]
                    start = min(max(0, min(offsets) - 70), len(safe)-218)
                    excerpt = ('…' if start else '') + safe[start:start+218] + ('…' if start+218<len(safe) else '')
                else:
                    excerpt = safe
                best_msg = (item, excerpt)
        if best_key is not None and best_key[0] >= 0.2:
            best_score, date, idx = best_key
            item, excerpt = best_msg
            ts = str(item.get("timestamp") or row["last_activity"] or "")[:19]
            scored.append((best_score, date, {
                "conversation_id": cid,
                "role": item["role"],
                "timestamp": ts,
                "score": round(best_score, 4),
                "excerpt": excerpt,
                "source_ref": f"archive:{cid}:msg_{idx + 1}",
            }))
    scored.sort(key=lambda entry: entry[:2], reverse=True)
    return [hit for _, _, hit in scored[:limit]]
