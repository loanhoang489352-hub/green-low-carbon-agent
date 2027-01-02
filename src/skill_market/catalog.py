"""
技能目录(Skill Catalog)—— 市场的"货架"

四个来源合并成一个统一目录,每条记录都带 scope 标记:
  builtin  —— 进程内已注册的 Skill(来自 src/agent/skills + plugins/)
  local    —— 仓库里的技能包目录(skills/ 与 .agents/skills/,含 SKILL.md)
  installed—— 技能市场已安装的包(data/skill_market/installed/)
  remote   —— 远程目录索引(可下载安装)

借鉴 REA 的 mcp-catalog.json:目录是一份机器可读的清单,而不是靠扫目录猜。
"""

from __future__ import annotations

import json
import hashlib
import logging
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from paths import PROJECT_ROOT, SKILL_MARKET_CACHE

from . import store
from .manifest import SkillManifest

_log = logging.getLogger("skill_market")

SCOPES = ("builtin", "system", "local", "installed", "remote")
PACK_ATOMIC_SKILL_SLUGS = (
    "travel-intent-intake",
    "travel-route-acquisition",
    "travel-itinerary-orchestrator",
    "travel-carbon-audit",
    "travel-preference-ranker",
    "travel-behavior-closure",
    "travel-delivery-presenter",
    "energy-profile-belief-sync",
    "energy-tariff-subsidy-lookup",
    "energy-feasibility-filter",
    "energy-utility-v2-ranker",
    "energy-behavior-closure",
    "energy-interactive-reporter",
    "policy-query-rewriter",
    "policy-3way-rrf-retriever",
    "policy-neo4j-ontology-reasoner",
    "policy-boundary-evidence-gate",
    "energy-saving-verification",
    "personal-carbon-account",
    "regional-policy-matching",
    "carbon-evidence-reconciler",
    "door-to-door-travel",
    "behavior-change-review",
    "home-energy-read",
    "appliance-lifecycle-cost",
    "green-consumption-lca",
    "low-carbon-diet-swap",
)
_REMOTE_CACHE_FILE = SKILL_MARKET_CACHE / "catalog.json"
_REMOTE_CACHE_TTL = 3600  # 1 小时


def _default_catalog_url() -> str:
    return os.environ.get("SKILL_MARKET_CATALOG_URL", "").strip()


def _remote_catalog_from_config() -> Dict[str, Any]:
    """从 config/skill_market.json 读远程目录(可选)。"""
    path = PROJECT_ROOT / "config" / "skill_market.json"
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        _log.warning("[skill-market] 远程目录配置解析失败: %s", exc)
        return {}


