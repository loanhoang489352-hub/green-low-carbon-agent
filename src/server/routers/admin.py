# -*- coding: utf-8 -*-
"""P17: 管理后台 API — 用户/对话/反馈浏览 + 轻管理动作。

所有路由 `auth_required=True + admin_required=True`(需 is_admin 角色)。
只读白名单表/列;**绝不触碰** user_llm_keys / user_llm_profiles /
accounts.password_hash / user_sessions.session_id 等凭据字段。
"""
import json
from pathlib import Path
from urllib.parse import urlparse, parse_qs

from paths import ACCOUNTS_DB, USER_PROFILES_DB, FEEDBACK_DB, SHORT_TERM_DB, LONG_TERM_MEMORY_DB


# ---------- 数据访问辅助(只读白名单表/列) ----------

def _query(db_path, sql, params=()):
    """只读查询,返回 dict 列表。连接由 db.connection 池管 TTL。"""
    from db.connection import get_connection

    conn = get_connection(db_path)
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        pass  # 池化连接 60s TTL 自动关


def _write(db_path, sql, params=()):
    """写操作,commit 后返回影响行数。"""
    from db.connection import get_connection

    conn = get_connection(db_path)
    cur = conn.cursor()
    cur.execute(sql, params)
    conn.commit()
    return cur.rowcount


def _qint(query, key, default):
    try:
        return int(query.get(key, [str(default)])[0])
    except (ValueError, TypeError, IndexError):
        return default


def _username_map():
    """user_id → username(账号维度,不含密码)。"""
    rows = _query(
        ACCOUNTS_DB,
        """
        SELECT ap.user_id, a.username
        FROM account_profiles ap JOIN accounts a ON a.account_id = ap.account_id
        """,
    )
    return {r["user_id"]: r["username"] for r in rows}


def _account_id_for_user(user_id):
    """user_id → account_id(用于停用/恢复账号)。老数据 user_id == account_id 时兜底。"""
    rows = _query(ACCOUNTS_DB, "SELECT account_id FROM account_profiles WHERE user_id = ?", (user_id,))
    if rows:
        return rows[0]["account_id"]
    rows2 = _query(ACCOUNTS_DB, "SELECT account_id FROM accounts WHERE account_id = ?", (user_id,))
    return rows2[0]["account_id"] if rows2 else None


def _profile_summary(profile_data):
    """从 profile_data JSON 提取后台展示用的摘要字段。"""
    basic = profile_data.get("basic_info") or {}
    eco = profile_data.get("eco_profile") or {}
    stats = profile_data.get("statistics") or {}
    return {
        "region": basic.get("region"),
        "behavior_stage": eco.get("behavior_stage"),
        "primary_interests": eco.get("primary_interests") or [],
        "onboarding_completed": bool(profile_data.get("onboarding_completed")),
        "onboarding_step": profile_data.get("onboarding_step", 0),
        "total_conversations": stats.get("total_conversations", 0),
        "total_messages": stats.get("total_messages", 0),
        "feedback_given": stats.get("feedback_given", 0),
    }


def _split_path(handler):
    return [p for p in handler.path.strip("/").split("/") if p]


def _preview_from_payload(payload, max_chars=60):
    """取第一条用户消息作预览(像标题)。"""
    try:
        msgs = json.loads(payload) if payload else []
    except (json.JSONDecodeError, TypeError):
        return ""
    for m in msgs:
        if isinstance(m, dict) and m.get("role") == "user" and str(m.get("content", "")).strip():
            return str(m["content"]).strip().replace("\n", " ")[:max_chars]
    return ""


