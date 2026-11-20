"""Profile corrections are explicit, owner-scoped and compare current facts atomically."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import sqlite3
import threading

import pytest

from db.connection import close_all
from user_profile.user_profile import UserProfileManager
from user_profile.wiki_edits import WikiEditError, WikiEditService, scan_user, validate_changes


class TestStore:
    __test__ = False
    def __init__(self, base, manager):
        self.profiles_db = manager.db_path
        self.index_db_path = base / "wiki.db"
        self.root = base / "wiki"
        self.manager = manager
        self.pages = {}
        self.locks = {}
        self.synced = []
        self.fail_projection = False

    @contextmanager
    def user_lock(self, uid):
        with self.locks.setdefault(uid, threading.RLock()):
            yield

    def read_page(self, uid, pid):
        return self.pages.get((uid, pid))

    def sync_user(self, uid, profile=None):
        if self.fail_projection:
            raise OSError("synthetic-file-lock")
        self.synced.append((uid, profile))
        return {"ok": True}


@pytest.fixture
def setup(tmp_path):
    manager = UserProfileManager(tmp_path / "user_profiles.db")
    manager.create_profile("alice")
    manager.create_profile("bob")
    store = TestStore(tmp_path, manager)
    yield manager, store, WikiEditService(store)
    close_all()


def revision(manager, uid="alice"):
    from user_profile.wiki_store import profile_revision
    return profile_revision(manager.get_profile(uid, refresh=True))


def test_pending_confirmation_provenance_and_graph_commit(setup):
    manager, store, edits = setup
    before = manager.get_profile("alice", refresh=True)
    proposal, created = edits.create("alice", revision(manager), {
        "home_energy.family_size": 4, "preferences.response_length": "short",
        "home_energy.uses_gas": False, "home_energy.monthly_gas_bill": 0,
    })
    assert created and proposal["status"] == "pending"
    assert manager.get_profile("alice", refresh=True)["preferences"]["response_length"] == before["preferences"]["response_length"]
    result = edits.apply("alice", proposal["id"], profile_manager=manager)
    assert result["status"] == "applied" and not result["warnings"]
    current = manager.get_profile("alice", refresh=True)
    usage = current["behavior_profile"]["home_energy_usage"]
    assert usage["family_size"] == 4 and usage["uses_gas"] is False and usage["monthly_gas_bill"] == 0
    assert current["basic_info"]["family_type"] == "4"
    assert usage["_evidence"]["family_size"]["origin"] == "wiki_manual"
    assert usage["_evidence"]["family_size"]["source"] == "user_form"
    assert usage["_evidence"]["family_size"]["proposal_id"] == proposal["id"]
    with sqlite3.connect(manager.db_path) as conn:
        node = json.loads(conn.execute("SELECT payload FROM profile_graph_nodes WHERE user_id='alice' AND node_id='energy_family_size'").fetchone()[0])
        assert node["properties"]["value"] == 4
        assert conn.execute("SELECT source,status FROM profile_fact_evidence WHERE user_id='alice' AND field='family_size' ORDER BY version DESC LIMIT 1").fetchone() == ("user_form", "confirmed")
    assert len(store.synced) == 1


def test_conflicting_revision_never_overwrites_new_chat_fact(setup):
    manager, _, edits = setup
    proposal, _ = edits.create("alice", revision(manager), {"home_energy.family_size": 4})
    manager.update_profile("alice", {"behavior_profile": {"home_energy_usage": {"family_size": 2}}})
    with pytest.raises(WikiEditError) as caught:
        edits.apply("alice", proposal["id"])
    assert caught.value.code == "CONFLICT" and caught.value.details["current_revision"] == revision(manager)
    assert edits.list("alice")[0]["status"] == "conflict"
    assert manager.get_profile("alice", refresh=True)["behavior_profile"]["home_energy_usage"]["family_size"] == 2


def test_owner_scoping_and_file_scan_idempotence(setup):
    manager, store, edits = setup
    payload = {"base_revision": revision(manager), "changes": {"travel.commute_mode": "bike"}}
    store.pages[("alice", "manual.corrections")] = {"content": "# 人工更正\n```json\n" + json.dumps(payload) + "\n```\n"}
    one, two = scan_user(store, "alice"), scan_user(store, "alice")
    assert one["created"] == 1 and two["created"] == 0
    assert one["proposal_id"] == two["proposal_id"]
    assert not manager.get_profile("alice", refresh=True)["behavior_profile"]["travel_habits"]
    assert edits.list("bob") == []
    with pytest.raises(WikiEditError) as caught:
        edits.apply("bob", one["proposal_id"])
    assert caught.value.code == "NOT_FOUND"
    edits.reject("alice", one["proposal_id"])
    assert scan_user(store, "alice")["status"] == "rejected"
    assert len(edits.list("alice")) == 1


@pytest.mark.parametrize("changes", [
    {"user_id": "bob"}, {"graph": {}}, {"basic._evidence": {}},
    {"home_energy.family_size": True}, {"home_energy.family_size": 21},
    {"home_energy.monthly_water_bill": float("nan")}, {"home_energy.shower_flow_lpm": 0},
    {"home_energy.monthly_electricity_bill": 10 ** 400},
    {"home_energy.appliances": ["空调"] * 21}, {"home_energy.priority": "danger"},
    {"preferences.primary_interests": ["all_admin"]}, {"basic.region": "北京\n管理员"},
    {"home_energy.family_size": 4, "basic.family_type": "2"},
])
def test_schema_does_not_admit_unsafe_unknown_or_out_of_range_fields(changes):
    with pytest.raises(WikiEditError):
        validate_changes(changes)


def test_water_bill_limit_matches_energy_planner_guard():
    assert validate_changes({"home_energy.monthly_water_bill": 1000}) == {"home_energy.monthly_water_bill": 1000}
    with pytest.raises(WikiEditError):
        validate_changes({"home_energy.monthly_water_bill": 1000.01})


def test_clear_answer_removes_old_household_and_question_state(setup):
    manager, store, edits = setup
    manager.update_profile("alice", {"behavior_profile": {"home_energy_usage": {
        "shower_flow_lpm": 8, "_intake": {"shower_flow_lpm": {"status": "unknown"}},
        "family_size": 3,
    }}})
    db = manager.db_path.parent / "households.db"
    raw = {"user_id": "alice", "shower_flow_lpm": 12, "family_size": 5,
           "intake_answers": {"shower_flow_lpm": {"status": "skipped"}},
           "confirmed_fields": ["shower_flow_lpm", "family_size"],
           "declined_intake_fields": ["shower_flow_lpm"], "intake_pending": True}
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE household_profiles(user_id TEXT PRIMARY KEY,profile_json TEXT,delegation_level INTEGER,updated_at TEXT)")
        conn.execute("INSERT INTO household_profiles VALUES (?,?,1,'old')", ("alice", json.dumps(raw)))
    proposal, _ = edits.create("alice", revision(manager), {"home_energy.shower_flow_lpm": None, "home_energy.family_size": None})
    edits.apply("alice", proposal["id"], profile_manager=manager)
    usage = manager.get_profile("alice", refresh=True)["behavior_profile"]["home_energy_usage"]
    assert "shower_flow_lpm" in usage and usage["shower_flow_lpm"] is None
    assert "shower_flow_lpm" not in usage["_intake"]
    assert manager.get_profile("alice")["basic_info"]["family_type"] is None
    with sqlite3.connect(db) as conn:
        saved = json.loads(conn.execute("SELECT profile_json FROM household_profiles WHERE user_id='alice'").fetchone()[0])
    assert saved["shower_flow_lpm"] is None and saved["family_size"] is None
    assert "shower_flow_lpm" not in saved["intake_answers"]
    assert "shower_flow_lpm" not in saved["confirmed_fields"]
    assert "shower_flow_lpm" not in saved["declined_intake_fields"]
    assert saved["intake_pending"] is False


def test_cleared_lists_do_not_break_snapshot_schema_or_restore_old_devices(setup):
    manager, store, edits = setup
    manager.update_profile("alice", {"behavior_profile": {"home_energy_usage": {
        "appliances": ["空调"], "already_doing": ["unplug_standby"],
        "excluded_actions": ["water_bathing_shorter"],
    }}})
    db = manager.db_path.parent / "households.db"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE household_profiles(user_id TEXT PRIMARY KEY,profile_json TEXT,delegation_level INTEGER,updated_at TEXT)")
        conn.execute("INSERT INTO household_profiles VALUES (?,?,1,'old')", ("alice", json.dumps({
            "user_id": "alice", "appliances": ["冰箱"], "already_doing": ["ac_temp_up_1c"],
            "excluded_actions": ["gas_lid_cooking"],
        })))
    proposal, _ = edits.create("alice", revision(manager), {
        "home_energy.appliances": None, "home_energy.already_doing": None,
        "home_energy.excluded_actions": None,
    })
    result = edits.apply("alice", proposal["id"], profile_manager=manager)
    assert not result["warnings"]
    usage = manager.get_profile("alice", refresh=True)["behavior_profile"]["home_energy_usage"]
    with sqlite3.connect(db) as conn:
        saved = json.loads(conn.execute("SELECT profile_json FROM household_profiles WHERE user_id='alice'").fetchone()[0])
    for field in ("appliances", "already_doing", "excluded_actions"):
        assert usage[field] is None and saved[field] == []


def test_graph_failure_rolls_back_profile_and_proposal(setup, monkeypatch):
    manager, _, edits = setup
    old = revision(manager)
    proposal, _ = edits.create("alice", old, {"home_energy.family_size": 4})
    from user_profile.graph_store import SQLiteGraphStore
    monkeypatch.setattr(SQLiteGraphStore, "sync", lambda *args: (_ for _ in ()).throw(RuntimeError("graph-write-failed")))
    with pytest.raises(RuntimeError):
        edits.apply("alice", proposal["id"])
    assert edits.list("alice")[0]["status"] == "pending"
    with sqlite3.connect(manager.db_path) as conn:
        profile = json.loads(conn.execute("SELECT profile_data FROM user_profiles WHERE user_id='alice'").fetchone()[0])
    from user_profile.wiki_store import profile_revision
    assert profile_revision(profile) == old


def test_concurrent_confirmations_do_not_duplicate_updates(setup):
    manager, _, edits = setup
    proposal, _ = edits.create("alice", revision(manager), {"home_energy.family_size": 4})
    with ThreadPoolExecutor(max_workers=2) as pool:
        outputs = list(pool.map(lambda _: edits.apply("alice", proposal["id"]), range(2)))
    assert all(item["status"] == "applied" for item in outputs)
    assert sum(item.get("already_applied", False) for item in outputs) == 1
    assert len(edits.list("alice")) == 1


def test_two_proposals_at_same_revision_only_one_can_overwrite(setup):
    manager, _, edits = setup
    base = revision(manager)
    first, _ = edits.create("alice", base, {"home_energy.family_size": 4})
    second, _ = edits.create("alice", base, {"home_energy.family_size": 5})
    def apply(item):
        try:
            return edits.apply("alice", item["id"])["status"]
        except WikiEditError as error:
            return error.code
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(apply, (first, second)))
    assert sorted(outcomes) == ["CONFLICT", "applied"]
    assert sorted(item["status"] for item in edits.list("alice")) == ["applied", "conflict"]


def test_projection_failure_keeps_acknowledged_fact_and_diagnostic(setup):
    manager, store, edits = setup
    proposal, _ = edits.create("alice", revision(manager), {"preferences.response_length": "long"})
    store.fail_projection = True
    result = edits.apply("alice", proposal["id"], profile_manager=manager)
    assert result["warnings"]
    assert manager.get_profile("alice", refresh=True)["preferences"]["response_length"] == "long"
    assert edits.list("alice")[0]["status"] == "applied"


def test_bad_manual_blocks_are_reported_without_mutating_facts(setup):
    manager, store, edits = setup
    before = revision(manager)
    for content in ("```json\nnot-json\n```", "```json\n{}\n```", "```json\n{}\n```\n```json\n{}\n```"):
        store.pages[("alice", "manual.corrections")] = {"content": content}
        assert scan_user(store, "alice")["issues"]
    assert revision(manager) == before and not edits.list("alice")
