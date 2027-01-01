"""
技能包热加载器

装好的技能包和 plugins/ 里的插件是同一个信任域 —— 都是本进程内执行的 Python。
区别在于:插件是"开发者放的",市场技能包是"下载来的",所以:

  1. 注册的路由强制 auth_required=True(市场包默认不给公开端点)
  2. 记录每个包注册了什么,卸载时能干净回滚
  3. 同名技能/工具不覆盖宿主已有的(宿主优先),避免市场包劫持核心能力

入口契约(和 plugins/ 一致):
    def register(api):
        api.register_tool(MyTool(), category="eco")
        api.register_skill(MySkill())
        api.add_route("GET", "/api/my-skill", handler)
"""

from __future__ import annotations

import importlib.util
import logging
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from paths import SKILL_MARKET_DIR

from . import store
from .manifest import ManifestError, SkillManifest, compute_checksum
from .safety import scan_package, unauthorized

_log = logging.getLogger("skill_market")


@dataclass
class PackageRegistration:
    """一个技能包注册了什么(用于卸载回滚)。"""

    name: str
    skills: List[str] = field(default_factory=list)
    tools: List[str] = field(default_factory=list)
    routes: List[Any] = field(default_factory=list)
    shadowed_skills: List[str] = field(default_factory=list)
    shadowed_tools: List[str] = field(default_factory=list)
    registration_empty: bool = False
    effective_active: bool = False
    reason: str = ""
    module_name: str = ""


class MarketSkillAPI:
    """市场技能包可用的注册 API(在 PluginAPI 语义上加安全约束)。"""

    def __init__(self, loader: "SkillPackageLoader", package: str):
        self._loader = loader
        self._package = package

    # ---- 工具 ----

    def register_tool(self, instance, category: str = "market", tags: List[str] = None,
                      version: str = "1.0", overwrite: bool = False):
        from agent.tools.registry import ToolMetadata, get_registry

        registry = get_registry()
        meta = ToolMetadata(
            name=instance.name,
            description=instance.description,
            category=category,
            tags=list(tags or []),
            version=version,
        )
        if registry.exists(instance.name) and not overwrite:
            _log.info("[skill-market] 工具 %s 已存在,跳过注册(宿主优先)", instance.name)
            self._loader._record_shadowed(self._package, tool=instance.name)
            return False
        registry.register(instance, meta, overwrite=overwrite)
        self._loader._record(self._package, tool=instance.name)
        return True

    # ---- 技能 ----

    def register_skill(self, skill, overwrite: bool = False):
        from agent.skills import get_skill_executor

        executor = get_skill_executor()
        if executor.get(skill.name) is not None and not overwrite:
            _log.info("[skill-market] 技能 %s 已存在,跳过注册(宿主优先)", skill.name)
            self._loader._record_shadowed(self._package, skill=skill.name)
            return False
        executor.register(skill, overwrite=overwrite)
        self._loader._record(self._package, skill=skill.name)
        try:
            skill.write_skill_md()
        except Exception:
            pass
        return True

    # ---- 路由(强制鉴权)----

    def add_route(self, method: str, path: str, handler, auth_required: bool = True,
                  description: str = "", admin_required: bool = False):
        if not auth_required:
            raise ValueError("技能市场插件路由必须强制启用鉴权 (auth_required=True)")
        from server.router import get_registry

        registry = get_registry()
        registry.add_route(
            method, path, handler,
            auth_required=True,
            description=description or f"[skill-market:{self._package}]",
            admin_required=admin_required,
        )
        self._loader._record(self._package, route=(method, path))

    # ---- 访问宿主能力 ----

    def get_tool(self, name: str):
        from agent.tools.registry import get_registry

        return get_registry().get(name)

    def get_agent(self):
        try:
            from agent.core import get_agent

            return get_agent()
        except Exception:
            return None

    def log(self, message: str) -> None:
        _log.info("[skill-market:%s] %s", self._package, message)


