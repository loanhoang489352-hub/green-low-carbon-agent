"""Regression tests for the 5 real-world optimization fixes & Pack/Step/Harness/Loop/RSI trace (2027-01-01)."""
from __future__ import annotations

import threading
from pathlib import Path
from types import SimpleNamespace
import pytest


def test_html_travel_report_uses_independent_columns_no_blank_gap():
    tpl_path = Path("src/agent/templates/travel_plan_report.html")
    html = tpl_path.read_text(encoding="utf-8")
    assert '<div class="report-col-main">' in html
    assert '<div class="report-col-side">' in html
    assert '.report-col-main,.report-col-side{display:flex;flex-direction:column' in html


def test_single_unified_low_carbon_travel_and_no_host_first_shadowed(tmp_path, monkeypatch):
    import skill_market.installer as installer_mod
    import skill_market.store as store_mod
    from skill_market.catalog import SkillCatalog
    from skill_market.installer import SkillInstaller
    from skill_market.loader import get_package_loader
    from agent.skills import get_skill_executor
    from agent.skills.builtin import LowCarbonTravelSkill

    db_path = tmp_path / "market.db"
    pkg_dir = tmp_path / "packages"
    tmp_dir = tmp_path / "tmp"
    pkg_dir.mkdir()
    tmp_dir.mkdir()
    monkeypatch.setattr(store_mod, "SKILL_MARKET_DB", db_path)
    monkeypatch.setattr(installer_mod, "SKILL_MARKET_DIR", pkg_dir)
    monkeypatch.setattr(installer_mod, "SKILL_MARKET_TMP", tmp_dir)
    store_mod.init_schema()

    ex = get_skill_executor()
    existed = ex.get("low_carbon_travel") is not None
    if not existed:
        ex.register(LowCarbonTravelSkill())

    loader = get_package_loader()
    try:
        # 1. Unified single card in user-facing all_entries(scope="all")
        all_entries = SkillCatalog().all_entries(scope="all")
        travel_cards = [e for e in all_entries if e.get("name") in ("low_carbon_travel", "low-carbon-travel")]
        assert len(travel_cards) == 1, f"Expected single unified travel card, got {len(travel_cards)}"

        # 2. Installing real vetted local:skills/low-carbon-travel activates cleanly (no host_first_shadowed lockout!)
        inst = SkillInstaller()
        rec = inst.install("local:skills/low-carbon-travel", enabled=True)
        assert rec["enabled"] is True
        assert rec["effective_active"] is True
        assert rec["applied"].get("host_first_shadowed") is False
        assert rec["applied"].get("effective_active") is True

        # 3. Toggle off & on works cleanly
        off = inst.set_enabled("low-carbon-travel", False)
        assert off["enabled"] is False
        on = inst.set_enabled("low-carbon-travel", True)
        assert on["enabled"] is True
        assert on["effective_active"] is True
    finally:
        for pname in list(loader.loaded_packages()):
            loader.unload(pname, silent=True)
        if not existed:
            ex.unregister("low_carbon_travel")


def test_structured_trace_v2_pack_step_skills_harness_loop_rsi():
    from agent.execution_trace_v2 import build_structured_trace

    recorded = []
    class _FakeExpStore:
        def active_experiences(self, domain=None):
            return [{"title": "严寒天自动切换地铁优先"}]
        def record_failure(self, **kw):
            recorded.append(kw)

    # Pass case
    tr = build_structured_trace(
        intent="travel",
        tool_result={"routes": [{"type": "地铁"}]},
        raw_trace=[{"step": "memory"}, {"step": "tool"}],
        personalization={"harness_report": {"gates": {"g1": {"label": "真实路线核验", "passed": True}}, "repair_passes": 1}},
        experience_store=_FakeExpStore(),
    )
    assert tr["pack_id"] == "low-carbon-travel-pack"
    assert len(tr["steps"]) == 4
    assert any(s["slug"] == "low-carbon-travel" for s in tr["steps"][0]["skills"])
    assert tr["harness_summary"] == {"passed": 1, "total": 1}
    assert tr["loop_summary"]["attempts"] == 2 and tr["loop_summary"]["repaired"] is True
    assert tr["rsi"]["applied_experiences"] == ["严寒天自动切换地铁优先"]

    # Fail case -> records RSI failure attribution
    tr_fail = build_structured_trace(
        intent="energy",
        tool_result={"actions": []},
        personalization={"harness_report": {"gates": {"g1": {"label": "电价区间校验", "passed": False}}}},
        experience_store=_FakeExpStore(),
    )
    assert tr_fail["pack_id"] == "household-energy-pack"
    assert tr_fail["rsi"]["candidate_recorded"] is True
    assert len(recorded) == 1


