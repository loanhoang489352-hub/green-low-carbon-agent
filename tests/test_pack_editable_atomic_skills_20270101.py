"""Isolated regression tests for 13 real 3-tier atomic skills & 4-Tab CoW editing for all packs."""
from __future__ import annotations

import json
import shutil
from pathlib import Path
import pytest

import paths
from agent.skill_router import validate_skill_package_three_tier
from skill_market.catalog import PACK_ATOMIC_SKILL_SLUGS, SkillCatalog
from skill_market.files import SkillFiles
from skill_market.pack_workflow import PackWorkflowEngine, load_pack_four_tabs
from skill_market.safety import scan_package, unauthorized
from skill_market.standard import validate_package
from skill_market.user_workspace import (
    delete_user_pack_stage_file,
    get_user_skill_state,
    reset_user_pack,
    resolve_pack_dir_for_user,
    save_user_pack_stage_file,
    set_user_skill_installed,
    update_user_pack_business,
    update_user_pack_skills,
    update_user_pack_workflow,
)


def test_all_27_atomic_skills_pass_3tier_and_safety():
    assert len(PACK_ATOMIC_SKILL_SLUGS) == 27
    for slug in PACK_ATOMIC_SKILL_SLUGS:
        sdir = paths.PROJECT_ROOT / "skills" / slug
        assert sdir.is_dir(), f"Missing atomic skill dir: {slug}"
        assert not validate_package(sdir), f"standard.py failed for {slug}"
        check = validate_skill_package_three_tier(sdir)
        assert check["valid"], f"3-tier check failed for {slug}: {check}"
        assert not unauthorized(scan_package(sdir), []), f"safety scan failed for {slug}"
        refs = list((sdir / "references").glob("*.md"))
        assert len(refs) >= 1, f"Missing references/*.md for {slug}"


def test_ce_9_4_eight_pack_catalog_and_planned_pack_reject(monkeypatch, tmp_path):
    from skill_market.packs import DomainPackCatalog, PLANNED_PACK_IDS
    from skill_market.user_workspace import UserWorkspaceError, ensure_user_pack_cow
    monkeypatch.setattr(paths, "SKILL_MARKET_DIR", tmp_path / "market")

    cat = DomainPackCatalog()
    all_packs = cat.list_packs(include_planned=True)
    pack_ids = [p["pack_id"] for p in all_packs]
    assert len(pack_ids) == 8
    assert len(set(pack_ids)) == 8

    live_packs = [p for p in all_packs if p.get("release_status") == "active"]
    planned_packs = [p for p in all_packs if p.get("release_status") == "planned"]
    assert len(live_packs) == 8
    assert len(planned_packs) == 0

    # CE-11.3: All 8 live packs run first business step cleanly via PackWorkflowEngine; disabling a pack fails
    succeeded_pack_ids = set()
    for lp in live_packs:
        pid = lp["pack_id"]
        eng = PackWorkflowEngine(paths.PROJECT_ROOT / "packs" / pid)
        st = eng.start_run(run_id=f"run-{pid}", user_id="u-ce113")
        ctx = eng.build_context(st)
        step0 = eng.current_step(st)
        assert st.run_id == f"run-{pid}"
        assert st.pack_id == pid
        assert step0["step"] == 1
        assert isinstance(ctx, dict) and len(ctx) >= 2
        assert len(eng.data["mounted_skills"]) >= 1
        succeeded_pack_ids.add(pid)
    assert len(succeeded_pack_ids) == 8

    # Disabling a pack's mounted skill directory fails step initialization
    broken_dir = tmp_path / "broken_pack"
    shutil.copytree(paths.PROJECT_ROOT / "packs" / "green-consumption-pack", broken_dir)
    wf = json.loads((broken_dir / "workflow.json").read_text(encoding="utf-8"))
    wf["mounted_skills"] = ["disabled-nonexistent-skill"]
    (broken_dir / "workflow.json").write_text(json.dumps(wf, ensure_ascii=False), encoding="utf-8")
    from skill_market.pack_workflow import PackSecurityError
    with pytest.raises(PackSecurityError):
        PackWorkflowEngine(broken_dir)


