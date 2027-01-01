"""Owner-scoped Codex Memory Hub & Provenance REST APIs (`/api/memory/*`).

All endpoints require authentication (`auth_required=True`) and strictly bind
to the logged-in user's `user_id` via `resolve_user_id`. Anonymous callers
receive HTTP 401. Write endpoints respect `delegation_level != 3`.
"""
from __future__ import annotations

import base64
from datetime import datetime, timezone
import io
from urllib.parse import parse_qs, urlsplit
import zipfile
from typing import Any, Dict, List

from memory.archive_search import memory_owner
from server.errors import APIError
from server.identity import is_logged_in, resolve_user_id


def _pages(uid, svc):
    """Export only current, account-indexed generated pages. No directory glob."""
    files = svc.export_memory_pages(uid)
    try:
        from user_profile.wiki_store import get_wiki_store, PAGE_PATHS
        wiki = get_wiki_store()
        revision = wiki.current_revision(uid) if wiki else ""
        if not revision:
            return files
        for page in wiki.list_pages(uid):
            key = page.get("page_id", "")
            if (key not in PAGE_PATHS or key.startswith("manual.") or
                    page.get("profile_revision") != revision):
                continue
            current = wiki.read_page(uid, key)
            if current and current.get("profile_revision") == revision:
                files[PAGE_PATHS[key]] = str(current.get("content") or "")
    except (OSError, ValueError, RuntimeError):
        pass
    return files


def register_memory_routes(registry) -> None:
    def _uid(handler, data=None) -> str:
        uid = memory_owner(resolve_user_id(handler, data or {}))
        if not is_logged_in(handler) or not uid:
            raise APIError("UNAUTHORIZED", "需要登录才能访问长期记忆。")
        return str(uid)

    def _guard_writable(uid: str) -> None:
        from memory.codex_memory import can_write_memory
        if not can_write_memory(uid):
            raise APIError("FORBIDDEN", "当前账号只读或授权状态不可用，未保存。")

    def memory_overview(handler):
        uid = _uid(handler)
        from memory.codex_memory import get_codex_memory_service
        svc = get_codex_memory_service()
        data = svc.get_overview(uid)

        # Include active scoped beliefs + profile-wiki file summaries (read-only)
        beliefs: List[Dict[str, Any]] = []
        try:
            store = svc.hub._get_belief_store()
            if store is not None:
                proj = store.project(uid)
                beliefs = [{"target": key, "scope_type": ev.scope_type, "valid_until": ev.valid_until}
                           for key, ev in list(proj.active_exclusions.items())[:20]]
        except Exception:
            beliefs = []

        wiki_files = [{"name": name, "chars": len(content), "preview": content[:400]}
                      for name, content in _pages(uid, svc).items()]
        data["beliefs"] = beliefs
        data["wiki_files"] = wiki_files
        handler.send_json({"ok": True, **data})

    def memory_remember(handler, data):
        uid = _uid(handler, data)
        _guard_writable(uid)
        fact = str((data or {}).get("fact") or (data or {}).get("content") or "").strip()
        if not fact or len(fact) > 240:
            raise APIError("BAD_REQUEST", "请提供 2-240 字的有效记忆内容。")
        category = str((data or {}).get("category") or "preference").strip()[:32]
        topic_key = str((data or {}).get("topic_key") or "").strip()[:64] or None
        pinned = bool((data or {}).get("pinned", True))
        from memory.codex_memory import get_codex_memory_service
        res = get_codex_memory_service().remember_explicit(
            user_id=uid, fact=fact, category=category, topic_key=topic_key,
            pinned=pinned, source_ref="ui:memory_hub",
        )
        handler.send_json({"ok": bool(res.get("saved")), **res})

    def memory_pin(handler, data):
        uid = _uid(handler, data)
        _guard_writable(uid)
        mid = str((data or {}).get("memory_id") or "").strip()
        if not mid:
            raise APIError("BAD_REQUEST", "缺少 memory_id。")
        pinned = bool((data or {}).get("pinned", True))
        from memory.codex_memory import get_codex_memory_service
        ok = get_codex_memory_service().pin_item(uid, mid, pinned=pinned)
        if not ok:
            raise APIError("NOT_FOUND", "未找到该记忆条目。")
        handler.send_json({"ok": True, "memory_id": mid, "pinned": pinned})

    def memory_correct(handler, data):
        uid = _uid(handler, data)
        _guard_writable(uid)
        mid = str((data or {}).get("memory_id") or "").strip()
        content = str((data or {}).get("content") or "").strip()
        if not mid or not content or len(content) > 240:
            raise APIError("BAD_REQUEST", "请提供有效的 memory_id 与更正后的内容（<=240字）。")
        from memory.codex_memory import get_codex_memory_service, sanitize_memory_text
        new_id = get_codex_memory_service().correct_item(uid, mid, content)
        if not new_id:
            raise APIError("NOT_FOUND", "未找到该记忆条目。")
        handler.send_json({"ok": True, "old_memory_id": mid, "memory_id": new_id, "content": sanitize_memory_text(content)})

    def memory_forget(handler, data):
        uid = _uid(handler, data)
        _guard_writable(uid)
        mid = str((data or {}).get("memory_id") or "").strip()
        if not mid:
            raise APIError("BAD_REQUEST", "缺少 memory_id。")
        from memory.codex_memory import get_codex_memory_service
        ok = get_codex_memory_service().forget_item(uid, mid)
        if not ok:
            raise APIError("NOT_FOUND", "未找到该记忆条目。")
        handler.send_json({"ok": True, "memory_id": mid, "deleted": True})

    def memory_export_obsidian(handler):
        uid = _uid(handler)
        from memory.codex_memory import get_codex_memory_service
        svc = get_codex_memory_service()
        overview = svc.get_overview(uid)
        files = _pages(uid, svc)
        rollouts = overview.get("rollouts") or []
        if rollouts:
            lines = ["# 会话纪要（Rollout Summaries）", ""]
            for r in rollouts:
                lines.append(f"- **[{str(r.get('updated_at') or '')[:10]}]** ({r.get('method', 'rule')}): {r.get('summary_text', '')}")
            files["rollout_summaries.md"] = "\n".join(lines) + "\n"
        data = {
            "ok": True,
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "vault_name": "GreenAgent-Memory",
            "file_count": len(files),
        }
        query = parse_qs(urlsplit(getattr(handler, "path", "")).query)
        if query.get("format") == ["zip"]:
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                for name, content in files.items():
                    archive.writestr(name, content.encode("utf-8"))
            data["zip_base64"] = base64.b64encode(buf.getvalue()).decode("ascii")
        else:
            data["files"] = files
        handler.send_json(data)

    registry.add_route("GET", "/api/memory/overview", memory_overview, auth_required=True, description="Codex 记忆大脑总览")
    registry.add_route("POST", "/api/memory/remember", memory_remember, auth_required=True, description="显式写入长期记忆")
    registry.add_route("POST", "/api/memory/pin", memory_pin, auth_required=True, description="置顶或取消置顶记忆")
    registry.add_route("POST", "/api/memory/correct", memory_correct, auth_required=True, description="纠正长期记忆（双时态覆盖）")
    registry.add_route("POST", "/api/memory/forget", memory_forget, auth_required=True, description="遗忘单条长期记忆")
    registry.add_route("GET", "/api/memory/export-obsidian", memory_export_obsidian, auth_required=True, description="导出标准 Obsidian Vault Markdown 笔记包")
