from types import SimpleNamespace
from contextlib import closing
import threading
import time
import pytest
import paths
from user_profile import live_sync
from user_profile.user_profile import UserProfileManager
from user_profile.wiki_store import WikiStore
from user_profile.utility_prefs import UtilityPrefStore
from user_profile.wiki_retrieval import retrieve_wiki_context
from server.routers.utility_prefs import register_utility_prefs_routes
from server.errors import APIError


@pytest.fixture
def stack(tmp_path, monkeypatch):
    db = tmp_path / "profiles.db"
    monkeypatch.setattr(paths, "USER_PROFILES_DB", db)
    monkeypatch.setattr(paths, "DATA_DIR", tmp_path)
    manager = UserProfileManager(db)
    store = WikiStore(tmp_path / "pages", db)
    q = live_sync.WikiOutbox(store)
    monkeypatch.setattr(live_sync, "_worker", q)
    yield manager, store, q
    if q.thread.is_alive():
        q.stopped.set()
        q.wake.set()
        q.thread.join(5)


def test_commit_is_visible_during_slow_projection(stack, monkeypatch):
    manager, store, q = stack
    started, release = threading.Event(), threading.Event()
    original = store.sync_user
    def slow(uid):
        started.set()
        assert release.wait(5)
        return original(uid)
    monkeypatch.setattr(store, "sync_user", slow)
    q.thread.start()
    try:
        manager.update_basic_info("a", {"family_type":"3"})
        assert started.wait(3)
        manager.update_basic_info("a", {"family_type":"5"})
        assert UserProfileManager(q.path).get_profile("a")["basic_info"]["family_type"] == "5"
        assert q.pending("a") and not q.pending("b")
        assert retrieve_wiki_context("a", "家庭人数", store=store)["revision"] == store.current_revision("a")
    finally:
        release.set()
    for _ in range(250):
        if not q.pending("a"):
            break
        time.sleep(.02)
    assert not q.pending("a")
    assert store._state("a")["profile_revision"] == store.current_revision("a")


def test_old_ack_does_not_delete_new_work(stack, monkeypatch):
    manager, store, q = stack
    manager.create_profile("a")
    def raced(owner):
        manager.update_basic_info(owner, {"family_type":"5"})
        return {"ok":True}
    monkeypatch.setattr(store, "sync_user", raced)
    assert q.step() and q.pending("a")
    manager.delete_profile("a")
    assert not q.pending("a")


def test_replay_after_restart_and_rollback(stack, monkeypatch):
    manager, store, q = stack
    manager.create_profile("a")
    with monkeypatch.context() as patch:
        patch.setattr(store, "sync_user", lambda uid: {"ok":False})
        assert q.step() and not q.step()
    with closing(q.connect()) as db:
        assert db.execute("SELECT failures FROM profile_projection_queue").fetchone() == (1,)
        db.execute("UPDATE profile_projection_queue SET due=0")
    new = live_sync.WikiOutbox(store)
    assert new.step() and not new.pending("a")
    manager.update_profile("a", {"statistics":{"total_conversations":12}})
    assert not q.pending("a")
    with pytest.raises(RuntimeError):
        def broken(p):
            p["basic_info"]["family_type"] = "9"
            raise RuntimeError()
        manager.mutate_profile("a", broken)
    assert not new.pending("a")
    assert manager.get_profile("a")["basic_info"].get("family_type") != "9"


def test_live_route_owner_and_minimal_payload(stack):
    manager, store, q = stack
    manager.update_basic_info("a", {"region":"合成地点"})
    prefs = UtilityPrefStore()
    prefs.set("a", "energy", {"cost":1})
    prefs.set("b", "travel", {"time":1})
    routes = {}
    def register(method, path, fn, **kw):
        assert kw["auth_required"]
        routes[method,path] = fn
    register_utility_prefs_routes(SimpleNamespace(add_route=register))
    get = routes["GET","/api/live-state"]
    h = SimpleNamespace(current_user={}, path="/api/live-state?user_id=b", send_json=lambda x: setattr(h,"result",x))
    with pytest.raises(APIError):
        get(h)
    h.current_user = {"user_id":"a"}
    get(h)
    assert h.result["projecting"] and h.result["profile"]
    assert set(h.result["preferences"]) == {"energy"}
    assert "合成地点" not in str(h.result)
    assert h.result["preferences"]["energy"]["weights"]["cost"] == 1


def test_conflicting_save_preserves_newer_data(stack):
    from user_profile.utility_prefs import PreferenceConflict
    a, b = UtilityPrefStore(), UtilityPrefStore()
    _, v = a.commit("a", "travel", {"cost":1}, None)
    assert b.snapshot("a", "travel")[1] == v
    _, v2 = b.commit("a", "travel", {"carbon":1}, v)
    assert v2 > v
    with pytest.raises(PreferenceConflict):
        a.commit("a", "travel", {"time":1}, v)
    assert b.get("a", "travel")["carbon"] == 1
    assert b.snapshot("b", "travel") == (None, None)
