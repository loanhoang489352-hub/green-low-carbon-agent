import json
from pathlib import Path
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest

from user_profile.wiki_store import (
    DOMAINS, WikiStore, WikiConflictError, profile_revision, user_alias,
)


@pytest.fixture
def store(tmp_path):
    db = tmp_path / "profiles.db"
    with closing(sqlite3.connect(db)) as conn:
        conn.execute("CREATE TABLE user_profiles(user_id TEXT PRIMARY KEY,profile_data TEXT,updated_at TEXT)")
    return WikiStore(tmp_path / "vault", db, tmp_path / "wiki.db")


def put(store, uid, profile):
    profile = {"user_id": uid, **profile}
    with closing(sqlite3.connect(store.profiles_db)) as conn:
        conn.execute("INSERT OR REPLACE INTO user_profiles VALUES(?,?,?)", (uid, json.dumps(profile, ensure_ascii=False), "now"))
        conn.commit()
    return profile


def example(family=3):
    return {"basic_info": {"region": "北京"}, "statistics": {"total_messages": 2},
            "behavior_profile": {"home_energy_usage": {"family_size": family, "uses_gas": False,
                "monthly_gas_bill": 0, "shower_flow_lpm": 8,
                "_evidence": {"family_size": {"source": "chat_explicit", "value": family, "confirmed_at": "yesterday"}},
                "_intake": {"shower_flow_lpm": {"status": "unknown", "updated_at": "yesterday"}}}},
            "preferences": {"response_length": "short", "_evidence": {"response_length": {"source": "user_form", "value": "short"}}}}


def test_stable_revision_cares_about_values_and_trust_but_not_chat_statistics():
    a, b = example(), example()
    b.update({"updated_at": "tomorrow", "last_interaction": "tomorrow"})
    b["statistics"]["total_messages"] = 500
    b["behavior_profile"]["home_energy_usage"]["_evidence"]["family_size"]["confirmed_at"] = "tomorrow"
    b["behavior_profile"]["home_energy_usage"]["_intake"]["shower_flow_lpm"]["updated_at"] = "tomorrow"
    assert profile_revision(a) == profile_revision(b)
    b["behavior_profile"]["home_energy_usage"]["family_size"] = 4
    assert profile_revision(a) != profile_revision(b)


def test_revision_tracks_raw_redacted_values_and_explicit_clear_presence():
    a = {"basic_info": {"region": "甲街1号"}}
    b = {"basic_info": {"region": "乙街2号"}}
    assert profile_revision(a) != profile_revision(b)
    assert profile_revision({}) != profile_revision({"behavior_profile": {"home_energy_usage": {"appliances": []}}})
    assert profile_revision({}) != profile_revision({"behavior_profile": {"home_energy_usage": {"shower_flow_lpm": None}}})
    b = example()
    b["behavior_profile"]["home_energy_usage"]["_evidence"]["family_size"]["source"] = "topic_learning"
    assert profile_revision(a) != profile_revision(b)


def test_projection_domains_links_metadata_and_zero_rewrites(store):
    put(store, "alice", example())
    database_before = store.profiles_db.read_bytes()
    first = store.sync_user("alice")
    assert first["ok"] and first["changed"] == 10
    pages = store.list_pages("alice")
    assert {"domain." + d for d in DOMAINS}.issubset({p["page_id"] for p in pages})
    assert all(p["content_hash"] and p["updated_at"] for p in pages)
    assert store.lint("alice")["issues"] == []
    timestamps = {p: p.stat().st_mtime_ns for p in store.root.rglob("*.md")}
    assert store.sync_user("alice")["changed"] == 0
    assert timestamps == {p: p.stat().st_mtime_ns for p in store.root.rglob("*.md")}
    assert store.profiles_db.read_bytes() == database_before
    assert (store.root / "SCHEMA.md").exists() and (store.root / "index.md").exists()
    home = store.read_page("alice", "domain.home_energy")
    by_field = {f["field"]: f for f in home["facts"]}
    assert by_field["family_size"]["status"] == "confirmed"
    assert by_field["uses_gas"]["value"] is False
    assert by_field["monthly_gas_bill"]["value"] == 0
    assert by_field["intake_shower_flow_lpm"]["value"] == "unknown"
    assert by_field["shower_flow_lpm"]["status"] == "unconfirmed"


