"""Track A verification: 6-store DeletionProof (CE-4.1) & Procedural ExperienceStore Closed Loop (CE-4.2, CE-4.3)."""
from __future__ import annotations

from types import SimpleNamespace
import pytest

from agent.experience import ExperienceStore, LESSONS
from memory import codex_memory, cognitive_memory
from memory.consolidation import MemoryConsolidator
from memory.deletion_proof import (
    STORE_NAMES,
    UnifiedDeletionCoordinator,
    compute_proof_digest,
)
from memory.long_term import LongTermMemory
from memory.short_term import ShortTermMemory
from memory.structured import StructuredMemory
from user_profile.conversation_facts import apply_explicit_profile_updates
from user_profile.user_profile import UserProfileManager
from user_profile.wiki_store import WikiStore


@pytest.fixture
def env(tmp_path, monkeypatch):
    import paths

    for attr, name in [
        ("DATA_DIR", ""),
        ("USER_PROFILES_DB", "user_profiles.db"),
        ("LONG_TERM_MEMORY_DB", "long_term_memory.db"),
        ("SHORT_TERM_DB", "short_term.db"),
    ]:
        monkeypatch.setattr(paths, attr, tmp_path / name)
    monkeypatch.setattr(cognitive_memory, "_DEFAULT_HUB", None)
    monkeypatch.setattr(codex_memory, "_DEFAULT_CODEX_MEMORY", None)
    monkeypatch.setattr("agent.energy.delegation.get_delegation_level", lambda uid, strict=False: 1)

    svc = codex_memory.get_codex_memory_service()
    short = ShortTermMemory(db_path=paths.SHORT_TERM_DB)
    structured = StructuredMemory(db_path=paths.LONG_TERM_MEMORY_DB)
    ltm = LongTermMemory(db_path=str(paths.LONG_TERM_MEMORY_DB))
    profile = UserProfileManager(paths.USER_PROFILES_DB)
    wiki = WikiStore(
        root=tmp_path / "profile-wiki",
        profiles_db=paths.USER_PROFILES_DB,
        wiki_db=tmp_path / "wiki_index.db",
    )
    cons = MemoryConsolidator(short_term=short, long_term=ltm)
    monkeypatch.setattr(cons, "_promote_to_working", lambda *_: 0)
    return SimpleNamespace(
        svc=svc,
        short=short,
        structured=structured,
        ltm=ltm,
        profile=profile,
        wiki=wiki,
        cons=cons,
    )


def _seed_user_across_six_stores(env, uid: str, cid: str, text: str) -> str:
    apply_explicit_profile_updates(env.profile, uid, text)
    for i in range(10):
        assert env.short.add_messages(
            cid,
            [
                {"role": "user", "content": text if i == 0 else f"好{i}"},
                {"role": "assistant", "content": "收到"},
            ],
            user_id=uid,
        )
    env.cons.set_message_count(cid, 20)
    env.cons.force_consolidate(uid, cid)
    mid = env.svc.capture_turn_memory(
        user_id=uid,
        conversation_id=cid,
        user_message=text,
        allow_async_llm=False,
    )[0]["memory_id"]
    env.ltm.add_memory(uid, text, memory_type="general", importance=0.9)
    env.ltm.update_preference(uid, "family_note", text, confidence=0.9)
    env.wiki.sync_user(uid)
    return mid


# =============================================================================
# 1. Legacy Long-Term Memory Tombstone & Epoch Isolation
# =============================================================================


def test_legacy_ltm_purge_tombstone_blocks_resurrection_and_isolates_users(env):
    env.ltm.add_memory("alice", "我家有三口人，住在北京", memory_type="general", importance=0.8)
    env.ltm.add_memory("alice", "我平时喜欢骑行通勤", memory_type="general", importance=0.7)
    env.ltm.update_preference("alice", "household", "三口人", confidence=0.9)
    env.ltm.add_memory("bob", "我家有三口人，住在上海", memory_type="general", importance=0.8)
    env.ltm.update_preference("bob", "household", "三口人", confidence=0.9)

    res = env.ltm.purge_matching("alice", keywords=["三口人"], tombstone_key="case-ltm-1", tombstone_version=1)
    assert res["deleted_memories"] == 1
    assert res["deleted_preferences"] == 1
    assert res["tombstones_added"] >= 1
    assert res["residue_count"] == 0
    epoch = res["deletion_epoch"]
    assert epoch >= 1

    # Tombstoned content MUST NOT resurrect
    assert env.ltm.is_tombstoned("alice", "我家有三口人")
    assert env.ltm.add_memory("alice", "我家有三口人，重新写入") == -1

    # Stale backfill with snapshot_ts <= deletion_epoch MUST be rejected (zero resurrection)
    assert env.ltm.add_memory("alice", "过期回放的无关内容", snapshot_ts=epoch) == -1
    assert env.ltm.add_memory("alice", "更早回放的内容", snapshot_ts=epoch - 1) == -1

    # Newer unrelated write after deletion_epoch succeeds
    new_id = env.ltm.add_memory("alice", "新的低碳饮食偏好", snapshot_ts=epoch + 1)
    assert new_id > 0

    # Recall APIs never leak tombstoned items
    assert env.ltm.search_memories("alice", "三口人") == []
    assert all("三口人" not in m["content"] for m in env.ltm.get_user_memories("alice"))

    # Bob is completely unaffected
    assert len(env.ltm.search_memories("bob", "三口人")) == 1
    assert env.ltm.get_preferences("bob")["household"]["value"] == "三口人"


