"""Regression tests for P0 install fix, builtin SKILL.md files, and PackWorkflowEngine CE-7.1~7.4."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import pytest

from server.app import _public_gateway_blocks
from skill_market.catalog import SkillCatalog
from skill_market.files import SkillFiles
from skill_market.pack_workflow import (
    CheckpointError,
    HandoffReceiptError,
    PackSecurityError,
    PackWorkflowEngine,
    PackWorkflowError,
    load_pack_four_tabs,
    read_pack_doc_file,
)


def test_p0_public_gateway_allows_approved_skill_lifecycle_and_blocks_remote_refresh(monkeypatch):
    monkeypatch.setenv("PUBLIC_GATEWAY", "true")
    for path in ("/api/skills/install", "/api/skills/toggle", "/api/skills/uninstall", "/api/skills/rollback", "/api/skills/update"):
        assert _public_gateway_blocks("POST", path) is False
    assert _public_gateway_blocks("POST", "/api/skills/catalog/refresh") is True

    # Catalog emits canonical relative source for local curated packages
    entries = SkillCatalog.__new__(SkillCatalog).local_entries()
    travel = next(e for e in entries if e["name"] == "low-carbon-travel")
    assert travel["source"] == "local:skills/low-carbon-travel"
    assert travel["gate"] == "approved"


def test_p0_skills_install_router_public_gateway_allows_approved_and_blocks_unapproved(monkeypatch, tmp_path):
    from server.routers.skills import register_skill_market_routes
    from server.errors import APIError
    from skill_market import store, loader
    import paths

    monkeypatch.setenv("PUBLIC_GATEWAY", "true")
    monkeypatch.setattr(paths, "SKILL_MARKET_DIR", tmp_path / "market")
    monkeypatch.setattr(paths, "SKILL_MARKET_TMP", tmp_path / "market" / "tmp")
    monkeypatch.setattr(store, "SKILL_MARKET_DB", tmp_path / "market" / "market.db")
    import skill_market.installer as inst_mod
    monkeypatch.setattr(inst_mod, "SKILL_MARKET_DIR", tmp_path / "market")
    monkeypatch.setattr(inst_mod, "SKILL_MARKET_TMP", tmp_path / "market" / "tmp")

    routes = {}
    class _Reg:
        def add_route(self, method, path, fn, **kw):
            routes[(method, path)] = fn
    register_skill_market_routes(_Reg())

    class _H:
        current_user = {"user_id": "u-pub"}
        def __init__(self):
            self.payload = None
        def send_json(self, p):
            self.payload = p

    # 1. Unapproved remote/gh source rejected with 403 FORBIDDEN (never 404)
    with pytest.raises(APIError) as exc_info:
        routes[("POST", "/api/skills/install")](_H(), {"source": "gh:evil/repo"})
    assert exc_info.value.status == 403

    # 2. Approved local low-carbon-travel v1.5.2 installs cleanly in public mode
    h = _H()
    try:
        routes[("POST", "/api/skills/install")](h, {"source": "local:skills/low-carbon-travel"})
        assert h.payload["skill"]["name"] == "low-carbon-travel"
        assert h.payload["skill"]["version"] == "1.5.2"
    finally:
        pkg_loader = loader.get_package_loader()
        for pkg_name in list(pkg_loader.loaded_packages()):
            pkg_loader.unload(pkg_name, silent=True)


def test_builtin_skill_files_exposes_skill_md_tree_and_impl_folder():
    from agent.skills import get_skill_executor
    from agent.skills.builtin import LowCarbonTravelSkill
    ex = get_skill_executor()
    if not ex.get("low_carbon_travel"):
        ex.register(LowCarbonTravelSkill())
    cat = SkillCatalog()
    builtins = [e for e in cat.all_entries(scope="builtin") if e.get("scope") == "builtin" and e.get("name") == "low_carbon_travel"]
    assert builtins
    inv = SkillFiles(catalog=cat).inventory(builtins[0]["entry_id"])
    paths = [f["path"] for f in inv["files"]]
    assert paths[0] == "SKILL.md"
    assert any(p.startswith("references/") for p in paths)
    assert any(p.startswith("impl/") for p in paths)


def test_pack_four_tabs_and_read_file_contract():
    for pack_id in ("low-carbon-travel-pack", "household-energy-pack"):
        pdir = Path("packs") / pack_id
        tabs = load_pack_four_tabs(pdir)
        assert tabs["workflow"]["pack_id"] == pack_id
        assert len(tabs["workflow"]["steps"]) >= 4
        assert tabs["global_requirements"]["injection_mode"] == "full_context"
        assert tabs["global_requirements"]["platform"]["content"]
        assert tabs["stage_specs"]["injection_mode"] == "directory_only"
        assert len(tabs["stage_specs"]["stages"]) >= 4
        assert len(tabs["mounted_skills"]) >= 4
        first_file = tabs["stage_specs"]["stages"][0]["files"][0]["path"]
        doc = read_pack_doc_file(pdir, first_file)
        assert doc["read_only"] is True and doc["content"]
        with pytest.raises(PackWorkflowError):
            read_pack_doc_file(pdir, "../secret.txt")


def test_ce_7_1_human_checkpoint_non_bypassable_and_token_bound():
    eng = PackWorkflowEngine(Path("packs/low-carbon-travel-pack"))
    state = eng.start_run(run_id="run-1", user_id="alice")
    # Step 1 (no checkpoint required) -> select & advance
    r1 = eng.route_step_skill(state, chosen_skill="low-carbon-travel")
    assert r1["status"] == "SELECTED"
    sha_travel = eng._atomic_skill_meta["low-carbon-travel"]["sha256"]
    adv1 = eng.request_step_advance(state, receipt={
        "skill_id": "low-carbon-travel", "skill_sha256": sha_travel,
        "status": "ok", "artifacts": [], "unresolved_slots": [],
    })
    assert adv1["status"] == "ADVANCED" and adv1["next_step"] == 2

    # Step 2 has human_checkpoint.required=True: even with simple_request_short_circuit=True, checkpoint cannot be bypassed
    ctx2 = eng.build_context(state, simple_request_short_circuit=True)
    assert ctx2["short_circuited"] is False
    chk = eng.request_step_advance(state, receipt={
        "skill_id": "low-carbon-travel", "skill_sha256": sha_travel,
        "status": "ok", "artifacts": ["pois"], "unresolved_slots": [],
    })
    assert chk["status"] == "AWAITING_HUMAN_CHECKPOINT"
    assert state.status == "AWAITING_HUMAN_CHECKPOINT"
    # Write tool hard-rejected while awaiting checkpoint
    with pytest.raises(CheckpointError):
        eng.assert_write_tool_allowed(state)
    # Wrong approver or forged token rejected
    with pytest.raises(CheckpointError):
        eng.confirm_checkpoint(state, token=chk["checkpoint_token"], approver_user_id="bob",
                               payload_digest=chk["payload_digest"], receipt={
                                   "skill_id": "low-carbon-travel", "skill_sha256": sha_travel,
                                   "status": "ok", "artifacts": ["pois"], "unresolved_slots": [],
                               })
    with pytest.raises(CheckpointError):
        eng.confirm_checkpoint(state, token="chk_forged", approver_user_id="alice",
                               payload_digest=chk["payload_digest"], receipt={
                                   "skill_id": "low-carbon-travel", "skill_sha256": sha_travel,
                                   "status": "ok", "artifacts": ["pois"], "unresolved_slots": [],
                               })
    # Valid confirmation advances to step 3; replaying same token is rejected
    ok = eng.confirm_checkpoint(state, token=chk["checkpoint_token"], approver_user_id="alice",
                                payload_digest=chk["payload_digest"], receipt={
                                    "skill_id": "low-carbon-travel", "skill_sha256": sha_travel,
                                    "status": "ok", "artifacts": ["pois"], "unresolved_slots": [],
                                })
    assert ok["status"] == "ADVANCED" and ok["next_step"] == 3
    with pytest.raises(CheckpointError):
        eng.confirm_checkpoint(state, token=chk["checkpoint_token"], approver_user_id="alice",
                               payload_digest=chk["payload_digest"], receipt={
                                   "skill_id": "low-carbon-travel", "skill_sha256": sha_travel,
                                   "status": "ok", "artifacts": ["pois"], "unresolved_slots": [],
                               })


def test_ce_7_2_stage_specs_directory_only_and_zero_cross_stage_canary_leak(tmp_path):
    pdir = tmp_path / "pack"
    shutil.copytree("packs/low-carbon-travel-pack", pdir)
    # Plant a unique canary in stage 03
    canary = "CANARY_STAGE_03_SECRET_TOKEN_9911"
    s3_file = pdir / "stage_specs" / "03-碳排对比与排序阶段" / "carbon-rank-spec.md"
    s3_file.write_text(s3_file.read_text(encoding="utf-8") + f"\n{canary}\n", encoding="utf-8")

    eng = PackWorkflowEngine(pdir)
    state = eng.start_run(run_id="run-2", user_id="alice")
    # Simple request short-circuit on step 1 -> ZERO stage body loaded
    sc = eng.build_context(state, simple_request_short_circuit=True)
    assert sc["short_circuited"] is True
    assert sc["active_stage_body"] == ""
    assert canary not in sc["stage_specs_index"]

    # Normal step 1 -> loads ONLY stage 01 body; stage 03 canary MUST NOT leak
    c1 = eng.build_context(state, simple_request_short_circuit=False)
    assert c1["active_stage_dir"] == "01-需求澄清阶段"
    assert "需求澄清规范" in c1["active_stage_body"]
    assert canary not in c1["active_stage_body"]

    # Advance to step 2 -> stage 01 body evicted
    sha_travel = eng._atomic_skill_meta["low-carbon-travel"]["sha256"]
    eng.request_step_advance(state, receipt={
        "skill_id": "low-carbon-travel", "skill_sha256": sha_travel,
        "status": "ok", "artifacts": [], "unresolved_slots": [],
    })
    assert state.active_stage_body == ""
    c2 = eng.build_context(state)
    assert c2["active_stage_dir"] == "02-路线与数据核验阶段"
    assert "需求澄清规范" not in c2["active_stage_body"]
    assert canary not in c2["active_stage_body"]


def test_ce_7_3_multi_candidate_halts_and_handoff_receipt_enforced():
    eng = PackWorkflowEngine(Path("packs/low-carbon-travel-pack"))
    state = eng.start_run(run_id="run-3", user_id="alice")
    # Step 1 has 2 candidates -> halts without bulk preloading
    r = eng.route_step_skill(state)
    assert r["status"] == "AWAITING_SKILL_SELECTION"
    assert r["loaded_skills"] == []
    assert set(r["candidates"]) == {"low-carbon-travel", "profile-mining"}
    # Out-of-allowlist skill rejected
    with pytest.raises(PackWorkflowError):
        eng.route_step_skill(state, chosen_skill="energy-planning")
    # Incomplete handoff receipt blocked
    with pytest.raises(HandoffReceiptError):
        eng.request_step_advance(state, receipt={"skill_id": "low-carbon-travel", "status": "ok"})


def test_ce_7_4_recursive_skill_verification_and_narrow_only_permissions(tmp_path):
    # Tampered atomic skill blocks pack load
    skills_copy = tmp_path / "skills"
    shutil.copytree("skills", skills_copy)
    with pytest.raises(PackSecurityError):
        PackWorkflowEngine(
            Path("packs/low-carbon-travel-pack"),
            skills_root=skills_copy,
            expected_skill_hashes={"low-carbon-travel": "0" * 64},
        )
    # Narrow-only permission intersection & scripts_enabled=False cannot be escalated by pack
    eng = PackWorkflowEngine(
        Path("packs/low-carbon-travel-pack"),
        pack_permissions=["network:outbound", "fs:write"],
        pack_scripts_enabled=True,  # pack tries to enable scripts -> must stay False!
    )
    eff = eng.effective_permissions(
        "low-carbon-travel",
        user_role_permissions=["network:outbound", "fs:write"],
        env_policy_permissions=["network:outbound"],
        user_scripts_enabled=True,
        env_scripts_enabled=True,
    )
    assert eff["scripts_enabled"] is False
    assert eff["permissions"] == []  # low-carbon-travel declares permissions=[] -> intersection is []
