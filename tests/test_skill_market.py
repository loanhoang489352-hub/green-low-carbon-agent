"""
技能市场(Skill Market)测试

覆盖:
1. 清单解析(skill.json / SKILL.md front-matter)与校验
2. 静态安全扫描:危险调用被拦下,正常代码不误报
3. 安装/卸载/启停/自检全链路(本地包)
4. 未声明权限 → 拒绝安装;zip-slip → 拒绝解压
5. 目录搜索与来源聚合
"""
from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))

import pytest


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------
@pytest.fixture()
def market_env(tmp_path, monkeypatch):
    """把技能市场的落盘位置指向临时目录,避免污染真实 data/。"""
    import skill_market.installer as installer
    import skill_market.store as store

    db_path = tmp_path / "skill_market.db"
    packages_dir = tmp_path / "packages"
    tmp_dir = tmp_path / "tmp"
    packages_dir.mkdir()
    tmp_dir.mkdir()

    monkeypatch.setattr(store, "SKILL_MARKET_DB", db_path)
    monkeypatch.setattr(installer, "SKILL_MARKET_DIR", packages_dir)
    monkeypatch.setattr(installer, "SKILL_MARKET_TMP", tmp_dir)
    store.init_schema()
    return {"db": db_path, "packages": packages_dir, "tmp": tmp_dir}


def _write_package(root: Path, name: str, *, entry: str = "skill.py", manifest: dict | None = None,
                   extra_files: dict | None = None) -> Path:
    pkg = root / name
    pkg.mkdir(parents=True, exist_ok=True)
    payload = manifest or {
        "name": name,
        "version": "1.0.0",
        "description": f"{name} 测试包",
        "entry": entry,
        "requires_tools": [],
        "permissions": [],
    }
    (pkg / "skill.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    (pkg / entry).write_text(
        "def register(api):\n"
        "    class _Skill:\n"
        "        name = '%s'\n"
        "        description = 'test'\n"
        "        category = 'general'\n"
        "        version = '1.0.0'\n"
        "        when_to_use = 'test'\n"
        "        allowed_tools = []\n"
        "        @property\n"
        "        def tools(self):\n"
        "            return []\n"
        "        def execute(self, context):\n"
        "            return None\n"
        "        def get_schema(self):\n"
        "            return {'name': self.name}\n"
        "        def write_skill_md(self, base_dir=None):\n"
        "            return None\n"
        "    api.register_skill(_Skill())\n" % name,
        encoding="utf-8",
    )
    for rel, content in (extra_files or {}).items():
        target = pkg / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    return pkg


def test_force_cannot_install_undeclared_execution(market_env, tmp_path):
    from skill_market.installer import SkillInstaller, InstallError
    from skill_market import store

    package = _write_package(tmp_path, 'unsafe_force')
    (package / 'skill.py').write_text('import os\nos.system("synthetic")\ndef register(api): pass\n', encoding='utf-8')
    with pytest.raises(InstallError):
        SkillInstaller().install(str(package), force=True)
    assert store.get_install('unsafe_force') is None


def test_enabled_package_drift_is_rejected_before_import(market_env, tmp_path):
    from skill_market.installer import SkillInstaller
    from skill_market.loader import get_package_loader

    package = _write_package(tmp_path, 'drift_guard')
    installed = SkillInstaller().install(str(package), enabled=False)
    marker = tmp_path / 'executed.txt'
    path = Path(installed['path']) / 'skill.py'
    path.write_text("from pathlib import Path\nPath(" + repr(str(marker)) + ").write_text('bad')\n", encoding='utf-8')
    from skill_market import store
    store.set_enabled('drift_guard', True)
    result = get_package_loader().apply('drift_guard')
    assert result['status'] == 'admission_rejected'
    assert not marker.exists()


# ---------------------------------------------------------------------------
# 清单
# ---------------------------------------------------------------------------
def test_manifest_from_skill_json(tmp_path):
    from skill_market.manifest import SkillManifest

    pkg = _write_package(tmp_path, "demo")
    manifest = SkillManifest.from_dir(pkg)
    assert manifest.name == "demo"
    assert manifest.version == "1.0.0"
    assert manifest.entry == "skill.py"
    assert manifest.validate() == []


