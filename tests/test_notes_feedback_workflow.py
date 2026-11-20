"""Personal notes + feedback regression at the real public dispatch boundary."""
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
import sys
from types import SimpleNamespace

import pytest

from server import app
from server.router import RouterRegistry
from server.routers.feedback import register_feedback_routes
from server.routers.notes import register_notes_routes
from user_notes import NotesStore, NotesLimitError


class Handler(app.RoutedRequestHandler):
    def send_json(self, data, status=200):
        self.response, self.status = data, status


@pytest.fixture
def gateway(tmp_path, monkeypatch):
    import feedback.feedback_manager as feedback
    from server.routers import notes
    from server.middleware import audit
    from observability import metrics

    store = NotesStore(tmp_path / "notes.db")
    monkeypatch.setattr(notes, "get_notes_store", lambda: store)
    monkeypatch.setattr(feedback, "DB_PATH", str(tmp_path / "feedback.db"))
    monkeypatch.setattr(feedback.FeedbackManager, "_initialized", False)
    manager = feedback.FeedbackManager()
    monkeypatch.setattr(manager, "_publish_feedback_event", lambda *args: None)
    monkeypatch.setitem(sys.modules, "main", SimpleNamespace(get_feedback_manager=lambda: manager))
    registry = RouterRegistry()
    register_notes_routes(registry)
    register_feedback_routes(registry)
    monkeypatch.setattr(app, "get_registry", lambda: registry)
    monkeypatch.setenv("PUBLIC_GATEWAY", "true")
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "false")
    monkeypatch.setattr(app, "_is_audit_endpoint", lambda *args: False)
    monkeypatch.setattr(audit, "record_audit", lambda **kwargs: None)
    monkeypatch.setattr(metrics, "get_metrics_collector", lambda: SimpleNamespace(
        record_endpoint_latency=lambda *args: None))

    def verify(headers, data=None):
        token = headers.get("Authorization", "").removeprefix("Bearer ")
        return {"user_id": token, "account_id": "account-" + token} if token in {"alice", "bob"} else None
    monkeypatch.setattr(Handler, "_auth_account_mgr", SimpleNamespace(verify_token=verify), raising=False)

    def request(method, path, data=None, token="alice"):
        handler = Handler.__new__(Handler)
        body = json.dumps(data or {}).encode()
        handler.path = path
        handler.headers = {"Content-Length": str(len(body))}
        if token:
            handler.headers["Authorization"] = "Bearer " + token
        handler.rfile, handler.wfile = BytesIO(body), BytesIO()
        handler.client_address = ("127.0.0.1", 12345)
        handler.response, handler.status = None, None
        handler._dispatch(method)
        return handler.status, handler.response
    return request, store


@pytest.mark.parametrize("method,path,data", [
    ("GET", "/api/notes", None),
    ("POST", "/api/notes", {"content": "saved"}),
    ("POST", "/api/notes/delete", {"id": "a" * 32}),
    ("POST", "/api/feedback/status", {"message_id": "m1"}),
    ("POST", "/api/feedback", {"message_id": "m1", "type": "like"}),
])
def test_notes_and_feedback_require_auth(gateway, method, path, data):
    request, _ = gateway
    status, response = request(method, path, data, token=None)
    assert status == 401
    assert response["error"]["code"] == "UNAUTHORIZED"


def test_notes_save_list_delete_are_owned_and_survive_reopen(gateway):
    request, store = gateway
    text = "带上水杯\n<script>alert('x')</script>"
    status, saved = request("POST", "/api/notes", {
        "content": text, "source_type": "selection", "conversation_id": "conv-a",
        "message_id": "message-1", "user_id": "bob",
    })
    assert status == 200 and saved["created"]
    note = saved["note"]
    assert note["content"] == text  # Plain text: no markup processing in backend.
    assert note["conversation_id"] == "conv-a"
    assert "user_id" not in note and "content_hash" not in note
    assert NotesStore(store.db_path).list("alice")["notes"] == [note]
    assert request("GET", "/api/notes?user_id=alice", token="bob")[1]["notes"] == []
    status, error = request("POST", "/api/notes/delete", {"id": note["id"], "user_id": "alice"}, token="bob")
    assert status == 404
    assert request("GET", "/api/notes?limit=1000", token="alice")[1]["limit"] == 100
    assert request("POST", "/api/notes/delete", {"id": note["id"]}) == (200, {"ok": True, "deleted": True})
    assert request("GET", "/api/notes")[1]["total"] == 0


@pytest.mark.parametrize("data", [
    {"content": ""}, {"content": " "}, {"content": ["bad"]},
    {"content": "x" * 12001}, {"content": "ok", "title": "x" * 121},
    {"content": "ok", "source_type": "html"},
    {"content": "ok", "conversation_id": "bad\nsource"},
])
def test_invalid_notes_are_rejected_without_writes(gateway, data):
    request, _ = gateway
    assert request("POST", "/api/notes", data)[0] == 400
    assert request("GET", "/api/notes")[1]["total"] == 0


def test_concurrent_duplicate_save_and_quota_are_atomic(tmp_path, monkeypatch):
    import user_notes
    store = NotesStore(tmp_path / "notes.db")
    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(lambda _: store.add("alice", "同一段摘录", message_id="m1"), range(16)))
    assert sum(created for _, created in results) == 1
    assert len({note["id"] for note, _ in results}) == 1
    monkeypatch.setattr(user_notes, "MAX_NOTES_PER_USER", 1)
    assert not store.add("alice", "同一段摘录", message_id="m1")[1]
    with pytest.raises(NotesLimitError):
        store.add("alice", "第二条")
    assert store.add("bob", "第二条")[1]


def test_feedback_changes_and_comment_updates_are_visible_and_private(gateway):
    request, _ = gateway
    payload = {"message_id": "m1", "conversation_id": "conv-a", "user_id": "bob"}
    status, result = request("POST", "/api/feedback", {**payload, "type": "like"})
    assert status == 200 and result["user_status"]["liked"]
    # Public service permits own status, while retaining the block on all-user comments.
    assert request("POST", "/api/feedback/message", payload)[0] == 404
    status, own = request("POST", "/api/feedback/status", payload)
    assert status == 200 and own["user_status"]["liked"]
    assert set(own) == {"message_id", "user_status"}
    assert not request("POST", "/api/feedback/status", payload, token="bob")[1]["user_status"]["liked"]
    status, result = request("POST", "/api/feedback", {**payload, "type": "dislike"})
    assert status == 200
    assert result["user_status"] == {"liked": False, "disliked": True, "commented": False}
    for comment in ("first", "updated"):
        assert request("POST", "/api/feedback", {**payload, "type": "comment", "comment": comment})[0] == 200
    status, result = request("POST", "/api/feedback", {**payload, "type": "remove_dislike"})
    assert status == 200
    assert result["user_status"] == {"liked": False, "disliked": False, "commented": True}
    history = request("POST", "/api/feedback/history")[1]["history"]
    assert len(history) == 1 and history[0]["comment"] == "updated"


def test_feedback_large_or_invalid_payload_is_rejected(gateway):
    request, _ = gateway
    for payload in ({"message_id": [], "type": "like"},
                    {"message_id": "m1", "type": "other"},
                    {"message_id": "m1", "type": "comment", "comment": "x" * 4001}):
        assert request("POST", "/api/feedback", payload)[0] == 400