def register_admin_routes(registry) -> None:
    """注册管理后台路由(全部 admin_required)。"""
    from server.errors import APIError

    # ---- 页面 + 静态资源(公开,JS 靠 /api/admin/me 校验管理员) ----
    def admin_page(handler):
        html_path = Path(__file__).resolve().parent.parent.parent / "web" / "admin.html"
        if not html_path.exists():
            html_path = handler.project_root / "web" / "admin.html"
        if html_path.exists():
            content = html_path.read_text(encoding="utf-8")
            handler.send_response(200)
            handler.send_header("Content-type", "text/html; charset=utf-8")
            handler.send_header("Cache-Control", "no-store")
            handler.end_headers()
            handler.wfile.write(content.encode("utf-8"))
        else:
            raise APIError("NOT_FOUND", "admin.html not found")

    def admin_asset(handler):
        assets = {
            "/admin.js": ("admin.js", "application/javascript; charset=utf-8"),
            "/admin.css": ("admin.css", "text/css; charset=utf-8"),
        }
        filename, content_type = assets[urlparse(handler.path).path]
        asset = handler.project_root / "web" / filename
        if not asset.is_file():
            raise APIError("NOT_FOUND", "admin asset unavailable")
        content = asset.read_bytes()
        handler.send_response(200)
        handler.send_header("Content-Type", content_type)
        handler.send_header("Content-Length", str(len(content)))
        handler.send_header("Cache-Control", "no-cache")
        handler.end_headers()
        handler.wfile.write(content)

    # ---- GET /api/admin/me ----
    def admin_me(handler):
        handler.send_json({"ok": True, "admin": getattr(handler, "current_user", {})})

    # ---- GET /api/admin/stats ----
    def admin_stats(handler):
        total_accounts = _query(ACCOUNTS_DB, "SELECT COUNT(*) AS c FROM accounts")[0]["c"]
        total_profiles = _query(USER_PROFILES_DB, "SELECT COUNT(*) AS c FROM user_profiles")[0]["c"]
        total_conversations = _query(SHORT_TERM_DB, "SELECT COUNT(*) AS c FROM conversation_meta")[0]["c"]
        total_messages = _query(
            SHORT_TERM_DB, "SELECT COALESCE(SUM(message_count), 0) AS c FROM conversation_meta"
        )[0]["c"]
        fb = _query(
            FEEDBACK_DB,
            """
            SELECT COUNT(*) AS total,
                   SUM(feedback_type = 'like') AS likes,
                   SUM(feedback_type = 'dislike') AS dislikes,
                   SUM(feedback_type = 'comment') AS comments
            FROM message_feedback
            """,
        )[0]
        handler.send_json({
            "ok": True,
            "total_accounts": total_accounts,
            "total_profiles": total_profiles,
            "total_conversations": total_conversations,
            "total_messages": total_messages,
            "total_feedback": fb["total"],
            "likes": fb["likes"],
            "dislikes": fb["dislikes"],
            "comments": fb["comments"],
        })

    # ---- GET /api/admin/users ----
    def admin_users(handler):
        accounts = _query(
            ACCOUNTS_DB,
            """
            SELECT account_id, username, created_at, last_login, is_active, is_admin
            FROM accounts ORDER BY created_at DESC
            """,
        )
        acct_to_user = {
            r["account_id"]: r["user_id"]
            for r in _query(ACCOUNTS_DB, "SELECT account_id, user_id FROM account_profiles")
        }
        prof_by_user = {}
        for r in _query(USER_PROFILES_DB, "SELECT user_id, profile_data FROM user_profiles"):
            try:
                prof_by_user[r["user_id"]] = json.loads(r["profile_data"])
            except (json.JSONDecodeError, TypeError):
                prof_by_user[r["user_id"]] = {}
        users = []
        for a in accounts:
            uid = acct_to_user.get(a["account_id"])
            pd = prof_by_user.get(uid)
            users.append({
                "account_id": a["account_id"],
                "username": a["username"],
                "user_id": uid,
                "created_at": a["created_at"],
                "last_login": a["last_login"],
                "is_active": bool(a["is_active"]),
                "is_admin": bool(a["is_admin"]),
                "profile": _profile_summary(pd) if pd else None,
            })
        handler.send_json({"ok": True, "users": users, "total": len(users)})

    # ---- GET /api/admin/users/{user_id} ----
    def admin_user_detail(handler):
        parts = _split_path(handler)
        user_id = parts[-1] if len(parts) >= 4 else None
        if not user_id:
            raise APIError("BAD_REQUEST", "user_id required")

        account_id = _account_id_for_user(user_id)
        account = None
        if account_id:
            rows = _query(
                ACCOUNTS_DB,
                "SELECT account_id, username, created_at, last_login, is_active, is_admin "
                "FROM accounts WHERE account_id = ?",
                (account_id,),
            )
            account = rows[0] if rows else None

        profile = None
        prof_rows = _query(USER_PROFILES_DB, "SELECT profile_data FROM user_profiles WHERE user_id = ?", (user_id,))
        if prof_rows:
            try:
                profile = json.loads(prof_rows[0]["profile_data"])
            except (json.JSONDecodeError, TypeError):
                profile = {}

        conversations = _query(
            SHORT_TERM_DB,
            "SELECT conversation_id, message_count, last_activity, created_at "
            "FROM conversation_meta WHERE user_id = ? ORDER BY last_activity DESC",
            (user_id,),
        )
        feedback = _query(
            FEEDBACK_DB,
            "SELECT message_id, conversation_id, feedback_type, reason, comment, created_at "
            "FROM message_feedback WHERE user_id = ? ORDER BY created_at DESC",
            (user_id,),
        )
        memories = _query(
            LONG_TERM_MEMORY_DB,
            "SELECT id, memory_type, content, importance, created_at "
            "FROM user_memories WHERE user_id = ? ORDER BY created_at DESC LIMIT 200",
            (user_id,),
        )
        handler.send_json({
            "ok": True,
            "user_id": user_id,
            "account": account,
            "profile": profile,
            "conversations": conversations,
            "feedback": feedback,
            "memories": memories,
        })

    # ---- GET /api/admin/conversations ----
    def admin_conversations(handler):
        qs = parse_qs(urlparse(handler.path).query)
        user_id = qs.get("user_id", [None])[0]
        keyword = qs.get("q", [None])[0]
        limit = max(1, min(_qint(qs, "limit", 50), 500))

        sql = (
            "SELECT cm.conversation_id, cm.user_id, cm.message_count, cm.last_activity, "
            "cm.created_at, c.payload "
            "FROM conversation_meta cm LEFT JOIN conversations c ON c.conversation_id = cm.conversation_id"
        )
        where, params = [], []
        if user_id:
            where.append("cm.user_id = ?")
            params.append(user_id)
        if keyword:
            where.append("c.payload LIKE ?")
            params.append(f"%{keyword}%")
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY cm.last_activity DESC LIMIT ?"
        params.append(limit)

        uname = _username_map()
        out = []
        for r in _query(SHORT_TERM_DB, sql, tuple(params)):
            out.append({
                "conversation_id": r["conversation_id"],
                "user_id": r["user_id"],
                "username": uname.get(r["user_id"]),
                "message_count": r["message_count"],
                "last_activity": r["last_activity"],
                "created_at": r["created_at"],
                "preview": _preview_from_payload(r.get("payload")),
            })
        handler.send_json({"ok": True, "conversations": out, "total": len(out)})

    # ---- GET /api/admin/conversations/{conv_id} ----
    def admin_conversation_detail(handler):
        parts = _split_path(handler)
        conv_id = parts[-1] if len(parts) >= 4 else None
        if not conv_id:
            raise APIError("BAD_REQUEST", "conversation_id required")
        rows = _query(SHORT_TERM_DB, "SELECT payload FROM conversations WHERE conversation_id = ?", (conv_id,))
        messages = []
        if rows and rows[0].get("payload"):
            try:
                messages = json.loads(rows[0]["payload"])
            except (json.JSONDecodeError, TypeError):
                messages = []
        meta = _query(
            SHORT_TERM_DB,
            "SELECT user_id, message_count, last_activity, created_at "
            "FROM conversation_meta WHERE conversation_id = ?",
            (conv_id,),
        )
        handler.send_json({
            "ok": True,
            "conversation_id": conv_id,
            "meta": meta[0] if meta else None,
            "messages": messages,
        })

    # ---- GET /api/admin/feedback ----
    def admin_feedback(handler):
        qs = parse_qs(urlparse(handler.path).query)
        days = _qint(qs, "days", 30)
        ftype = qs.get("type", [None])[0]
        user_id = qs.get("user_id", [None])[0]
        limit = max(1, min(_qint(qs, "limit", 200), 1000))

        from feedback.feedback_manager import FeedbackManager

        fm = FeedbackManager()
        stats = fm.get_feedback_stats(days)
        negative = fm.get_recent_negative_feedback(limit)

        sql = (
            "SELECT mf.message_id, mf.user_id, mf.conversation_id, mf.feedback_type, "
            "mf.reason, mf.comment, mf.created_at FROM message_feedback mf"
        )
        where, params = [], []
        if ftype:
            where.append("mf.feedback_type = ?")
            params.append(ftype)
        if user_id:
            where.append("mf.user_id = ?")
            params.append(user_id)
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY mf.created_at DESC LIMIT ?"
        params.append(limit)

        uname = _username_map()
        items = _query(FEEDBACK_DB, sql, tuple(params))
        for it in items:
            it["username"] = uname.get(it["user_id"])

        handler.send_json({"ok": True, "stats": stats, "negative": negative, "items": items})

    # ---- POST /api/admin/users/{user_id}/deactivate ----
    def admin_deactivate(handler, data):
        parts = _split_path(handler)
        # /api/admin/users/{user_id}/deactivate
        user_id = parts[-2] if len(parts) >= 5 else None
        if not user_id:
            raise APIError("BAD_REQUEST", "user_id required")
        active = bool(data.get("active", False))
        account_id = _account_id_for_user(user_id)
        if not account_id:
            raise APIError("NOT_FOUND", "账号不存在")
        _write(ACCOUNTS_DB, "UPDATE accounts SET is_active = ? WHERE account_id = ?",
               (1 if active else 0, account_id))
        if not active:
            # 停用同时销毁其所有会话(避免已登录用户继续操作)
            _write(ACCOUNTS_DB, "UPDATE user_sessions SET is_valid = 0 WHERE account_id = ?", (account_id,))
        handler.send_json({"ok": True, "account_id": account_id, "user_id": user_id, "active": active})

    # ---- POST /api/admin/conversations/{conv_id}/delete ----
    def admin_delete_conversation(handler, data):
        parts = _split_path(handler)
        # /api/admin/conversations/{conv_id}/delete
        conv_id = parts[-2] if len(parts) >= 5 else None
        if not conv_id:
            raise APIError("BAD_REQUEST", "conversation_id required")
        from memory.short_term import get_short_term_memory
        from agent.conversation_store import get_conversation_store

        get_short_term_memory().delete_conversation(conv_id)
        try:
            get_conversation_store().remove(conv_id)
        except Exception:
            pass
        handler.send_json({"ok": True, "conversation_id": conv_id})

    registry.add_route("GET", "/admin", admin_page, auth_required=False, description="P17: 管理后台页面")
    registry.add_route("GET", "/admin.html", admin_page, auth_required=False, description="P17: 管理后台页面")
    registry.add_route("GET", "/admin.js", admin_asset, auth_required=False, description="P17: 管理后台 JS")
    registry.add_route("GET", "/admin.css", admin_asset, auth_required=False, description="P17: 管理后台 CSS")
    registry.add_route("GET", "/api/admin/me", admin_me, auth_required=True, admin_required=True,
                       description="P17: 管理员身份")
    registry.add_route("GET", "/api/admin/stats", admin_stats, auth_required=True, admin_required=True,
                       description="P17: 后台概览统计")
    registry.add_route("GET", "/api/admin/users", admin_users, auth_required=True, admin_required=True,
                       description="P17: 用户列表")
    registry.add_route("GET", "^/api/admin/users/", admin_user_detail, auth_required=True, admin_required=True,
                       description="P17: 用户详情")
    registry.add_route("POST", "^/api/admin/users/", admin_deactivate, auth_required=True, admin_required=True,
                       description="P17: 停用/恢复账号")
    registry.add_route("GET", "/api/admin/conversations", admin_conversations, auth_required=True, admin_required=True,
                       description="P17: 对话列表/搜索")
    registry.add_route("GET", "^/api/admin/conversations/", admin_conversation_detail, auth_required=True, admin_required=True,
                       description="P17: 对话逐条")
    registry.add_route("POST", "^/api/admin/conversations/", admin_delete_conversation, auth_required=True, admin_required=True,
                       description="P17: 删除对话")
    registry.add_route("GET", "/api/admin/feedback", admin_feedback, auth_required=True, admin_required=True,
                       description="P17: 反馈聚合看板")
