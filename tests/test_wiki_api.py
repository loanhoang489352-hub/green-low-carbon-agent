"""Account-only Wiki routes, real storage CAS and public route selection."""
import json
from types import SimpleNamespace

import pytest

from db.connection import close_all
from server.errors import APIError
from server.router import RouterRegistry
from server.routers.profile import register_profile_routes
from server.routers.wiki import register_wiki_routes
from user_profile.user_profile import UserProfileManager
from user_profile.wiki_store import WikiStore, profile_revision


class Handler:
    def __init__(self, manager, uid="alice"):
        self.current_user = {"user_id": uid} if uid else {}
        self.agent = SimpleNamespace(profile_manager=manager)
        self.path = ""
        self.output = None

    def send_json(self, payload, status=200):
        self.output = payload
        self.status = status


@pytest.fixture
def api(tmp_path, monkeypatch):
    manager = UserProfileManager(tmp_path / "user_profiles.db")
    for uid in ("alice", "bob"):
        manager.create_profile(uid)
    store = WikiStore(tmp_path / "profile-wiki", manager.db_path)
    store.sync_user("alice")
    store.sync_user("bob")
    monkeypatch.setattr("user_profile.wiki_store.get_wiki_store", lambda: store)
    registry = RouterRegistry()
    register_wiki_routes(registry)
    register_profile_routes(registry)
    yield registry, manager, store
    close_all()


def invoke(api, suffix, data=None, *, uid="alice", method=None):
    registry, manager, _ = api
    method = method or ("POST" if data is not None else "GET")
    path = "/api/profile/wiki" + suffix
    route = registry.find(method, path)
    assert route and route.auth_required
    handler = Handler(manager, uid)
    handler.path = path
    route.handler(handler, data) if method == "POST" else route.handler(handler)
    return handler.output


@pytest.mark.parametrize("suffix,data", [
    ("/status", None), ("/pages", None), ("/page", {"page_id": "domains.basic"}),
    ("/search", {"query": "家庭"}), ("/sync", {}), ("/proposals", None),
    ("/proposals", {}), ("/proposals/apply", {}), ("/proposals/reject", {}),
    ("/note", {}),
])
def test_every_route_rejects_anonymous_even_without_auth_middleware(api, suffix, data):
    with pytest.raises(APIError) as caught:
        invoke(api, suffix, data, uid=None)
    assert caught.value.status == 401


def test_actual_registration_places_exact_routes_before_profile_prefix():
    from server.routers import register_all_routes
    registry = RouterRegistry()
    register_all_routes(registry)
    for path in ("/api/profile/wiki/status", "/api/profile/wiki/pages", "/api/profile/wiki/proposals"):
        assert registry.find("GET", path).path == path
    assert registry.find("GET", "/api/profile/alice").path == "^/api/profile/"


def test_public_gateway_allows_only_auth_protected_wiki_routes(monkeypatch):
    from server.app import _public_gateway_blocks
    monkeypatch.setenv("PUBLIC_GATEWAY", "true")
    for method, suffix in (("GET", "/status"), ("POST", "/proposals/apply"), ("POST", "/sync")):
        assert not _public_gateway_blocks(method, "/api/profile/wiki" + suffix)


def test_status_schema_and_pages_do_not_expose_absolute_server_paths(api):
    result = invoke(api, "/status")
    assert result["enabled"] and len(result["profile_revision"]) == 64
    field = next(item for item in result["editable_fields"] if item["name"] == "home_energy.family_size")
    assert field["type"] == "number" and field["nullable"]
    encoded = json.dumps(result)
    assert str(api[2].root) not in encoded and str(api[1].db_path) not in encoded
    assert len(invoke(api, "/pages")["pages"]) >= 8


def test_create_apply_and_scope_use_token_owner_despite_forged_body_id(api):
    _, manager, _ = api
    before_bob = profile_revision(manager.get_profile("bob", refresh=True))
    result = invoke(api, "/proposals", {"user_id": "bob",
        "base_revision": profile_revision(manager.get_profile("alice", refresh=True)),
        "changes": {"home_energy.family_size": 4}})
    proposal = result["proposal"]
    assert proposal["before"]["home_energy.family_size"] is None
    assert invoke(api, "/proposals", uid="bob")["proposals"] == []
    with pytest.raises(APIError) as caught:
        invoke(api, "/proposals/apply", {"id": proposal["id"], "user_id": "alice"}, uid="bob")
    assert caught.value.status == 404
    applied = invoke(api, "/proposals/apply", {"id": proposal["id"], "user_id": "bob"})
    assert applied["proposal"]["status"] == "applied"
    assert manager.get_profile("alice", refresh=True)["behavior_profile"]["home_energy_usage"]["family_size"] == 4
    assert profile_revision(manager.get_profile("bob", refresh=True)) == before_bob


@pytest.mark.parametrize("page_id", ["../../accounts.db", "/absolute", "users/bob/index", "manual.notes/../secret"])
def test_page_identifier_never_accepts_file_paths(api, page_id):
    with pytest.raises(APIError) as caught:
        invoke(api, "/page", {"page_id": page_id, "user_id": "bob"})
    assert caught.value.status == 404


def test_note_hash_guards_obsidian_edit_and_uses_owner(api):
    store = api[2]
    original = invoke(api, "/page", {"page_id": "manual.notes"})["page"]
    saved = invoke(api, "/note", {"content": "我希望优先做免费的改善。", "base_hash": original["content_hash"], "user_id": "bob"})
    assert saved["page"]["kind"] == "user_note"
    assert "免费的改善" in store.read_page("alice", "manual.notes")["content"]
    assert "免费的改善" not in store.read_page("bob", "manual.notes")["content"]
    path = store.manual_path("alice", "notes")
    path.write_text("# 用户修改\n\n本地手写新内容。", encoding="utf-8")
    with pytest.raises(APIError) as caught:
        invoke(api, "/note", {"content": "过时网页覆盖", "base_hash": saved["page"]["content_hash"]})
    assert caught.value.status == 409
    assert "本地手写新内容" in path.read_text(encoding="utf-8")


def test_apply_stale_revision_returns_structured_conflict(api):
    manager = api[1]
    result = invoke(api, "/proposals", {
        "base_revision": profile_revision(manager.get_profile("alice", refresh=True)),
        "changes": {"preferences.response_length": "long"}})
    manager.update_profile("alice", {"preferences": {"response_length": "short"}})
    with pytest.raises(APIError) as caught:
        invoke(api, "/proposals/apply", {"id": result["proposal"]["id"]})
    assert caught.value.status == 409
    assert caught.value.to_dict()["error"]["current_revision"] == profile_revision(manager.get_profile("alice", refresh=True))
    assert manager.get_profile("alice")["preferences"]["response_length"] == "short"