class SkillCatalog:
    """聚合四类来源,提供搜索。"""

    def __init__(self) -> None:
        store.init_schema()

    # ---------- 各来源 ----------

    def builtin_entries(self) -> List[Dict[str, Any]]:
        """进程内已注册的宿主内置 Skill(排除热加载的市场扩展包)。"""
        entries: List[Dict[str, Any]] = []
        try:
            from agent.skills import get_skill_executor

            executor = get_skill_executor()
        except Exception:
            return entries
        market_loaded_skills: set[str] = set()
        try:
            from .loader import get_package_loader

            market_loaded_skills = get_package_loader().loaded_skill_names()
        except Exception:
            market_loaded_skills = set()
        for name in executor.list_all():
            if name in market_loaded_skills:
                continue
            skill = executor.get(name)
            if skill is None:
                continue
            schema = {}
            try:
                schema = skill.get_schema()
            except Exception:
                schema = {}
            tools = list(schema.get("tools", []) or [])
            execution_mode = "executable" if tools else "readonly_guidance"
            entries.append(
                {
                    "scope": "builtin",
                    "name": name,
                    "version": schema.get("version", "1.0.0"),
                    "description": schema.get("description", ""),
                    "name_cn": getattr(skill, "name_cn", ""),
                    "category": schema.get("category", "general"),
                    "when_to_use": schema.get("when_to_use", ""),
                    "tools": tools,
                    "source": "builtin",
                    "gate": "approved",
                    "execution_mode": execution_mode,
                    "installed": True,
                    "enabled": True,
                    "effective_active": True,
                    "context_eligible": True,
                    "tool_callable": bool(tools),
                    "admission_status": "approved",
                    "error_reason": [],
                    "action_target": {"type": "builtin", "scope": "builtin", "name": name, "mutable": False},
                    "installable": False,
                    "status": "active",
                }
            )
        existing_names = {e["name"] for e in entries}
        for atomic in self.atomic_pack_entries():
            if atomic["name"] not in existing_names:
                entries.append(atomic)
        return entries

    def atomic_pack_entries(self) -> List[Dict[str, Any]]:
        """Real 3-tier atomic skills mounted by official Domain Packs."""
        from agent.skill_router import _parse_frontmatter
        entries: List[Dict[str, Any]] = []
        skills_root = PROJECT_ROOT / "skills"
        for slug in PACK_ATOMIC_SKILL_SLUGS:
            pkg = skills_root / slug
            skill_md = pkg / "SKILL.md"
            if not skill_md.is_file():
                continue
            try:
                raw = skill_md.read_text(encoding="utf-8", errors="replace")
                fm, _ = _parse_frontmatter(raw)
            except OSError:
                continue
            meta = fm.get("metadata") if isinstance(fm.get("metadata"), dict) else {}
            raw_tools = str(fm.get("allowed-tools") or "").strip()
            tools = [t.strip() for t in raw_tools.replace(",", " ").split() if t.strip()]
            name_cn = str(meta.get("name-cn") or fm.get("name") or slug).strip()
            desc = str(fm.get("description") or "").strip()
            version = str(meta.get("version") or "1.0.0").strip()
            category = str(meta.get("category") or "general").strip()
            pack_id = str(meta.get("pack-id") or "").strip()
            entries.append(
                {
                    "scope": "builtin",
                    "atomic_pack": True,
                    "pack_id": pack_id,
                    "name": slug,
                    "name_cn": name_cn,
                    "version": version,
                    "description": desc,
                    "category": category,
                    "when_to_use": desc,
                    "tools": tools,
                    "source": f"builtin:skills/{slug}",
                    "gate": "approved",
                    "execution_mode": "readonly_guidance",
                    "installed": True,
                    "enabled": True,
                    "effective_active": True,
                    "context_eligible": True,
                    "tool_callable": False,
                    "admission_status": "approved",
                    "error_reason": [],
                    "action_target": {
                        "type": "atomic_pack",
                        "scope": "builtin",
                        "name": slug,
                        "mutable": True,
                    },
                    "installable": False,
                    "status": "active",
                }
            )
        return entries

    def local_entries(self) -> List[Dict[str, Any]]:
        """Only audited product packages; research skills stay in the repository."""
        from .quality import assess_local_package
        entries: List[Dict[str, Any]] = []
        for base in (PROJECT_ROOT / "skills",):
            if not base.is_dir():
                continue
            for pkg in sorted(p for p in base.iterdir() if p.is_dir()):
                if assess_local_package(pkg):
                    continue
                entry = self._entry_from_dir("local", pkg)
                if entry:
                    entries.append(entry)
        return entries

    def system_entries(self) -> List[Dict[str, Any]]:
        """Pinned, read-only instruction skills, never executable plugins."""
        from .quality import assess_local_package
        root = PROJECT_ROOT / 'skills' / '.system'
        entries = []
        if root.is_dir():
            for pkg in sorted(p for p in root.iterdir() if p.is_dir()):
                if assess_local_package(pkg, system=True):
                    continue
                item = self._entry_from_dir('system', pkg)
                if item:
                    item.update(
                        source=f"system:skills/.system/{pkg.name}",
                        gate="approved",
                        execution_mode="readonly_guidance",
                        installed=True,
                        enabled=True,
                        effective_active=True,
                        context_eligible=True,
                        tool_callable=False,
                        admission_status="approved",
                        error_reason=[],
                        action_target={"type": "system", "scope": "system", "name": item["name"], "mutable": False},
                        installable=False,
                        status="guidance",
                    )
                    entries.append(item)
        return entries

    def installed_entries(self) -> List[Dict[str, Any]]:
        """已安装的技能包(带真实运行时生效态)。"""
        entries: List[Dict[str, Any]] = []
        loader = None
        try:
            from .loader import get_package_loader

            loader = get_package_loader()
        except Exception:
            loader = None
        for record in store.list_installs():
            name = record["name"]
            manifest = record.get("manifest") or {}
            pkg_dir = Path(record.get("path") or "")
            meta_raw = store.get_state(f"install_meta:{name}", "")
            try:
                meta = json.loads(meta_raw) if meta_raw else {}
            except (TypeError, ValueError):
                meta = {}
            reg_state = loader.get_registration_state(name) if loader else None

            entry_rel = str(manifest.get("entry") or "").strip()
            has_entry = bool(entry_rel and pkg_dir.is_dir() and (pkg_dir / entry_rel).is_file())
            has_scripts = pkg_dir.is_dir() and (pkg_dir / "scripts").is_dir() and any((pkg_dir / "scripts").iterdir())
            requires_tools = list(manifest.get("requires_tools", []) or [])
            execution_mode = meta.get("execution_mode") or (
                "executable" if (has_entry or requires_tools or has_scripts) else "readonly_guidance"
            )

            status = str(record.get("status") or "installed")
            enabled = bool(record.get("enabled", True))
            meta_admission = str(meta.get("admission_status") or "")
            error_reason = list(meta.get("error_reason") or [])

            if status in ("admission_rejected", "error") or meta_admission in ("admission_rejected", "error"):
                enabled = False
                effective_active = False
                context_eligible = False
                tool_callable = False
                admission_status = meta_admission or status
            elif not enabled:
                effective_active = False
                context_eligible = False
                tool_callable = False
                admission_status = meta_admission or ("rolled_back" if status == "rolled_back" else "disabled")
            else:
                if reg_state is not None:
                    effective_active = bool(reg_state.get("effective_active", False))
                    context_eligible = bool(reg_state.get("skills"))
                    tool_callable = bool(reg_state.get("tools")) or (effective_active and bool(requires_tools))
                    if reg_state.get("registration_empty") and reg_state.get("reason") and not error_reason:
                        error_reason = [str(reg_state["reason"])]
                elif "effective_active" in meta:
                    effective_active = bool(meta.get("effective_active"))
                    context_eligible = effective_active
                    tool_callable = effective_active and bool(requires_tools)
                else:
                    effective_active = True
                    context_eligible = True
                    tool_callable = bool(requires_tools)
                admission_status = meta_admission or ("approved" if effective_active else "empty_registration")

            entries.append(
                {
                    "scope": "installed",
                    "name": name,
                    "version": record.get("version", "0.0.0"),
                    "description": manifest.get("description", ""),
                    "author": manifest.get("author", ""),
                    "license": manifest.get("license", ""),
                    "category": manifest.get("category", "general"),
                    "when_to_use": manifest.get("when_to_use", ""),
                    "tools": requires_tools,
                    "tags": manifest.get("tags", []),
                    "permissions": manifest.get("permissions", []),
                    "source": record.get("source", ""),
                    "checksum": record.get("checksum", ""),
                    "gate": "rejected" if admission_status == "admission_rejected" else "approved",
                    "execution_mode": execution_mode,
                    "installed": True,
                    "enabled": enabled,
                    "effective_active": effective_active,
                    "context_eligible": context_eligible,
                    "tool_callable": tool_callable,
                    "admission_status": admission_status,
                    "error_reason": error_reason,
                    "action_target": {
                        "type": "extension",
                        "scope": "installed",
                        "name": name,
                        "source": record.get("source", ""),
                        "mutable": True,
                    },
                    "installable": False,
                    "status": status,
                    "installed_at": record.get("installed_at", 0),
                }
            )
        return entries

    def remote_entries(self, refresh: bool = False) -> List[Dict[str, Any]]:
        """远程目录(带缓存,失败时降级为缓存内容)。"""
        from .quality import reviewed_remote
        payload = self._load_remote(refresh=refresh)
        review_path = PROJECT_ROOT / 'config' / 'skill_market_reviewed.json'
        try:
            approved = json.loads(review_path.read_text(encoding='utf-8')) if review_path.is_file() else {}
        except (OSError, ValueError):
            approved = {}
        entries: List[Dict[str, Any]] = []
        for item in payload.get("skills", []) or []:
            if not reviewed_remote(item, approved):
                continue
            entries.append(
                {
                    "scope": "remote",
                    "name": item.get("name"),
                    "version": item.get("version", "0.0.0"),
                    "description": item.get("description", ""),
                    "author": item.get("author", ""),
                    "license": item.get("license", ""),
                    "category": item.get("category", "general"),
                    "tags": item.get("tags", []) or [],
                    "homepage": item.get("homepage", ""),
                    "source": item.get("source", ""),
                    "sha256": item.get("sha256", ""),
                    "gate": "approved",
                    "execution_mode": "executable",
                    "installed": False,
                    "enabled": False,
                    "effective_active": False,
                    "context_eligible": False,
                    "tool_callable": False,
                    "admission_status": "approved",
                    "error_reason": [],
                    "action_target": {
                        "type": "extension",
                        "scope": "remote",
                        "name": item.get("name"),
                        "source": item.get("source", ""),
                        "mutable": True,
                    },
                    "installable": True,
                    "status": "available",
                }
            )
        return entries

    # ---------- 合并与搜索 ----------

    def all_entries(self, scope: str = "all", refresh: bool = False) -> List[Dict[str, Any]]:
        if scope not in SCOPES and scope != "all":
            scope = "all"
        entries: List[Dict[str, Any]] = []
        if scope in ("all", "builtin"):
            entries.extend(self.builtin_entries())
        if scope in ("all", "system"):
            entries.extend(self.system_entries())
        if scope in ("all", "local"):
            entries.extend(self.local_entries())
        if scope in ("all", "installed"):
            entries.extend(self.installed_entries())
        if scope in ("all", "remote"):
            entries.extend(self.remote_entries(refresh=refresh))
        # First-party canonical product skills unify their builtin engine + vetted local/installed
        # package into a single authoritative card so users never see duplicate conflicting cards.
        # Non-first-party extensions (e.g. synthetic third-party packages) remain isolated by bucket.
        _UNIFIED_FIRST_PARTY = {"low-carbon-travel": "low-carbon-travel", "low_carbon_travel": "low-carbon-travel"}
        priority = {"installed": 0, "local": 1, "remote": 2, "builtin": 2, "system": 0}
        groups: Dict[tuple, List[Dict[str, Any]]] = {}
        for entry in entries:
            if not isinstance(entry, dict) or not isinstance(entry.get("name"), str) or not entry["name"].strip():
                continue
            name = entry["name"].strip()
            entry_scope = str(entry.get("scope") or "local")
            if name in _UNIFIED_FIRST_PARTY and scope == "all":
                groups.setdefault(("unified", _UNIFIED_FIRST_PARTY[name]), []).append(entry)
            else:
                bucket_kind = entry_scope if entry_scope in ("builtin", "system") else "extension"
                groups.setdefault((bucket_kind, name), []).append(entry)
        result = []
        for (bucket_kind, identity), variants in groups.items():
            variants = sorted(
                variants,
                key=lambda e: (
                    priority.get(e.get("scope"), 4),
                    str(e.get("source", "")),
                    str(e.get("version", "")),
                ),
            )
            primary = dict(variants[0])
            primary_scope = str(primary.get("scope") or "local")
            primary["entry_id"] = "skill-" + hashlib.sha256(f"{bucket_kind}:{identity}".encode("utf-8")).hexdigest()[:24]
            primary.setdefault("gate", "approved")
            if "execution_mode" not in primary:
                if primary_scope == "system" or primary.get("status") in ("guidance", "documentation"):
                    primary["execution_mode"] = "readonly_guidance"
                else:
                    primary["execution_mode"] = "executable" if (primary.get("installable") or primary.get("tools") or primary_scope in ("installed", "remote")) else "readonly_guidance"
            primary.setdefault("enabled", primary_scope in ("builtin", "system"))
            primary.setdefault("effective_active", bool(primary.get("enabled")) if primary_scope in ("builtin", "system", "installed") else False)
            primary.setdefault("context_eligible", bool(primary.get("effective_active")))
            primary.setdefault("tool_callable", bool(primary.get("effective_active") and primary.get("tools")))
            primary.setdefault("admission_status", "approved")
            primary.setdefault("error_reason", [])
            primary.setdefault(
                "action_target",
                {
                    "type": "builtin" if primary_scope == "builtin" else ("system" if primary_scope == "system" else "extension"),
                    "scope": primary_scope,
                    "name": identity,
                    "source": primary.get("source", ""),
                    "mutable": primary_scope not in ("builtin", "system"),
                },
            )
            primary["origins"] = []
            for variant in variants:
                origin = {key: variant.get(key, "") for key in ("scope", "name", "version", "source")}
                if origin not in primary["origins"]:
                    primary["origins"].append(origin)
            result.append(primary)
        return result

    def search(self, query: str, scope: str = "all", limit: int = 50) -> List[Dict[str, Any]]:
        """关键词搜索:名称/描述/触发词/标签 加权命中。"""
        entries = self.all_entries(scope=scope)
        query = (query or "").strip().lower()
        if not query:
            return entries[:limit]
        tokens = [t for t in query.replace("/", " ").split() if t]
        scored: List[tuple] = []
        for entry in entries:
            score = _score(entry, tokens, query)
            if score > 0:
                scored.append((score, entry))
        scored.sort(key=lambda item: (-item[0], str(item[1].get("name"))))
        return [entry for _, entry in scored[:limit]]

    # ---------- 内部 ----------

    def _entry_from_dir(self, scope: str, pkg_dir: Path) -> Optional[Dict[str, Any]]:
        try:
            manifest = SkillManifest.from_dir(pkg_dir)
        except Exception:
            return None
        executable = (pkg_dir / manifest.entry).is_file() if manifest.entry else False
        has_scripts = (pkg_dir / "scripts").is_dir() and any((pkg_dir / "scripts").iterdir())
        execution_mode = "readonly_guidance" if scope == "system" else (
            "executable" if (executable or manifest.requires_tools or has_scripts) else "readonly_guidance"
        )
        name = manifest.name or pkg_dir.name
        try:
            rel_pkg = pkg_dir.resolve().relative_to(PROJECT_ROOT.resolve()).as_posix()
            source = f"local:{rel_pkg}"
        except ValueError:
            source = f"local:{pkg_dir.as_posix()}"
        return {
            "scope": scope,
            "name": name,
            "version": manifest.version,
            "description": manifest.description,
            "author": manifest.author,
            "license": manifest.license,
            "category": manifest.category,
            "when_to_use": manifest.when_to_use,
            "tools": manifest.requires_tools,
            "tags": manifest.tags,
            "permissions": manifest.permissions,
            "source": source,
            "gate": "approved",
            "execution_mode": execution_mode,
            "installed": False,
            "enabled": False,
            "effective_active": False,
            "context_eligible": False,
            "tool_callable": False,
            "admission_status": "approved",
            "error_reason": [],
            "action_target": {
                "type": "system" if scope == "system" else "extension",
                "scope": scope,
                "name": name,
                "source": source,
                "mutable": executable and scope != "system",
            },
            "installable": executable,
            "status": "available" if executable else "documentation",
        }

    def _load_remote(self, refresh: bool = False) -> Dict[str, Any]:
        cached = self._read_cache()
        if not refresh and cached and (time.time() - cached.get("_fetched_at", 0) < _REMOTE_CACHE_TTL):
            return cached
        url = _default_catalog_url()
        if not url:
            config = _remote_catalog_from_config()
            if config:
                config["_fetched_at"] = time.time()
                self._write_cache(config)
            return config or cached or {"skills": []}
        try:
            import httpx

            response = httpx.get(url, timeout=15, follow_redirects=True)
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict):
                raise ValueError("远程目录必须是 JSON 对象")
            payload["_fetched_at"] = time.time()
            self._write_cache(payload)
            return payload
        except Exception as exc:
            _log.warning("[skill-market] 远程目录拉取失败(用缓存): %s", exc)
            return cached or {"skills": []}

    def _read_cache(self) -> Dict[str, Any]:
        if not _REMOTE_CACHE_FILE.is_file():
            return {}
        try:
            return json.loads(_REMOTE_CACHE_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _write_cache(self, payload: Dict[str, Any]) -> None:
        try:
            _REMOTE_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
            _REMOTE_CACHE_FILE.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError as exc:
            _log.warning("[skill-market] 目录缓存写入失败: %s", exc)


def _score(entry: Dict[str, Any], tokens: List[str], query: str) -> int:
    name = str(entry.get("name") or "").lower()
    description = str(entry.get("description") or "").lower()
    when = str(entry.get("when_to_use") or "").lower()
    tags = " ".join(str(t) for t in (entry.get("tags") or [])).lower()
    score = 0
    if query and query in name:
        score += 40
    if query and query in description:
        score += 20
    for token in tokens:
        if token in name:
            score += 12
        if token in description:
            score += 6
        if token in when:
            score += 5
        if token in tags:
            score += 4
    if entry.get("scope") == "installed":
        score += 3
    return score


__all__ = ["SkillCatalog", "SCOPES"]