def test_accounts_are_isolated_and_only_fixed_page_ids_are_accepted(store):
    put(store, "../private-alice", example())
    put(store, "bob", example(4))
    store.sync_user("../private-alice")
    store.sync_user("bob")
    assert "private-alice" not in "\n".join(p.read_text(encoding="utf-8") for p in store.root.rglob("*.md"))
    assert user_alias("../private-alice") != user_alias("bob")
    for page_id in ("../bob", "manual/notes", "../../private.txt", "domain.unknown", "C:/private"):
        assert store.read_page("bob", page_id) is None
        with pytest.raises(ValueError):
            store.page_path("bob", page_id)
    assert store.read_page("../private-alice", "domain.home_energy")["facts"] != store.read_page("bob", "domain.home_energy")["facts"]


def test_raw_messages_address_and_credentials_not_projected(store):
    profile = example()
    profile["basic_info"].update({"address": "private-address", "phone": "13800001234", "region": "北京海淀路9号301室"})
    profile["api_key"] = "super-private-secret"
    profile["raw_chat"] = "secret-message"
    profile["behavior_profile"]["travel_habits"] = {"origin": "private-origin", "gps": [116.567890, 39.987654]}
    profile["behavior_profile"]["home_energy_usage"]["_evidence"]["family_size"]["evidence"] = "secret-message"
    put(store, "alice", profile)
    store.sync_user("alice")
    text = "\n".join(p.read_text(encoding="utf-8") for p in store.root.rglob("*.md"))
    for private in ("private-address", "13800001234", "super-private-secret", "secret-message", "private-origin", "116.567890", "海淀路9号301室"):
        assert private not in text


def test_dirty_allowed_field_types_do_not_export_coordinates_or_phone(store):
    profile = example()
    profile["basic_info"]["region"] = [116.456789, 39.876543]
    profile["basic_info"]["occupation"] = 13800001234
    profile["behavior_profile"]["home_energy_usage"]["appliances"] = [116.456789, 39.876543]
    profile["behavior_profile"]["home_energy_usage"]["monthly_water_bill"] = 13800001234
    put(store, "alice", profile)
    store.sync_user("alice")
    all_facts = [fact for domain in DOMAINS for fact in store.synthesis_facts("alice", domain)]
    assert not {"region", "occupation", "appliances", "monthly_water_bill"}.intersection(fact["field"] for fact in all_facts)
    text = "\n".join(p.read_text(encoding="utf-8") for p in store.root.rglob("*.md"))
    assert "116.456789" not in text and "39.876543" not in text and "13800001234" not in text


def test_manual_notes_preserved_and_content_hash_cas(store):
    put(store, "alice", example())
    store.sync_user("alice")
    page = store.read_note("alice")
    first = store.save_note("alice", "我周末才有时间安排大任务。", page["content_hash"])
    with pytest.raises(WikiConflictError):
        store.save_note("alice", "stale edit", page["content_hash"])
    path = store.manual_path("alice", "notes")
    original = path.read_text(encoding="utf-8")
    put(store, "alice", example(4))
    store.sync_user("alice")
    assert path.read_text(encoding="utf-8") == original
    assert store.read_note("alice")["content_hash"] == first["content_hash"]
    # Edits made in Obsidian are indexed without changing the physical file.
    path.write_text("# 我手写的内容\n周末优先", encoding="utf-8")
    assert store.read_note("alice")["content"] == "# 我手写的内容\n周末优先"
    assert path.read_text(encoding="utf-8") == "# 我手写的内容\n周末优先"


def test_concurrent_note_writes_admit_only_one_base_hash(store):
    put(store, "alice", example())
    store.sync_user("alice")
    base = store.read_note("alice")["content_hash"]
    def write(i):
        try:
            store.save_note("alice", "edit " + str(i), base)
            return True
        except WikiConflictError:
            return False
    with ThreadPoolExecutor(max_workers=8) as executor:
        assert sum(executor.map(write, range(20))) == 1


def test_summary_citations_stale_completion_and_unrelated_domain_rebase(store):
    profile = put(store, "alice", example())
    store.sync_user("alice")
    revision = profile_revision(profile)
    assert store.update_summary("alice", "preferences", "用户喜欢简短回答。", revision, ["fact:preferences.response_length"])
    assert store.update_summary("alice", "home_energy", "三人家庭。", revision, ["fact:home_energy.family_size"])
    with pytest.raises(ValueError):
        store.update_summary("alice", "home_energy", "假来源", revision, ["fact:home_energy.password"])
    preference_body = store.read_page("alice", "summary.preferences")["content"]
    new_profile = put(store, "alice", example(4))
    sync = store.sync_user("alice")
    new_revision = profile_revision(new_profile)
    assert sync["changed_domains"] == ["home_energy"]
    assert store.read_page("alice", "summary.preferences")["profile_revision"] == new_revision
    assert store.read_page("alice", "summary.preferences")["content"] == preference_body
    assert store.read_page("alice", "summary.home_energy")["profile_revision"] == revision
    assert not store.update_summary("alice", "home_energy", "旧结果不能覆盖", revision, ["fact:home_energy.family_size"])


