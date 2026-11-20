"""Authenticated personal excerpt notebook endpoints."""
from urllib.parse import parse_qs, urlparse

from server.errors import APIError
from user_notes import NotesLimitError, get_notes_store


def _owner(handler) -> str:
    # Never honor a body/query user_id, even when called without middleware.
    current = getattr(handler, "current_user", None) or {}
    if not current.get("user_id"):
        raise APIError("UNAUTHORIZED", "请先登录后使用笔记")
    return str(current["user_id"])


def register_notes_routes(registry) -> None:
    def list_notes(handler):
        user_id = _owner(handler)
        query = parse_qs(urlparse(handler.path).query)
        try:
            limit = int(query.get("limit", ["50"])[0])
            offset = int(query.get("offset", ["0"])[0])
        except (ValueError, TypeError):
            raise APIError("BAD_REQUEST", "笔记分页参数无效")
        handler.send_json({"ok": True, **get_notes_store().list(
            user_id, limit=limit, offset=offset,
        )})

    def create_note(handler, data):
        user_id = _owner(handler)
        try:
            note, created = get_notes_store().add(
                user_id, data.get("content"), title=data.get("title", ""),
                conversation_id=data.get("conversation_id") or None,
                message_id=data.get("message_id") or None,
                source_type=data.get("source_type", "selection"),
            )
        except NotesLimitError as error:
            raise APIError("CONFLICT", str(error))
        except (ValueError, TypeError) as error:
            raise APIError("BAD_REQUEST", str(error))
        handler.send_json({"ok": True, "note": note, "created": created})

    def delete_note(handler, data):
        user_id = _owner(handler)
        note_id = data.get("id")
        if not isinstance(note_id, str) or len(note_id) != 32:
            raise APIError("BAD_REQUEST", "笔记标识无效")
        if not get_notes_store().delete(user_id, note_id):
            raise APIError("NOT_FOUND", "笔记不存在")
        handler.send_json({"ok": True, "deleted": True})

    registry.add_route("GET", "/api/notes", list_notes,
                       auth_required=True, description="我的笔记")
    registry.add_route("POST", "/api/notes", create_note,
                       auth_required=True, description="保存笔记")
    # This server's transport implements GET/POST only.
    registry.add_route("POST", "/api/notes/delete", delete_note,
                       auth_required=True, description="删除我的笔记")