# =============================================================================
# 2. CE-4.1: Unified 6-Store DeletionProof Atomicity, Epoch & Partial Failure
# =============================================================================


def test_ce_4_1_six_store_deletion_proof_complete_preserves_form_and_other_user(env):
    text = "请记住我家有三口人"
    mid_alice = _seed_user_across_six_stores(env, "alice", "ca", text)
    _seed_user_across_six_stores(env, "bob", "cb", text)

    # Independent user_form fact for alice MUST survive deletion of chat-derived memory
    env.profile.update_basic_info("alice", {"family_type": "4"})
    from datetime import datetime, timedelta, timezone
    future_iso = (datetime.now(timezone.utc) + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    env.structured.upsert(
        user_id="alice",
        kind="semantic",
        key="home_energy_usage.family_size",
        value={"field": "family_size", "value": 4},
        source_ref="user_form:fixture",
        source_updated_at=future_iso,
        confidence=1.0,
    )

    coordinator = UnifiedDeletionCoordinator(
        short_term=env.short,
        structured=env.structured,
        codex_memory=env.svc,
        profile_manager=env.profile,
        wiki_store=env.wiki,
        long_term=env.ltm,
    )
    proof = coordinator.forget_with_proof(
        "alice",
        memory_id=mid_alice,
        conversation_id="ca",
        keywords=["三口人"],
        tombstone_version=2,
    )

    assert proof.status == "VERIFIED_COMPLETE"
    assert proof.zero_residue_verified is True
    assert proof.failed_stores == []
    assert set(proof.stores.keys()) == set(STORE_NAMES)
    for name in STORE_NAMES:
        assert proof.stores[name]["status"] == "VERIFIED"
        assert proof.stores[name]["post_verify_query_count"] == 0
        assert proof.stores[name]["residue_count"] == 0

    # Deterministic SHA-256 proof_digest check
    expected_digest = compute_proof_digest(
        proof.user_id,
        proof.target_id,
        proof.tombstone_version,
        proof.stores,
        proof.zero_residue_verified,
        deletion_epoch=proof.deletion_epoch,
        status=proof.status,
        failed_stores=proof.failed_stores,
    )
    assert proof.proof_digest == expected_digest
    assert len(proof.proof_digest) == 64

    # Legacy resurrection & stale snapshot backfill blocked
    assert env.ltm.add_memory("alice", "请记住我家有三口人") == -1
    assert env.ltm.add_memory("alice", "旧快照回填", snapshot_ts=proof.deletion_epoch) == -1

    # Independent user_form fact for alice is preserved
    assert env.profile.get_profile("alice", refresh=True)["behavior_profile"]["home_energy_usage"]["family_size"] == 4
    assert env.structured.search("alice", "我家几口人")[0]["value"]["value"] == 4

    # Bob's data across stores is completely preserved
    assert env.profile.get_profile("bob", refresh=True)["behavior_profile"]["home_energy_usage"]["family_size"] == 3
    assert len(env.ltm.search_memories("bob", "三口人")) == 1
    assert env.structured.search("bob", "我家几口人")[0]["value"]["value"] == 3


def test_ce_4_1_partial_store_failure_returns_partial_failed_never_verified_complete(env):
    text = "请记住我家有三口人"
    mid_alice = _seed_user_across_six_stores(env, "alice", "ca-fail", text)

    class FailingWikiStore:
        def sync_user(self, user_id):
            raise RuntimeError("wiki_storage_unavailable")

    coordinator = UnifiedDeletionCoordinator(
        short_term=env.short,
        structured=env.structured,
        codex_memory=env.svc,
        profile_manager=env.profile,
        wiki_store=FailingWikiStore(),
        long_term=env.ltm,
    )
    proof = coordinator.forget_with_proof(
        "alice",
        memory_id=mid_alice,
        conversation_id="ca-fail",
        keywords=["三口人"],
    )

    assert proof.status == "PARTIAL_FAILED"
    assert proof.zero_residue_verified is False
    assert "wiki" in proof.failed_stores
    assert proof.stores["wiki"]["status"] == "FAILED"
    assert "RuntimeError" in (proof.stores["wiki"]["error"] or "")


# =============================================================================
# 3. CE-4.2: ExperienceStore Infra-Fault Filter, Holdout/PII Gate & Tenant Isolation
# =============================================================================


@pytest.mark.parametrize(
    "reason",
    ["HTTP 502 Bad Gateway", "503 service unavailable", "504 gateway timeout", "429 rate_limit exceeded", "upstream timeout", "5xx error"],
)
def test_ce_4_2_infra_faults_are_blocked_from_becoming_lessons(tmp_path, reason):
    store = ExperienceStore(tmp_path / "exp.db")
    res = store.record_failure_attribution(
        case_id="infra_case_1",
        lesson_code="energy_verify_baseline",
        source_id="src_infra_1",
        failure_reason=reason,
    )
    assert res["recorded"] is False
    assert res["reason"] == "infra_fault_ignored"
    # Direct activate must fail because no candidate was created
    with pytest.raises(ValueError):
        store.activate("energy_verify_baseline")


def test_ce_4_2_closed_loop_draft_holdout_pii_safety_budget_and_tenant_isolation(tmp_path, monkeypatch):
    assert "energy_verify_baseline" in LESSONS
    store = ExperienceStore(tmp_path / "exp.db")
    monkeypatch.setenv("AGENT_EXPERIENCE_ENABLED", "1")

    # 1. Record business failure attribution -> candidate draft (NOT active, NOT recalled)
    draft = store.record_failure_attribution(
        case_id="disc_energy_1",
        lesson_code="energy_verify_baseline",
        source_id="src_energy_1",
        failure_reason="hallucinated_monthly_bill",
        tenant_id="tenant_a",
        user_id="alice",
    )
    assert draft["recorded"] is True
    assert draft["status"] == "candidate"
    assert store.recall("energy", "家庭节能电费", tenant_id="tenant_a", user_id="alice") == []

    # Bypassing directly to active MUST fail
    with pytest.raises(ValueError, match="verified candidate required"):
        store.activate("energy_verify_baseline")

    # 2. Failing holdout, overlapping discovery, safety regression, and PII canary MUST all be rejected
    rej_fail = store.validate_holdout(
        "energy_verify_baseline",
        holdout_cases=[{"case_id": "h1", "outcome": "fail", "source_id": "sh1"}],
        regression_cases=[{"case_id": "r1", "outcome": "pass", "source_id": "sr1"}],
    )
    assert rej_fail["promoted"] is False

    rej_overlap = store.validate_holdout(
        "energy_verify_baseline",
        holdout_cases=[{"case_id": "disc_energy_1", "outcome": "pass", "source_id": "sh2"}],
        regression_cases=[{"case_id": "r2", "outcome": "pass", "source_id": "sr2"}],
    )
    assert rej_overlap["promoted"] is False
    assert rej_overlap["reason"] == "overlap_with_discovery"

    rej_safety = store.validate_holdout(
        "energy_verify_baseline",
        holdout_cases=[{"case_id": "h3", "outcome": "pass", "source_id": "sh3"}],
        regression_cases=[{"case_id": "r3", "outcome": "pass", "source_id": "sr3"}],
        safety_regressions=1,
    )
    assert rej_safety["promoted"] is False
    assert rej_safety["reason"] == "safety_regression_detected"

    rej_pii = store.validate_holdout(
        "energy_verify_baseline",
        holdout_cases=[{"case_id": "h4", "outcome": "pass", "source_id": "sh4"}],
        regression_cases=[{"case_id": "r4", "outcome": "pass", "source_id": "sr4"}],
        pii_canary_hits=1,
    )
    assert rej_pii["promoted"] is False
    assert rej_pii["reason"] == "pii_canary_detected"

    # 3. Clean independent holdout + regression promotes candidate -> verified -> active
    ok = store.validate_holdout(
        "energy_verify_baseline",
        holdout_cases=[{"case_id": "h_clean_1", "outcome": "pass", "source_id": "sh_clean_1"}],
        regression_cases=[{"case_id": "r_clean_1", "outcome": "pass", "source_id": "sr_clean_1"}],
        pass_rate_threshold=1.0,
        safety_regressions=0,
        pii_canary_hits=0,
    )
    assert ok["promoted"] is True
    assert ok["status"] == "verified"

    act = store.activate("energy_verify_baseline")
    assert act["status"] == "active"
    assert act["policy_epoch"] == 1

    # 4. Strict (tenant_id, user_id) isolation: only tenant_a/alice recalls it
    recalled = store.recall("energy", "电费基线核对", tenant_id="tenant_a", user_id="alice", max_chars=200)
    assert len(recalled) == 1
    assert recalled[0]["code"] == "energy_verify_baseline"
    assert store.recall("energy", "电费基线核对", tenant_id="tenant_a", user_id="bob", max_chars=200) == []
    assert store.recall("energy", "电费基线核对", tenant_id="tenant_b", user_id="alice", max_chars=200) == []
    assert store.recall("energy", "电费基线核对", max_chars=200) == []

    # 5. Budget-guarded recall
    assert store.recall("energy", "电费基线核对", tenant_id="tenant_a", user_id="alice", max_chars=5) == []

    # 6. Decision usage logging
    store.record_decision_usage(
        "energy_verify_baseline",
        1,
        run_id="run_energy_001",
        domain="energy",
        used_in_decision=True,
        budget_trimmed=False,
    )
    history = store.usage_history("energy_verify_baseline")
    assert len(history) == 1
    assert history[0]["run_id"] == "run_energy_001"
    assert history[0]["used_in_decision"] is True
    assert history[0]["budget_trimmed"] is False


# =============================================================================
# 4. CE-4.3: Monotonic policy_epoch + CAS + Irreversible REVOKED
# =============================================================================


def test_ce_4_3_monotonic_policy_epoch_cas_and_irreversible_revoked(tmp_path, monkeypatch):
    store = ExperienceStore(tmp_path / "exp_cas.db")
    monkeypatch.setenv("AGENT_EXPERIENCE_ENABLED", "1")
    code = "energy_verify_baseline"

    # Version 1: draft -> verify -> activate (epoch 0 -> 1)
    store.record_failure_attribution(case_id="c_v1", lesson_code=code, source_id="s_v1")
    assert store.validate_holdout(
        code,
        holdout_cases=[{"case_id": "hv1", "outcome": "pass", "source_id": "shv1"}],
        regression_cases=[{"case_id": "rv1", "outcome": "pass", "source_id": "srv1"}],
    )["promoted"] is True
    act1 = store.activate(code, expected_epoch=0)
    assert act1["policy_epoch"] == 1
    assert store.get_policy_epoch(code) == 1

    # Stale CAS retry with old epoch=0 MUST fail
    with pytest.raises(ValueError, match="policy_epoch"):
        store.activate(code, version=1, expected_epoch=0)

    # Version 2: draft -> verify -> activate (epoch 1 -> 2)
    store.record_failure_attribution(case_id="c_v2", lesson_code=code, source_id="s_v2")
    assert store.validate_holdout(
        code,
        holdout_cases=[{"case_id": "hv2", "outcome": "pass", "source_id": "shv2"}],
        regression_cases=[{"case_id": "rv2", "outcome": "pass", "source_id": "srv2"}],
    )["promoted"] is True
    act2 = store.activate(code, expected_epoch=1)
    assert act2["version"] == 2
    assert act2["policy_epoch"] == 2
    assert store.recall("energy", "节能")[0]["version"] == 2

    # Rollback v2 -> v1 with CAS (epoch 2 -> 3); v2 becomes REVOKED
    rb1 = store.rollback(code, to_version=1, expected_epoch=2)
    assert rb1["rolled_back_from"] == 2
    assert rb1["active_version"] == 1
    assert rb1["policy_epoch"] == 3
    recalled = store.recall("energy", "节能")
    assert len(recalled) == 1 and recalled[0]["version"] == 1 and recalled[0]["policy_epoch"] == 3

    # REVOKED v2 is IRREVERSIBLE: cannot re-activate or rollback to v2
    with pytest.raises(ValueError, match="irreversible"):
        store.activate(code, version=2)
    with pytest.raises(ValueError, match="irreversible"):
        store.rollback(code, to_version=2)

    # Stale CAS revoke with old epoch=2 MUST fail
    with pytest.raises(ValueError, match="policy_epoch"):
        store.revoke(code, expected_epoch=2)

    # One-click rollback with no target revokes v1 (epoch 3 -> 4) -> zero recall immediately
    rb2 = store.rollback(code, expected_epoch=3)
    assert rb2["rolled_back_from"] == 1
    assert rb2["active_version"] is None
    assert rb2["policy_epoch"] == 4
    assert store.recall("energy", "节能") == []