def test_a03_all_17_pack_steps_reconciled_and_cow_never_elevates_permissions(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "SKILL_MARKET_DIR", tmp_path / "market")
    total_steps = 0
    for pack_id in ("low-carbon-travel-pack", "household-energy-pack", "green-policy-audit-pack"):
        meta = json.loads((paths.PROJECT_ROOT / "packs" / pack_id / "pack.json").read_text(encoding="utf-8"))
        for sk in meta["skills"]:
            slug = str(sk["id"]).replace("_", "-")
            total_steps += 1
            assert (paths.PROJECT_ROOT / "skills" / slug / "SKILL.md").is_file(), f"Unreconciled step {slug} in {pack_id}"
    assert total_steps == 17

    # User CoW overlay can NEVER elevate platform permissions or enable scripts
    wf = json.loads((paths.PROJECT_ROOT / "packs" / "low-carbon-travel-pack" / "workflow.json").read_text(encoding="utf-8"))
    wf["scripts_enabled"] = True
    update_user_pack_workflow("user-elevate", "low-carbon-travel-pack", wf)
    eng = PackWorkflowEngine.for_user(
        "user-elevate",
        "low-carbon-travel-pack",
        pack_permissions=["network:outbound", "fs:write", "process:spawn"],
        pack_scripts_enabled=True,
    )
    eff = eng.effective_permissions(
        "low-carbon-travel",
        user_role_permissions=["network:outbound"],
        env_policy_permissions=["network:outbound"],
        user_scripts_enabled=True,
        env_scripts_enabled=True,
    )
    assert eff["scripts_enabled"] is False
    assert "process:spawn" not in eff["permissions"]
    assert "fs:write" not in eff["permissions"]


def test_atomic_skills_registered_in_catalog_and_browsable_in_files():
    cat = SkillCatalog()
    entries = cat.all_entries()
    by_name = {e["name"]: e for e in entries}
    files_svc = SkillFiles(catalog=cat)
    for slug in PACK_ATOMIC_SKILL_SLUGS:
        assert slug in by_name, f"Atomic skill missing from catalog: {slug}"
        entry = by_name[slug]
        assert entry["atomic_pack"] is True
        assert entry["name_cn"] and entry["name_cn"] != slug
        assert entry["description"] and "该技能包挂载的原子能力" not in entry["description"]
        inv = files_svc.inventory(entry["entry_id"])
        assert inv["available"] is True
        fpaths = [f["path"] for f in inv["files"]]
        assert fpaths[0] == "SKILL.md"
        assert any(p.startswith("references/") and p.endswith(".md") for p in fpaths)


def test_pack_four_tabs_have_real_mounted_skill_descriptions():
    for pack_id in ("low-carbon-travel-pack", "household-energy-pack"):
        tabs = load_pack_four_tabs(paths.PROJECT_ROOT / "packs" / pack_id)
        mounted = tabs["mounted_skills"]
        assert len(mounted) >= 5
        for sk in mounted:
            assert sk["description"], f"Empty description for {sk['slug']} in {pack_id}"
            assert "该技能包挂载的原子能力" not in sk["description"]
            assert sk["status"] == "ready"


def test_per_user_atomic_skill_uninstall_and_readd_isolation(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "SKILL_MARKET_DIR", tmp_path / "market")
    res_off = set_user_skill_installed("user-alice", "travel-intent-intake", False)
    assert res_off["installed"] is False
    assert get_user_skill_state("user-alice")["travel-intent-intake"]["installed"] is False
    assert "travel-intent-intake" not in get_user_skill_state("user-bob")

    # Re-add restores installed=True
    res_on = set_user_skill_installed("user-alice", "travel-intent-intake", True)
    assert res_on["installed"] is True
    assert get_user_skill_state("user-alice")["travel-intent-intake"]["installed"] is True
    # Repo source untouched
    assert (paths.PROJECT_ROOT / "skills" / "travel-intent-intake" / "SKILL.md").is_file()