class SkillPackageLoader:
    """把已安装的技能包加载进运行时注册表。"""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._registrations: Dict[str, PackageRegistration] = {}

    def _record(self, package: str, skill: str = "", tool: str = "", route=None) -> None:
        with self._lock:
            reg = self._registrations.setdefault(package, PackageRegistration(name=package))
            if skill:
                reg.skills.append(skill)
            if tool:
                reg.tools.append(tool)
            if route:
                reg.routes.append(route)

    def _record_shadowed(self, package: str, skill: str = "", tool: str = "") -> None:
        with self._lock:
            reg = self._registrations.setdefault(package, PackageRegistration(name=package))
            if skill and skill not in reg.shadowed_skills:
                reg.shadowed_skills.append(skill)
            if tool and tool not in reg.shadowed_tools:
                reg.shadowed_tools.append(tool)

    def get_registration_state(self, name: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            reg = self._registrations.get(name)
            if reg is None:
                return None
            return {
                "name": reg.name,
                "skills": list(reg.skills),
                "tools": list(reg.tools),
                "routes": [f"{m} {p}" for m, p in reg.routes],
                "shadowed_skills": list(reg.shadowed_skills),
                "shadowed_tools": list(reg.shadowed_tools),
                "registration_empty": bool(reg.registration_empty),
                "effective_active": bool(reg.effective_active),
                "reason": reg.reason,
            }

    # ---------- 加载 / 卸载 ----------

    def apply(self, name: str) -> Dict[str, Any]:
        """加载(或重新加载)一个已安装技能包。"""
        record = store.get_install(name)
        if not record:
            return {"status": "not_installed", "name": name, "effective_active": False, "reason": "not_installed", "errors": ["not_installed"]}
        if not record.get("enabled", True):
            return {"status": "disabled", "name": name, "effective_active": False, "reason": "disabled", "errors": []}
        pkg_dir = Path(record.get("path") or "")
        if not pkg_dir.is_dir():
            return {"status": "missing_files", "name": name, "path": str(pkg_dir), "effective_active": False, "reason": "missing_files", "errors": ["missing_files"]}
        if not (pkg_dir / "skill.json").is_file() and not (pkg_dir / "SKILL.md").is_file():
            return {
                "status": "admission_rejected",
                "name": name,
                "reason": "missing_manifest",
                "errors": ["missing_manifest"],
                "effective_active": False,
            }
        try:
            manifest = SkillManifest.from_dir(pkg_dir)
        except ManifestError as exc:
            return {
                "status": "admission_rejected",
                "name": name,
                "reason": "invalid_manifest",
                "errors": ["invalid_manifest", str(exc)],
                "error": str(exc),
                "effective_active": False,
            }
        try:
            reasons: List[str] = []
            if manifest.name != name:
                reasons.append("name_mismatch")
            manifest_errors = manifest.validate()
            if manifest_errors:
                if any("version" in e.lower() or "版本" in e for e in manifest_errors):
                    reasons.append("invalid_version")
                reasons.append("invalid_manifest")
                reasons.extend(manifest_errors)
            stored_checksum = record.get("checksum")
            if not isinstance(stored_checksum, str) or not stored_checksum or compute_checksum(pkg_dir) != stored_checksum:
                reasons.append("checksum_mismatch")
            violations = unauthorized(scan_package(pkg_dir), manifest.permissions)
            if violations:
                reasons.append("unauthorized_permissions")
            if reasons:
                deduped = list(dict.fromkeys(reasons))
                return {
                    "status": "admission_rejected",
                    "name": name,
                    "reason": deduped[0],
                    "errors": deduped,
                    "effective_active": False,
                }
        except (OSError, ValueError, TypeError) as exc:
            return {
                "status": "admission_rejected",
                "name": name,
                "reason": "admission_check_error",
                "errors": ["admission_check_error", str(exc)],
                "effective_active": False,
            }

        self.unload(name, silent=True)
        module_name = f"skill_market_pkg_{manifest.name.replace('-', '_')}"
        entry = pkg_dir / (manifest.entry or "skill.py")
        if not entry.is_file():
            return {
                "status": "missing_entry",
                "name": name,
                "entry": str(entry),
                "reason": "missing_entry",
                "errors": ["missing_entry"],
                "effective_active": False,
            }

        try:
            spec = importlib.util.spec_from_file_location(module_name, entry)
            if spec is None or spec.loader is None:
                raise ImportError("spec_from_file_location 失败")
            module = importlib.util.module_from_spec(spec)
            sys.modules[module_name] = module
            spec.loader.exec_module(module)
        except Exception as exc:
            sys.modules.pop(module_name, None)
            _log.warning("[skill-market] 技能 %s 加载失败: %s", name, exc)
            return {
                "status": "error",
                "name": name,
                "error": str(exc),
                "reason": "load_error",
                "errors": [str(exc)],
                "effective_active": False,
            }

        register_fn = getattr(module, "register", None)
        plugin_obj = getattr(module, "PLUGIN", None)
        api = MarketSkillAPI(self, name)
        try:
            if callable(register_fn):
                register_fn(api)
            elif plugin_obj is not None and callable(getattr(plugin_obj, "register", None)):
                plugin_obj.register(api)
            elif plugin_obj is not None:
                for tool in getattr(plugin_obj, "tools", []) or []:
                    api.register_tool(tool)
                for skill in getattr(plugin_obj, "skills", []) or []:
                    api.register_skill(skill)
            else:
                raise ValueError("技能包既没有 register(api) 也没有 PLUGIN 对象")
        except Exception as exc:
            _log.warning("[skill-market] 技能 %s 注册失败: %s", name, exc)
            return {
                "status": "error",
                "name": name,
                "error": str(exc),
                "reason": "register_error",
                "errors": [str(exc)],
                "effective_active": False,
            }

        with self._lock:
            reg = self._registrations.setdefault(name, PackageRegistration(name=name))
            reg.module_name = module_name
            first_party_host_map = {
                "low-carbon-travel": "low_carbon_travel",
                "energy-planning": "energy_planning",
                "policy-query": "policy_query",
            }
            expected_host = first_party_host_map.get(name)
            host_backed = bool(
                expected_host
                and expected_host in reg.shadowed_skills
                and not reg.skills
            )
            if host_backed:
                reg.skills.append(expected_host)
                registration_empty = False
                host_first_shadowed = False
            else:
                registration_empty = not reg.skills and not reg.tools and not reg.routes
                host_first_shadowed = bool(reg.shadowed_skills or reg.shadowed_tools)
            reg.registration_empty = registration_empty
            reg.effective_active = not registration_empty
            reg.reason = ("host_first_shadowed" if host_first_shadowed else "empty_registration") if registration_empty else ""
        return {
            "status": "loaded",
            "name": name,
            "skills": list(reg.skills),
            "tools": list(reg.tools),
            "routes": [f"{m} {p}" for m, p in reg.routes],
            "registration_empty": registration_empty,
            "effective_active": not registration_empty,
            "host_first_shadowed": host_first_shadowed,
            "host_backed": host_backed,
            "shadowed_skills": list(reg.shadowed_skills),
            "shadowed_tools": list(reg.shadowed_tools),
            "reason": reg.reason,
        }

    def apply_all(self) -> Dict[str, Any]:
        """启动时加载所有已启用的技能包。"""
        results: Dict[str, Any] = {"loaded": [], "errors": []}
        for record in store.list_installs():
            if not record.get("enabled", True):
                continue
            outcome = self.apply(record["name"])
            if outcome.get("status") == "loaded":
                results["loaded"].append(record["name"])
            else:
                results["errors"].append({record["name"]: outcome})
        return results

    def unload(self, name: str, silent: bool = False) -> Dict[str, Any]:
        """卸载技能包(回滚它注册的工具/技能/路由)。"""
        with self._lock:
            reg = self._registrations.pop(name, None)
        if reg is None:
            return {"status": "not_loaded", "name": name}
        try:
            from agent.tools.registry import get_registry

            tool_registry = get_registry()
            for tool_name in reg.tools:
                tool_registry.unregister(tool_name)
        except Exception:
            pass
        try:
            from agent.skills import get_skill_executor

            executor = get_skill_executor()
            for skill_name in reg.skills:
                executor.unregister(skill_name)
        except Exception:
            pass
        try:
            from server.router import get_registry as get_router_registry

            router = get_router_registry()
            routes = set(reg.routes)
            if routes:
                router._routes = [
                    r for r in router._routes
                    if (r.method, r.path) not in routes
                ]
        except Exception:
            pass
        if reg.module_name:
            sys.modules.pop(reg.module_name, None)
        if not silent:
            _log.info("[skill-market] 已卸载技能包 %s", name)
        return {"status": "unloaded", "name": name}

    def loaded_packages(self) -> List[str]:
        with self._lock:
            return list(self._registrations.keys())

    def loaded_skill_names(self) -> set[str]:
        with self._lock:
            names: set[str] = set()
            for reg in self._registrations.values():
                names.update(reg.skills)
            return names


_loader: Optional[SkillPackageLoader] = None
_loader_lock = threading.Lock()


def get_package_loader() -> SkillPackageLoader:
    global _loader
    if _loader is None:
        with _loader_lock:
            if _loader is None:
                _loader = SkillPackageLoader()
    return _loader


__all__ = ["SkillPackageLoader", "MarketSkillAPI", "get_package_loader"]
