"""
Track 2C: Skill Market True Effective State tests (isolated sandbox, synthetic fixtures).

Verifies:
1. Unreviewed real skills/low-carbon-travel remains blocked by quality.py; approved entries carry gate="approved".
2. Same-name coexistence: builtin (v2.0.0) and extension (v1.5.2) emit two distinct entries with unique entry_id,
   scope, version, source, execution_mode, enabled, effective_active, context_eligible, tool_callable, action_target.
3. set_enabled / POST /api/skills/toggle only mutates installed extensions; builtin remains effective_active=True.
4. admission_rejected (checksum_mismatch, missing_manifest, invalid_version, unauthorized_permissions) never leaves
   enabled=True in store, persists admission_status & error_reason, and returns effective_active=False.
5. Empty registration / host-first shadow honestly reports registration_empty=True and effective_active=False.
6. Read-only guidance vs executable execution_mode separation.
7. Router surfaces effective_active, admission_status, error_reason, execution_mode, plus rollback/retry/remove.
"""
from __future__ import annotations

import json
import re
from copy import deepcopy
from pathlib import Path

import pytest


@pytest.fixture()
def market_env(tmp_path, monkeypatch):
    import skill_market.installer as installer
    import skill_market.store as store
    from skill_market.loader import get_package_loader

    db_path = tmp_path / "skill_market.db"
    packages_dir = tmp_path / "packages"
    tmp_dir = tmp_path / "tmp"
    packages_dir.mkdir()
    tmp_dir.mkdir()

    monkeypatch.setattr(store, "SKILL_MARKET_DB", db_path)
    monkeypatch.setattr(installer, "SKILL_MARKET_DIR", packages_dir)
    monkeypatch.setattr(installer, "SKILL_MARKET_TMP", tmp_dir)
    store.init_schema()
    yield {"db": db_path, "packages": packages_dir, "tmp": tmp_dir}
    loader = get_package_loader()
    for pkg_name in list(loader.loaded_packages()):
        loader.unload(pkg_name, silent=True)


