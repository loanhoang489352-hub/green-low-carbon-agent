"""Real SQLite/Markdown store integration with retrieval and guarded summaries."""
from copy import deepcopy
import json
import sqlite3
from types import SimpleNamespace

from user_profile.wiki_store import WikiStore, profile_revision
from user_profile.wiki_retrieval import retrieve_wiki_context, search_wiki_pages
from user_profile.wiki_synthesis import WikiSynthesisWorker, synthesis_status


def profile(uid, flow):
    usage = {"family_size": 3, "shower_flow_lpm": flow, "uses_gas": False,
             "monthly_gas_bill": 0, "appliances": ["fridge"],
             "_intake": {"shower_minutes": {"status": "unknown"}}}
    usage["_evidence"] = {key: {"value": deepcopy(value), "source": "user_form"}
                          for key, value in usage.items() if not key.startswith("_")}
    return {"user_id": uid, "behavior_profile": {"home_energy_usage": usage}}


def build_store(tmp_path):
    db = tmp_path / "profiles.db"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE user_profiles(user_id TEXT PRIMARY KEY,profile_data TEXT)")
        for uid, flow in (("alice", 8), ("bob", 99)):
            conn.execute("INSERT INTO user_profiles VALUES(?,?)", (uid, json.dumps(profile(uid, flow))))
    store = WikiStore(tmp_path / "wiki", db, tmp_path / "index.db")
    store.sync_user("alice")
    store.sync_user("bob")
    return store, db


def test_external_note_edit_and_latest_database_fact_recall(tmp_path):
    store, db = build_store(tmp_path)
    stale = profile("alice", 8)
    first = retrieve_wiki_context("alice", "花洒流量", stale, store=store)
    first_home = next(p for p in first["sources"] if p["page_id"] == "domain.home_energy")
    assert "**shower_flow_lpm**：8（" in first_home["excerpt"]
    # Hashes may legitimately contain '99'; compare the factual field instead.
    assert not any("**shower_flow_lpm**：99（" in p["excerpt"] for p in first["sources"])
    store.manual_path("alice", "notes").write_text("我喜欢周末骑行，通勤优先地铁。", encoding="utf-8")
    notes = retrieve_wiki_context("alice", "周末骑行", store=store)
    assert notes["fingerprint"] != first["fingerprint"]
    assert any(p["kind"] == "user_note" for p in notes["sources"])
    latest = profile("alice", 6)
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE user_profiles SET profile_data=? WHERE user_id='alice'", (json.dumps(latest),))
    recalled = retrieve_wiki_context("alice", "花洒流量", stale, store=store)
    assert recalled["revision"] == profile_revision(latest)
    home = next(p for p in recalled["sources"] if p["page_id"] == "domain.home_energy")
    assert "**shower_flow_lpm**：6（" in home["excerpt"]
    assert not any("**shower_flow_lpm**：99（" in p["excerpt"] for p in recalled["sources"])


def test_guarded_model_result_indexed_and_obsolete_result_not_recalled(tmp_path):
    store, db = build_store(tmp_path)
    facts = store.synthesis_facts("alice", "home_energy")
    class Client:
        model = "real-provider-test-double"
        def chat(self, **kwargs):
            payload = json.loads(kwargs["messages"][1]["content"])
            assert all(f["id"].startswith("fact:home_energy.") for f in payload["facts"])
            assert not any("notes" in f["id"] for f in payload["facts"])
            output = {"sentences": [{"text": "家庭已有冰箱，可围绕已确认的设备安排节能建议。",
                "citations": ["fact:home_energy.appliances"]}]}
            return SimpleNamespace(content=json.dumps(output, ensure_ascii=False), model=self.model, error=None)
    worker = WikiSynthesisWorker(client_factory=lambda uid: Client())
    revision = store.current_revision("alice")
    worker.enqueue(store, "alice", revision, "home_energy", facts)
    assert worker.drain(3)
    assert synthesis_status(store, "alice")[0]["status"] == "success"
    page = store.read_page("alice", "summary.home_energy")
    assert page["profile_revision"] == revision and "冰箱" in page["content"]
    assert any(p["kind"] == "llm_summary" for p in search_wiki_pages(store, "alice", "冰箱"))
    updated = profile("alice", 5)
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE user_profiles SET profile_data=? WHERE user_id='alice'", (json.dumps(updated),))
    store.sync_user("alice")
    assert all(p["kind"] != "llm_summary" for p in search_wiki_pages(store, "alice", "冰箱"))