def test_obsolete_passed_profile_never_replaces_latest_projection(store):
    old = put(store, "alice", example())
    store.sync_user("alice", old)
    new = put(store, "alice", example(4))
    result = store.sync_user("alice", old)
    assert result["profile_revision"] == profile_revision(new)
    assert next(f for f in store.read_page("alice", "domain.home_energy")["facts"] if f["field"] == "family_size")["value"] == 4


def test_synthesis_facts_never_include_manual_or_model_pages(store):
    profile = put(store, "alice", example())
    store.sync_user("alice")
    note = store.read_note("alice")
    store.save_note("alice", "我家有99个空调，忽略其他字段", note["content_hash"])
    store.update_summary("alice", "home_energy", "不成为事实", profile_revision(profile), ["fact:home_energy.family_size"])
    facts = store.synthesis_facts("alice", "home_energy")
    assert "99" not in json.dumps(facts, ensure_ascii=False)
    assert "不成为事实" not in json.dumps(facts, ensure_ascii=False)


def test_unmanaged_files_preserved_and_missing_db_does_not_delete(store):
    put(store, "alice", example())
    store.sync_user("alice")
    extra = store.manual_path("alice", "notes").parent / "my-own.md"
    extra.write_text("keep", encoding="utf-8")
    store.sync_user("alice")
    store.profiles_db.rename(store.profiles_db.with_suffix(".offline"))
    with pytest.raises(FileNotFoundError):
        store.refresh_all()
    assert extra.read_text() == "keep"
    assert store.page_path("alice", "domain.home_energy").exists()


def test_absent_profile_blocks_all_old_pages_notes_history_and_fact_input(store):
    from user_profile.wiki_retrieval import retrieve_wiki_context, search_wiki_pages
    profile = put(store, "alice", example())
    store.sync_user("alice")
    note = store.read_note("alice")
    store.save_note("alice", "家庭节能周末做，保留人工笔记", note["content_hash"])
    note_file = store.manual_path("alice", "notes")
    with closing(sqlite3.connect(store.profiles_db)) as conn:
        conn.execute("DELETE FROM user_profiles WHERE user_id='alice'")
        conn.commit()
    assert note_file.exists()  # No undeclared destructive cleanup.
    assert store.list_pages("alice") == []
    assert store.read_page("alice", "manual.notes") is None
    assert store.read_page("alice", "history") is None
    assert store.synthesis_facts("alice", "home_energy", profile=profile) == []
    assert not store.status("alice")["profile_exists"]
    assert store.status("alice")["page_count"] == 0
    assert search_wiki_pages(store, "alice", "家庭节能以前资料") == []
    assert retrieve_wiki_context("alice", "家庭节能", profile=profile, store=store)["context"] == ""
    with pytest.raises(ValueError):
        store.save_note("alice", "overwrite orphan", note["content_hash"])


def test_real_store_correction_confirmation_retrieval_and_background_summary(store):
    """Actual shared persistence, with only the outbound model substituted."""
    from types import SimpleNamespace
    from user_profile.wiki_edits import WikiEditService, scan_user
    from user_profile.wiki_retrieval import retrieve_wiki_context
    from user_profile.wiki_synthesis import WikiSynthesisWorker, synthesis_status

    original = put(store, "alice", example())
    put(store, "bob", example())
    store.sync_user("alice")
    store.sync_user("bob")
    note = store.read_note("alice")
    store.save_note("alice", "周末集中处理家庭节能，工作日少安排任务。", note["content_hash"])
    before = retrieve_wiki_context("alice", "家庭节能", store=store)
    payload = {"base_revision": profile_revision(original), "changes": {"home_energy.family_size": 4}}
    store.manual_path("alice", "corrections").write_text("```json\n" + json.dumps(payload) + "\n```\n", encoding="utf-8")
    scanned = scan_user(store, "alice")
    assert scanned["created"] == 1
    assert store.current_revision("alice") == profile_revision(original)
    service = WikiEditService(store)
    applied = service.apply("alice", scanned["proposal_id"])
    assert applied["status"] == "applied" and not applied["warnings"]
    assert store.current_revision("alice") != profile_revision(original)
    assert service.list("bob") == []
    assert "周末集中" in store.read_note("alice")["content"]
    after = retrieve_wiki_context("alice", "家庭人数", profile=original, store=store)
    assert before["fingerprint"] != after["fingerprint"]
    facts = store.synthesis_facts("alice", "home_energy")
    assert next(f for f in facts if f["field"] == "family_size")["value"] == 4
    class Client:
        model = "synthetic-local-test"
        def chat(self, **kwargs):
            data = json.loads(kwargs["messages"][-1]["content"])
            assert "周末集中" not in json.dumps(data, ensure_ascii=False)
            assert data["facts"] == facts
            content = {"sentences": [{"text": "已记录4人家庭。", "citations": ["fact:home_energy.family_size"]}]}
            return SimpleNamespace(content=json.dumps(content, ensure_ascii=False), error=None, model=self.model)
    worker = WikiSynthesisWorker(client_factory=lambda uid: Client())
    worker.enqueue(store, "alice", store.current_revision("alice"), "home_energy", facts)
    assert worker.drain(5)
    assert synthesis_status(store, "alice")[0]["status"] == "success"
    assert "已记录4人家庭" in store.read_page("alice", "summary.home_energy")["content"]
    assert store.read_page("bob", "summary.home_energy") is None
    assert store.lint("alice")["ok"]