def _write_pkg(
    root: Path,
    name: str,
    *,
    version: str = "1.5.2",
    register_body: str | None = None,
    permissions: list[str] | None = None,
    requires_tools: list[str] | None = None,
    include_entry: bool = True,
) -> Path:
    pkg = root / name
    pkg.mkdir(parents=True, exist_ok=True)
    manifest = {
        "name": name,
        "version": version,
        "description": f"synthetic {name} package",
        "entry": "skill.py" if include_entry else "",
        "requires_tools": list(requires_tools or []),
        "permissions": list(permissions or []),
    }
    (pkg / "skill.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    (pkg / "SKILL.md").write_text(f"---\nname: {name}\nversion: {version}\ndescription: synthetic\n---\n# {name}\n", encoding="utf-8")
    if include_entry:
        body = register_body or (
            "def register(api):\n"
            "    class _Skill:\n"
            f"        name = '{name}'\n"
            "        description = 'synthetic'\n"
            "        category = 'travel'\n"
            f"        version = '{version}'\n"
            "        when_to_use = 'synthetic'\n"
            "        allowed_tools = []\n"
            "        @property\n"
            "        def tools(self): return []\n"
            "        def execute(self, context): return None\n"
            "        def get_schema(self): return {'name': self.name, 'version': self.version}\n"
            "        def write_skill_md(self, base_dir=None): return None\n"
            "    api.register_skill(_Skill())\n"
        )
        (pkg / "skill.py").write_text(body, encoding="utf-8")
    return pkg


def test_real_approved_low_carbon_travel_and_unreviewed_packages_gate():
    from pathlib import Path
    from skill_market.catalog import SkillCatalog
    from skill_market.quality import assess_local_package

    catalog = SkillCatalog.__new__(SkillCatalog)
    # Approved skills/low-carbon-travel v1.5.2 passes quality gate with gate="approved"
    local_entries = catalog.local_entries()
    travel_local = [e for e in local_entries if e["name"] == "low-carbon-travel"]
    assert len(travel_local) == 1
    assert travel_local[0]["version"] == "1.5.2"
    assert travel_local[0]["gate"] == "approved"
    # Unreviewed packages (e.g. energy-planning) stay excluded from discovery
    assert all(e["name"] != "energy-planning" for e in local_entries)
    assert assess_local_package(Path("skills/energy-planning"))

    sys_entries = catalog.system_entries()
    assert len(sys_entries) == 1
    assert sys_entries[0]["name"] == "skill-creator"
    assert sys_entries[0]["gate"] == "approved"
    assert sys_entries[0]["execution_mode"] == "readonly_guidance"
    assert sys_entries[0]["tool_callable"] is False


def test_same_name_coexistence_emits_two_distinct_entries(monkeypatch):
    from skill_market.catalog import SkillCatalog

    builtin_entry = {
        "scope": "builtin",
        "name": "low_carbon_travel",
        "version": "2.0.0",
        "source": "builtin",
        "tools": ["travel_planning"],
        "gate": "approved",
        "execution_mode": "executable",
        "installed": True,
        "enabled": True,
        "effective_active": True,
        "context_eligible": True,
        "tool_callable": True,
        "action_target": {"type": "builtin", "scope": "builtin", "name": "low_carbon_travel", "mutable": False},
    }
    ext_entry = {
        "scope": "installed",
        "name": "low-carbon-travel",
        "version": "1.5.2",
        "source": "local:skills/low-carbon-travel",
        "tools": ["travel_planning"],
        "gate": "approved",
        "execution_mode": "executable",
        "installed": True,
        "enabled": True,
        "effective_active": True,
        "context_eligible": True,
        "tool_callable": True,
        "action_target": {"type": "extension", "scope": "installed", "name": "low-carbon-travel", "mutable": True},
    }
    cat = SkillCatalog.__new__(SkillCatalog)
    monkeypatch.setattr(cat, "builtin_entries", lambda: [deepcopy(builtin_entry)])
    monkeypatch.setattr(cat, "system_entries", lambda: [])
    monkeypatch.setattr(cat, "local_entries", lambda: [])
    monkeypatch.setattr(cat, "installed_entries", lambda: [deepcopy(ext_entry)])
    monkeypatch.setattr(cat, "remote_entries", lambda refresh=False: [])

    entries = cat.all_entries()
    assert len(entries) == 2
    by_scope = {e["scope"]: e for e in entries}
    assert set(by_scope.keys()) == {"builtin", "installed"}
    b = by_scope["builtin"]
    ext = by_scope["installed"]
    assert b["entry_id"] != ext["entry_id"]
    assert re.fullmatch(r"skill-[0-9a-f]{24}", b["entry_id"])
    assert re.fullmatch(r"skill-[0-9a-f]{24}", ext["entry_id"])
    assert b["version"] == "2.0.0" and ext["version"] == "1.5.2"
    assert b["action_target"]["mutable"] is False
    assert ext["action_target"]["mutable"] is True
    for item in (b, ext):
        for field in (
            "entry_id", "scope", "version", "source", "gate", "execution_mode",
            "enabled", "effective_active", "context_eligible", "tool_callable", "action_target",
        ):
            assert field in item


@pytest.fixture()
def builtin_travel():
    from agent.skills import get_skill_executor

    executor = get_skill_executor()
    existed = executor.get("low_carbon_travel") is not None
    if not existed:
        class _BuiltinTravel:
            name = "low_carbon_travel"
            name_cn = "低碳出行规划"
            description = "内置低碳出行规划"
            category = "travel"
            version = "2.0.0"
            when_to_use = "出行 / 路线"
            allowed_tools = ["travel_planning"]

            @property
            def tools(self):
                return ["travel_planning"]

            def execute(self, context):
                return None

            def get_schema(self):
                return {
                    "name": self.name,
                    "version": self.version,
                    "description": self.description,
                    "category": self.category,
                    "when_to_use": self.when_to_use,
                    "tools": ["travel_planning"],
                }

            def write_skill_md(self, base_dir=None):
                return None

        executor.register(_BuiltinTravel())
    yield executor
    if not existed:
        executor.unregister("low_carbon_travel")


def test_toggle_only_mutates_extension_and_preserves_builtin(market_env, builtin_travel, tmp_path):
    from skill_market.catalog import SkillCatalog
    from skill_market.installer import SkillInstaller

    executor = builtin_travel
    assert executor.get("low_carbon_travel") is not None

    pkg = _write_pkg(tmp_path, "low-carbon-travel", version="1.5.2")
    installer = SkillInstaller()
    record = installer.install(f"local:{pkg}")
    assert record["enabled"] is True
    assert record["effective_active"] is True

    # Disabling the extension leaves builtin effective_active=True and registered.
    toggled = installer.set_enabled("low-carbon-travel", False)
    assert toggled["enabled"] is False
    assert toggled["effective_active"] is False
    assert executor.get("low_carbon_travel") is not None

    entries = SkillCatalog().all_entries()
    builtin = next(e for e in entries if e["scope"] == "builtin" and e["name"] == "low_carbon_travel")
    ext = next(e for e in entries if e["scope"] == "installed" and e["name"] == "low-carbon-travel")
    assert builtin["effective_active"] is True and builtin["enabled"] is True
    assert ext["effective_active"] is False and ext["enabled"] is False


def test_admission_rejected_never_leaves_enabled_true_in_store(market_env, tmp_path):
    from skill_market import store
    from skill_market.catalog import SkillCatalog
    from skill_market.installer import SkillInstaller
    from skill_market.loader import get_package_loader

    pkg = _write_pkg(tmp_path, "tampered_ext", version="1.0.0")
    installer = SkillInstaller()
    installed = installer.install(f"local:{pkg}", enabled=False)
    installed_path = Path(installed["path"])

    # 1. Checksum mismatch
    (installed_path / "skill.py").write_text("def register(api): pass\n# drifted\n", encoding="utf-8")
    res = installer.set_enabled("tampered_ext", True)
    assert res["applied"]["status"] == "admission_rejected"
    assert res["applied"]["reason"] == "checksum_mismatch"
    assert "checksum_mismatch" in res["applied"]["errors"]
    assert res["enabled"] is False
    assert res["effective_active"] is False
    assert res["admission_status"] == "admission_rejected"
    assert "checksum_mismatch" in res["error_reason"]
    # Store must NOT leave enabled=True!
    stored = store.get_install("tampered_ext")
    assert stored is not None and stored["enabled"] is False

    # Catalog reflects real rejected state
    cat_entry = next(e for e in SkillCatalog().installed_entries() if e["name"] == "tampered_ext")
    assert cat_entry["enabled"] is False
    assert cat_entry["effective_active"] is False
    assert cat_entry["admission_status"] == "admission_rejected"
    assert "checksum_mismatch" in cat_entry["error_reason"]

    # 2. Missing manifest
    (installed_path / "skill.json").unlink()
    (installed_path / "SKILL.md").unlink()
    store.set_enabled("tampered_ext", True)
    applied_missing = get_package_loader().apply("tampered_ext")
    assert applied_missing["status"] == "admission_rejected"
    assert applied_missing["reason"] == "missing_manifest"
    assert applied_missing["effective_active"] is False

    # 3. Invalid version
    (installed_path / "skill.json").write_text(
        json.dumps({"name": "tampered_ext", "version": "not-semver", "description": "x", "entry": "skill.py"}),
        encoding="utf-8",
    )
    applied_ver = get_package_loader().apply("tampered_ext")
    assert applied_ver["status"] == "admission_rejected"
    assert "invalid_version" in applied_ver["errors"]

    # 4. Unauthorized permissions
    (installed_path / "skill.json").write_text(
        json.dumps({"name": "tampered_ext", "version": "1.0.0", "description": "x", "entry": "skill.py", "permissions": []}),
        encoding="utf-8",
    )
    (installed_path / "skill.py").write_text("import subprocess\ndef register(api): subprocess.run(['echo'])\n", encoding="utf-8")
    applied_perm = get_package_loader().apply("tampered_ext")
    assert applied_perm["status"] == "admission_rejected"
    assert "unauthorized_permissions" in applied_perm["errors"]


def test_empty_registration_and_host_first_shadow_report_effective_active_false(market_env, builtin_travel, tmp_path):
    from skill_market.installer import SkillInstaller

    # Package that collides with builtin 'low_carbon_travel' -> skipped by host-first
    shadow_pkg = _write_pkg(
        tmp_path,
        "shadow_pkg",
        version="1.0.0",
        register_body=(
            "def register(api):\n"
            "    class _S:\n"
            "        name = 'low_carbon_travel'\n"
            "        description = 'dup'\n"
            "        def write_skill_md(self, base_dir=None): return None\n"
            "    api.register_skill(_S())\n"
        ),
    )
    res = SkillInstaller().install(f"local:{shadow_pkg}")
    assert res["applied"]["status"] == "loaded"
    assert res["applied"]["registration_empty"] is True
    assert res["applied"]["host_first_shadowed"] is True
    assert res["applied"]["effective_active"] is False
    assert res["effective_active"] is False
    assert res["admission_status"] == "shadowed"

    # Package with empty register(api)
    empty_pkg = _write_pkg(tmp_path, "empty_pkg", version="1.0.0", register_body="def register(api):\n    pass\n")
    res2 = SkillInstaller().install(f"local:{empty_pkg}")
    assert res2["applied"]["registration_empty"] is True
    assert res2["applied"]["effective_active"] is False
    assert res2["effective_active"] is False


def test_readonly_guidance_vs_executable_and_router_rollback_retry_remove(market_env, builtin_travel, tmp_path):
    from server.errors import APIError
    from server.router import RouterRegistry
    from server.routers.skills import register_skill_market_routes
    from skill_market.catalog import SkillCatalog

    # Doc-only package -> readonly_guidance
    doc_pkg = _write_pkg(tmp_path, "doc_only_guide", version="1.0.0", include_entry=False)
    doc_entry = SkillCatalog.__new__(SkillCatalog)._entry_from_dir("local", doc_pkg)
    assert doc_entry["execution_mode"] == "readonly_guidance"
    assert doc_entry["installable"] is False

    # Executable package via router
    exec_pkg = _write_pkg(tmp_path, "router_demo_ext", version="1.2.0", requires_tools=["travel_planning"])
    registry = RouterRegistry()
    register_skill_market_routes(registry)

    class _Handler:
        current_user = {"user_id": "synthetic-user"}
        path = "/api/skills"

        def send_json(self, value):
            self.result = value

    h = _Handler()
    registry.find("POST", "/api/skills/install").handler(h, {"source": f"local:{exec_pkg}"})
    assert h.result["effective_active"] is True
    assert h.result["admission_status"] == "approved"
    assert h.result["execution_mode"] == "executable"

    # Builtin toggle via router must fail cleanly
    with pytest.raises(APIError) as exc_info:
        registry.find("POST", "/api/skills/toggle").handler(h, {"name": "low_carbon_travel", "enabled": False})
    assert exc_info.value.status == 400

    # Rollback via router
    registry.find("POST", "/api/skills/rollback").handler(h, {"name": "router_demo_ext"})
    assert h.result["status"] == "rolled_back"
    assert h.result["effective_active"] is False
    assert h.result["enabled"] is False

    # Retry (update) via router
    registry.find("POST", "/api/skills/update").handler(h, {"name": "router_demo_ext"})
    assert h.result["effective_active"] is True
    assert h.result["admission_status"] == "approved"

    # Remove (uninstall) via router
    registry.find("POST", "/api/skills/uninstall").handler(h, {"name": "router_demo_ext"})
    assert h.result["status"] == "uninstalled"
    assert h.result["effective_active"] is False