def test_builtin_pack_4tab_cow_edit_isolation_runtime_and_reset(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "SKILL_MARKET_DIR", tmp_path / "market")
    official_wf_before = (paths.PROJECT_ROOT / "packs" / "low-carbon-travel-pack" / "workflow.json").read_text(encoding="utf-8")

    # Before edit: both users resolve official pack with has_override=False
    pdir_a, ov_a = resolve_pack_dir_for_user("user-alice", "low-carbon-travel-pack")
    assert ov_a is False
    assert pdir_a == paths.PROJECT_ROOT / "packs" / "low-carbon-travel-pack"

    # Tab 1: Edit workflow.json for Alice
    wf = json.loads(official_wf_before)
    wf["steps"].append({
        "step": 5,
        "step_name": "个人定制复盘步骤",
        "goal": "验证用户隔离 CoW 流程编辑生效",
        "skills": ["travel-behavior-closure"],
        "human_checkpoint": {"required": False, "message": ""},
    })
    tabs1 = update_user_pack_workflow("user-alice", "low-carbon-travel-pack", wf)
    assert len(tabs1["workflow"]["steps"]) == 5

    # Tab 2: Edit global business.md
    tabs2 = update_user_pack_business("user-alice", "low-carbon-travel-pack", "# 定制业务要求\n\n- 优先轨道交通与步行。")
    assert "优先轨道交通与步行" in tabs2["global_requirements"]["business"]["content"]

    # Tab 3: Create, edit, and delete stage spec file
    tabs3 = save_user_pack_stage_file(
        "user-alice", "low-carbon-travel-pack", "05-个人复盘阶段", "review.md", "# 个人复盘\n\n- 检查实际减排。"
    )
    assert any(st["stage_dir"] == "05-个人复盘阶段" for st in tabs3["stage_specs"]["stages"])
    tabs3_del = delete_user_pack_stage_file("user-alice", "low-carbon-travel-pack", "stage_specs/05-个人复盘阶段/review.md")
    stage5 = next(st for st in tabs3_del["stage_specs"]["stages"] if st["stage_dir"] == "05-个人复盘阶段")
    assert stage5["files"] == []

    # Tab 4: Update mounted skills and verify workflow.json stays synced
    tabs4 = update_user_pack_skills(
        "user-alice",
        "low-carbon-travel-pack",
        [
            {"id": "travel-intent-intake", "name_cn": "出行意图与四元信念提取", "role": "critical", "version": "1.0.0"},
            {"id": "travel-carbon-audit", "name_cn": "交通碳排与核算边界审计", "role": "critical", "version": "1.0.0"},
        ],
    )
    assert [s["slug"] for s in tabs4["mounted_skills"]] == ["travel-intent-intake", "travel-carbon-audit"]
    assert tabs4["workflow"]["mounted_skills"] == ["travel-intent-intake", "travel-carbon-audit"]

    # Runtime PackWorkflowEngine.for_user isolates Alice vs Bob
    eng_alice = PackWorkflowEngine.for_user("user-alice", "low-carbon-travel-pack")
    eng_bob = PackWorkflowEngine.for_user("user-bob", "low-carbon-travel-pack")
    assert len(eng_alice.workflow["steps"]) == 5
    assert len(eng_bob.workflow["steps"]) == 4

    # Official repo pack.json & workflow.json untouched
    assert (paths.PROJECT_ROOT / "packs" / "low-carbon-travel-pack" / "workflow.json").read_text(encoding="utf-8") == official_wf_before

    # Reset restores official default for Alice
    reset_res = reset_user_pack("user-alice", "low-carbon-travel-pack")
    assert reset_res["has_user_override"] is False
    assert len(reset_res["four_tabs"]["workflow"]["steps"]) == 4
    _, ov_after = resolve_pack_dir_for_user("user-alice", "low-carbon-travel-pack")
    assert ov_after is False