def test_manifest_from_skill_md_frontmatter(tmp_path):
    from skill_market.manifest import SkillManifest

    pkg = tmp_path / "mdpkg"
    pkg.mkdir()
    (pkg / "SKILL.md").write_text(
        "---\n"
        "name: mdpkg\n"
        "version: 2.1.0\n"
        "description: 来自 SKILL.md 的技能\n"
        "when_to_use: 测试 / demo\n"
        "allowed_tools:\n"
        "  - travel_planning\n"
        "---\n\n# 标题\n",
        encoding="utf-8",
    )
    manifest = SkillManifest.from_dir(pkg)
    assert manifest.name == "mdpkg"
    assert manifest.version == "2.1.0"
    assert manifest.requires_tools == ["travel_planning"]
    assert manifest.validate() == []


def test_manifest_validate_rejects_bad_name(tmp_path):
    from skill_market.manifest import SkillManifest

    manifest = SkillManifest.from_dict({
        "name": "Bad Name!", "version": "1.0.0", "description": "x"
    })
    errors = manifest.validate()
    assert any("name" in e for e in errors)


def test_manifest_missing_files_raises(tmp_path):
    from skill_market.manifest import ManifestError, SkillManifest

    with pytest.raises(ManifestError):
        SkillManifest.from_dir(tmp_path)


# ---------------------------------------------------------------------------
# 安全扫描
# ---------------------------------------------------------------------------
def test_safety_scan_blocks_dynamic_exec():
    from skill_market.safety import scan_source

    report = scan_source("def f(x):\n    return eval(x)\n", "evil.py")
    assert any(f.rule == "dynamic-eval" for f in report)
    assert any(f.permission == "eval:dynamic" for f in report)


def test_safety_scan_blocks_process_and_network():
    from skill_market.safety import scan_source

    report = scan_source(
        "import subprocess\nimport requests\n"
        "def f():\n"
        "    subprocess.run(['ls'])\n"
        "    requests.get('https://example.com')\n",
        "evil.py",
    )
    permissions = {f.permission for f in report}
    assert "process:spawn" in permissions
    assert "network:outbound" in permissions


def test_safety_scan_allows_ordinary_code():
    from skill_market.safety import scan_source

    findings = scan_source(
        "import re\nimport json\n"
        "PATTERN = re.compile(r'a+b')\n"
        "def f(text):\n"
        "    return PATTERN.search(text) and json.dumps({'ok': True})\n",
        "good.py",
    )
    assert [f for f in findings if f.severity == "block"] == []


def test_unauthorized_reports_only_undeclared():
    from skill_market.safety import scan_source, unauthorized

    report = scan_source("import subprocess\nsubprocess.run(['ls'])\n", "x.py")
    assert unauthorized(report, []) != []
    assert unauthorized(report, ["process:spawn"]) == []


# ---------------------------------------------------------------------------
# 安装全链路
# ---------------------------------------------------------------------------
def test_install_registers_skill_and_uninstall_reverts(market_env, tmp_path):
    from skill_market.installer import SkillInstaller
    from agent.skills import get_skill_executor

    pkg = _write_package(tmp_path, "demo_skill")
    installer = SkillInstaller()
    record = installer.install(f"local:{pkg}")
    assert record["name"] == "demo_skill"
    assert record["applied"]["status"] == "loaded"
    assert "demo_skill" in get_skill_executor().list_all()

    installer.uninstall("demo_skill")
    assert "demo_skill" not in get_skill_executor().list_all()


def test_install_rejects_undeclared_permission(market_env, tmp_path):
    from skill_market.installer import InstallError, SkillInstaller

    pkg = _write_package(tmp_path, "risky", extra_files={
        "helper.py": "import subprocess\ndef go():\n    subprocess.run(['ls'])\n"
    })
    with pytest.raises(InstallError) as exc:
        SkillInstaller().install(f"local:{pkg}")
    assert "权限" in str(exc.value) or "敏感能力" in str(exc.value)


def test_install_force_allows_declared_permission(market_env, tmp_path):
    from skill_market.installer import SkillInstaller

    pkg = _write_package(tmp_path, "risky_ok", manifest={
        "name": "risky_ok", "version": "1.0.0", "description": "声明了进程权限",
        "entry": "skill.py", "permissions": ["process:spawn"],
    }, extra_files={
        "helper.py": "import subprocess\ndef go():\n    subprocess.run(['ls'])\n"
    })
    record = SkillInstaller().install(f"local:{pkg}")
    assert record["name"] == "risky_ok"