def test_execute_run_propagates_locale_context_sources_and_structured_trace(tmp_path):
    from server.stream_runs import StreamRunStore, execute_run

    store = StreamRunStore(db_path=tmp_path / "runs.db")
    stream_id, _ = store.start_run(
        user_id="u-opt",
        client_run_id="c-opt-1",
        request={"message": "Plan a green trip", "locale": "en", "context_sources": ["kb_policy", "profile_domain"]},
    )
    captured = {}

    class _FakeAgent:
        def chat_enhanced(self, user_id, message, conversation_id, *, on_delta=None, locale=None, context_sources=None, **kw):
            captured["locale"] = locale
            captured["context_sources"] = context_sources
            if callable(on_delta):
                on_delta("Take subway line 1.")
            return SimpleNamespace(
                message="Take subway line 1.",
                conversation_id="conv-en-1",
                intent="travel",
                suggestions=[],
                knowledge_refs=[],
                timestamp="2027-01-01T23:00:00",
                recommendations=[],
                tool_result={"routes": [{"type": "subway"}]},
                personalization_info={},
                profile_updates={},
                trace=[],
            )

    execute_run(
        stream_id,
        "u-opt",
        {"message": "Plan a green trip", "locale": "en", "context_sources": ["kb_policy", "profile_domain"]},
        _FakeAgent(),
        threading.Event(),
        store=store,
    )
    assert captured["locale"] == "en"
    assert captured["context_sources"] == ["kb_policy", "profile_domain"]
    run = store.get_run(stream_id)
    assert run["result"]["structured_trace"]["pack_id"] == "low-carbon-travel-pack"


def test_user_workspace_skill_create_edit_zip_import_zip_slip_and_cross_user_isolation(tmp_path, monkeypatch):
    import io
    import zipfile
    import paths
    from skill_market.user_workspace import (
        UserWorkspaceError,
        create_user_pack,
        create_user_skill,
        delete_user_pack,
        delete_user_skill,
        import_user_skill_zip,
        list_user_packs,
        list_user_skills,
        save_user_pack_stage_file,
        save_user_skill_file,
        update_user_pack_business,
        update_user_pack_skills,
        update_user_pack_workflow,
    )

    monkeypatch.setattr(paths, "SKILL_MARKET_DIR", tmp_path / "market")

    # 1. Create & edit personal skill for Alice
    sk = create_user_skill("alice", slug="campus-bike", name_cn="校园骑行指南", description="校园内零碳骑行规划")
    assert sk["user_owned"] is True and sk["scripts_enabled"] is False
    saved = save_user_skill_file("alice", "campus-bike", "references/routes.md", "# 校内绿道\n- 东门到图书馆\n")
    assert saved["path"] == "references/routes.md"
    # Cross-user isolation: Bob must NOT see Alice's personal skill
    assert list_user_skills("bob") == []
    with pytest.raises(UserWorkspaceError):
        save_user_skill_file("bob", "campus-bike", "SKILL.md", "hijack")

    # 2. Valid .zip upload succeeds
    good_buf = io.BytesIO()
    with zipfile.ZipFile(good_buf, "w") as zf:
        zf.writestr("SKILL.md", "---\nname: zip-eco-guide\ndescription: Zip imported guide\n---\n\n# Zip Guide\n")
        zf.writestr("references/tip.md", "# Tip\n")
    imported = import_user_skill_zip("alice", "zip-eco-guide", good_buf.getvalue(), name_cn="压缩包导入技能")
    assert imported["name"] == "zip-eco-guide" and imported["scripts_enabled"] is False

    # 3. Malicious Zip Slip & forbidden scripts MUST be blocked
    evil_slip = io.BytesIO()
    with zipfile.ZipFile(evil_slip, "w") as zf:
        zf.writestr("../escape.txt", "pwn")
    with pytest.raises(UserWorkspaceError) as exc_slip:
        import_user_skill_zip("alice", "evil-slip", evil_slip.getvalue())
    assert exc_slip.value.code == "ZIP_SLIP"

    evil_script = io.BytesIO()
    with zipfile.ZipFile(evil_script, "w") as zf:
        zf.writestr("SKILL.md", "---\nname: evil-script\ndescription: bad\n---\nHi\n")
        zf.writestr("scripts/run.py", "import os; os.system('echo hi')")
    with pytest.raises(UserWorkspaceError) as exc_sc:
        import_user_skill_zip("alice", "evil-script", evil_script.getvalue())
    assert exc_sc.value.code == "FORBIDDEN_SCRIPT"

    # 4. Personal Pack create & 4-Tab edit (workflow, business, stage_specs, skills) + cross-user isolation
    pk = create_user_pack("alice", pack_id="my-travel-pack", name_cn="我的低碳出游包", clone_from="low-carbon-travel-pack")
    assert pk["user_owned"] is True and pk["editable"] is True
    assert list_user_packs("bob") == []
    wf = pk["four_tabs"]["workflow"]
    wf["name"] = "更新后的个人编排"
    t1 = update_user_pack_workflow("alice", "my-travel-pack", wf)
    assert t1["workflow"]["name"] == "更新后的个人编排"
    t2 = update_user_pack_business("alice", "my-travel-pack", "# 自定义业务要求\n- 优先高铁\n")
    assert "优先高铁" in t2["global_requirements"]["business"]["content"]
    t3 = save_user_pack_stage_file("alice", "my-travel-pack", "05-自定义阶段", "custom.md", "# 自定义规范\n")
    assert any("05-自定义阶段" in str(st) for st in t3["stage_specs"]["stages"])
    t4 = update_user_pack_skills("alice", "my-travel-pack", [{"id": "low-carbon-travel", "name_cn": "低碳出行规划"}])
    assert any(s.get("name") == "low-carbon-travel" for s in t4["mounted_skills"])

    # Cleanup delete
    delete_user_skill("alice", "campus-bike")
    delete_user_pack("alice", "my-travel-pack")
    assert all(s["name"] != "campus-bike" for s in list_user_skills("alice"))
    assert list_user_packs("alice") == []