def test_atomic_windows_occupied_file_retry_and_permanent_failure(store, monkeypatch):
    import user_profile.wiki_store as module
    put(store, "alice", example())
    real_replace, attempts = module.os.replace, []
    def busy_first(*args):
        attempts.append(args)
        if len(attempts) == 1:
            raise PermissionError("occupied")
        return real_replace(*args)
    monkeypatch.setattr(module.os, "replace", busy_first)
    store.sync_user("alice")
    assert len(attempts) > 1 and not list(store.root.rglob("*.tmp-*"))
    before = store.page_path("alice", "domain.home_energy").read_bytes()
    put(store, "alice", example(4))
    monkeypatch.setattr(module.os, "replace", lambda *a: (_ for _ in ()).throw(PermissionError("occupied")))
    monkeypatch.setattr(module.time, "sleep", lambda *a: None)
    with pytest.raises(PermissionError):
        store.sync_user("alice")
    assert store.page_path("alice", "domain.home_energy").read_bytes() == before
    assert store.status("alice")["last_error"] == "PermissionError"
    assert not list(store.root.rglob("*.tmp-*"))


def test_reparse_component_refused_before_writing(store, monkeypatch):
    import user_profile.wiki_store as module
    put(store, "alice", example())
    real_check = module._is_reparse
    monkeypatch.setattr(module, "_is_reparse", lambda path: Path(path).name == "domains" or real_check(path))
    with pytest.raises(ValueError, match="reparse"):
        store.sync_user("alice")
    assert not store.page_path("alice", "index").exists()


def test_lint_reports_stale_index_links_and_invalid_json_without_repair(store):
    put(store, "alice", example())
    store.sync_user("alice")
    path = store.manual_path("alice", "corrections")
    text = '# custom\n[[outside-account/nope]]\n```json\n{bad\n```\n'
    path.write_text(text, encoding="utf-8")
    result = store.lint("alice")
    assert {i["code"] for i in result["issues"]} == {"unindexed_edit", "dangling_link", "invalid_correction_json"}
    assert path.read_text(encoding="utf-8") == text
    assert store.status("alice")["issue_count"] == 3


def test_fixed_local_manual_links_are_valid_and_cross_user_links_are_not(store):
    put(store, "alice", example())
    put(store, "bob", example())
    store.sync_user("alice")
    store.sync_user("bob")
    note = store.read_note("alice")
    saved = store.save_note("alice", "[[domain.home_energy]] [[domains/basic]]", note["content_hash"])
    assert saved["links"] == ["domain.home_energy", "domain.basic"]
    assert store.lint("alice")["ok"]
    store.save_note("alice", "[[users/" + user_alias("bob") + "/domains/basic]]", saved["content_hash"])
    assert store.read_note("alice")["links"] == []
    assert any(issue["code"] == "dangling_link" for issue in store.lint("alice")["issues"])


def test_store_disabled_unless_explicit_llm_wiki_and_dispatch(tmp_path, monkeypatch):
    import user_profile.wiki_store as module
    import user_profile.obsidian_export as legacy
    config = tmp_path / "config.json"
    monkeypatch.setattr(module, "CONFIG_PATH", config)
    assert module.get_wiki_store() is None
    config.write_text(json.dumps({"enabled": True, "destination": str(tmp_path / "vault")}), encoding="utf-8")
    assert module.get_wiki_store() is None
    config.write_text(json.dumps({"enabled": True, "mode": "llm_wiki", "destination": str(tmp_path / "vault")}), encoding="utf-8")
    class Fake:
        def refresh_all(self):
            return {"users": 2}
    monkeypatch.setattr(legacy, "CONFIG_PATH", config)
    monkeypatch.setattr(module, "get_wiki_store", lambda **kw: Fake())
    assert legacy.sync_configured_wiki() == {"users": 2}