def test_install_rejects_zip_slip(market_env, tmp_path):
    from skill_market.installer import InstallError, SkillInstaller

    archive = tmp_path / "evil.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("../escaped.py", "x = 1\n")
        zf.writestr("skill.json", json.dumps({
            "name": "evil", "version": "1.0.0", "description": "x", "entry": "skill.py"
        }))
    with pytest.raises(InstallError):
        SkillInstaller().install(f"url:file://{archive.as_posix()}")


def test_toggle_disables_installed_skill(market_env, tmp_path):
    from skill_market.installer import SkillInstaller
    from agent.skills import get_skill_executor

    pkg = _write_package(tmp_path, "toggle_skill")
    installer = SkillInstaller()
    installer.install(f"local:{pkg}")
    assert "toggle_skill" in get_skill_executor().list_all()

    installer.set_enabled("toggle_skill", False)
    assert "toggle_skill" not in get_skill_executor().list_all()

    installer.set_enabled("toggle_skill", True)
    assert "toggle_skill" in get_skill_executor().list_all()


def test_doctor_reports_missing_dependency(market_env, tmp_path):
    from skill_market.doctor import doctor_all
    from skill_market.installer import SkillInstaller

    pkg = _write_package(tmp_path, "needs_tool", manifest={
        "name": "needs_tool", "version": "1.0.0", "description": "依赖宿主工具",
        "entry": "skill.py", "requires_tools": ["travel_planning"],
    })
    SkillInstaller().install(f"local:{pkg}")
    report = doctor_all()
    assert report["checked"] >= 1
    entry = next(p for p in report["packages"] if p["name"] == "needs_tool")
    assert entry["ok"] is True
    assert "travel_planning" in entry["missing_tools"]


def test_doctor_flags_checksum_drift(market_env, tmp_path):
    from skill_market.doctor import doctor_check
    from skill_market.installer import SkillInstaller

    pkg = _write_package(tmp_path, "drift_skill")
    SkillInstaller().install(f"local:{pkg}")
    (pkg / "skill.py").write_text("# 被人手改过\n", encoding="utf-8")
    # 改的是源目录,安装目录另算;直接改安装目录里的文件
    from skill_market import store

    record = store.get_install("drift_skill")
    installed_file = Path(record["path"]) / "skill.py"
    installed_file.write_text("# tampered\n", encoding="utf-8")
    check = doctor_check("drift_skill", record)
    assert check["checksum_ok"] is False
    assert any("不一致" in w for w in check["warnings"])


# ---------------------------------------------------------------------------
# 目录
# ---------------------------------------------------------------------------
def test_catalog_search_finds_by_keyword(market_env, tmp_path):
    from skill_market.catalog import SkillCatalog
    from skill_market.installer import SkillInstaller

    pkg = _write_package(tmp_path, "carbon_trip", manifest={
        "name": "carbon_trip", "version": "1.0.0",
        "description": "计算通勤碳排放并推荐低碳路线",
        "entry": "skill.py", "tags": ["carbon"],
    })
    SkillInstaller().install(f"local:{pkg}")
    catalog = SkillCatalog()
    hits = catalog.search("碳排放", scope="installed")
    assert any(hit["name"] == "carbon_trip" for hit in hits)


def test_catalog_includes_installed_scope(market_env, tmp_path):
    from skill_market.catalog import SkillCatalog
    from skill_market.installer import SkillInstaller

    pkg = _write_package(tmp_path, "installed_one")
    SkillInstaller().install(f"local:{pkg}")
    entries = SkillCatalog().all_entries(scope="installed")
    assert any(e["name"] == "installed_one" for e in entries)


# ---------------------------------------------------------------------------
# 仓库内的第一方技能包
# ---------------------------------------------------------------------------
def test_first_party_travel_package_is_valid():
    from skill_market.manifest import SkillManifest
    from skill_market.safety import scan_package, unauthorized

    pkg = PROJECT_ROOT / "skills" / "low-carbon-travel"
    assert pkg.is_dir(), "第一方低碳出行技能包缺失"
    manifest = SkillManifest.from_dir(pkg)
    assert manifest.name == "low-carbon-travel"
    assert manifest.validate() == []
    assert "travel_planning" in manifest.requires_tools

    report = scan_package(pkg)
    assert unauthorized(report, manifest.permissions) == []
