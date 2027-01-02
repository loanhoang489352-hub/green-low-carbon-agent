"""Domain Packs (Solution Bundles) for the Green Agent Skill Market.

Upgrades the Skill Market from flat single skills to composable Domain Packs
(e.g., 低碳出行全能包 / 个性化家庭节能全能包 / 双碳政策核查包), each bundling:
  - Declarative JSON Skill Orchestration DAG (nodes, edges, critical/enrichment roles, locked gates, repair budget)
  - Skill Inventory (member skills + versions)
  - Knowledge Base Bindings (vector collections + Neo4j Enterprise Ontology domains)
  - MCP Tool Bindings (servers + tools + fallback policy)
  - Sandbox HTML Report Capability (template ID + interactive theory widgets)
  - Thesis Theory Highlights (4-ledger belief, utility_v2, TTM 5-stage, If-Then, 6-barrier closure)
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from paths import PROJECT_ROOT

PACKS_ROOT = PROJECT_ROOT / "packs"
PACK_SCHEMA_VERSION = "1.0.0"

PLANNED_ROADMAP_PACKS: Tuple[Dict[str, Any], ...] = ()
PLANNED_PACK_IDS: Set[str] = {p["pack_id"] for p in PLANNED_ROADMAP_PACKS}


@dataclass
class DomainPackManifest:
    pack_id: str
    name_cn: str
    version: str
    domain: str
    description: str
    author: str = "Green Agent Core"
    license: str = "MIT"
    kind: str = "domain_pack"
    triggers: List[str] = field(default_factory=list)
    skills: List[Dict[str, Any]] = field(default_factory=list)
    orchestration_dag: Dict[str, Any] = field(default_factory=dict)
    knowledge_bindings: Dict[str, Any] = field(default_factory=dict)
    mcp_bindings: List[Dict[str, Any]] = field(default_factory=list)
    report_capability: Dict[str, Any] = field(default_factory=dict)
    theory_highlights: List[str] = field(default_factory=list)
    permissions: List[str] = field(default_factory=list)
    sha256: str = ""
    source_path: str = ""

    @classmethod
    def from_file(cls, pack_json: Path) -> "DomainPackManifest":
        raw_bytes = Path(pack_json).read_bytes()
        data = json.loads(raw_bytes.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError(f"pack.json must be a JSON object: {pack_json}")
        digest = hashlib.sha256(raw_bytes).hexdigest()
        return cls(
            pack_id=str(data.get("pack_id") or pack_json.parent.name).strip(),
            name_cn=str(data.get("name_cn") or data.get("pack_id") or "").strip(),
            version=str(data.get("version") or "1.0.0").strip(),
            domain=str(data.get("domain") or "general").strip(),
            description=str(data.get("description") or "").strip(),
            author=str(data.get("author") or "Green Agent Core").strip(),
            license=str(data.get("license") or "MIT").strip(),
            kind="domain_pack",
            triggers=list(data.get("triggers") or []),
            skills=list(data.get("skills") or []),
            orchestration_dag=dict(data.get("orchestration_dag") or {}),
            knowledge_bindings=dict(data.get("knowledge_bindings") or {}),
            mcp_bindings=list(data.get("mcp_bindings") or []),
            report_capability=dict(data.get("report_capability") or {}),
            theory_highlights=list(data.get("theory_highlights") or []),
            permissions=list(data.get("permissions") or []),
            sha256=digest,
            source_path=pack_json.relative_to(PROJECT_ROOT).as_posix()
            if pack_json.resolve().is_relative_to(PROJECT_ROOT.resolve())
            else str(pack_json),
        )

    def validate(self) -> List[str]:
        """Validate schema completeness, DAG acyclicity, locked gates, and bindings."""
        errors: List[str] = []
        if not self.pack_id:
            errors.append("pack_id 不能为空")
        if not self.description:
            errors.append("description 不能为空")
        if not self.skills:
            errors.append("skills 清单不能为空")

        dag = self.orchestration_dag or {}
        nodes = dag.get("nodes") or []
        edges = dag.get("edges") or []
        if not nodes:
            errors.append("orchestration_dag.nodes 不能为空")
        node_ids: Set[str] = set()
        for n in nodes:
            nid = str((n or {}).get("id") or "").strip()
            if not nid:
                errors.append("DAG 节点缺少 id")
            elif nid in node_ids:
                errors.append(f"DAG 节点重复: {nid}")
            else:
                node_ids.add(nid)

        adj: Dict[str, List[str]] = {nid: [] for nid in node_ids}
        indeg: Dict[str, int] = {nid: 0 for nid in node_ids}
        for e in edges:
            src = str((e or {}).get("from") or "")
            dst = str((e or {}).get("to") or "")
            if src not in node_ids or dst not in node_ids:
                errors.append(f"DAG 边引用未知节点: {src} -> {dst}")
            else:
                adj[src].append(dst)
                indeg[dst] += 1

        # Kahn topological cycle check
        if node_ids:
            q = [nid for nid, d in indeg.items() if d == 0]
            visited = 0
            while q:
                cur = q.pop(0)
                visited += 1
                for nxt in adj[cur]:
                    indeg[nxt] -= 1
                    if indeg[nxt] == 0:
                        q.append(nxt)
            if visited != len(node_ids):
                errors.append("orchestration_dag 存在环路（必须为有向无环图 DAG）")

        for gate in dag.get("locked_gates") or []:
            if isinstance(gate, str) and gate and not any(g.get("id") == gate for g in (dag.get("gates") or [])):
                # Allow gate IDs referencing either node_ids or gates list
                if gate not in node_ids:
                    errors.append(f"locked_gates 引用未知门禁/节点: {gate}")

        return errors

    def to_summary(self) -> Dict[str, Any]:
        dag = self.orchestration_dag or {}
        return {
            "pack_id": self.pack_id,
            "entry_id": "pack-" + hashlib.sha256(self.pack_id.encode("utf-8")).hexdigest()[:20],
            "kind": "domain_pack",
            "name": self.pack_id,
            "name_cn": self.name_cn,
            "version": self.version,
            "domain": self.domain,
            "category": self.domain,
            "description": self.description,
            "author": self.author,
            "license": self.license,
            "scope": "pack",
            "installed": True,
            "enabled": True,
            "installable": False,
            "status": "active",
            "release_status": "active",
            "editable": True,
            "skill_count": len(self.skills),
            "skills": self.skills,
            "dag_node_count": len(dag.get("nodes") or []),
            "gate_count": len(dag.get("gates") or []),
            "max_repair_passes": dag.get("max_repair_passes", 2),
            "orchestration_dag": dag,
            "knowledge_bindings": self.knowledge_bindings,
            "mcp_bindings": self.mcp_bindings,
            "report_capability": self.report_capability,
            "theory_highlights": self.theory_highlights,
            "triggers": self.triggers,
            "permissions": self.permissions,
            "sha256": self.sha256,
            "source_path": self.source_path,
        }


class DomainPackCatalog:
    """Discovers, validates, and serves enterprise Domain Packs under `packs/`."""

    def __init__(self, packs_root: Optional[Path] = None) -> None:
        self.packs_root = Path(packs_root or PACKS_ROOT)

    def list_planned_packs(self, *, domain: Optional[str] = None, query: str = "") -> List[Dict[str, Any]]:
        """Return upcoming roadmap packs (read-only preview, never installable or editable)."""
        q = (query or "").strip().lower()
        out: List[Dict[str, Any]] = []
        for item in PLANNED_ROADMAP_PACKS:
            if domain and domain != "all" and item["domain"] != domain:
                continue
            entry = {
                "pack_id": item["pack_id"],
                "entry_id": "pack-planned-" + hashlib.sha256(item["pack_id"].encode("utf-8")).hexdigest()[:16],
                "kind": "domain_pack",
                "name": item["pack_id"],
                "name_cn": item["name_cn"],
                "version": item["version"],
                "domain": item["domain"],
                "category": item["domain"],
                "description": item["description"],
                "scope": "pack",
                "installed": False,
                "enabled": False,
                "installable": False,
                "editable": False,
                "healthy": True,
                "status": "planned",
                "release_status": "planned",
                "planned_milestone": item["planned_milestone"],
                "planned_badge": f"建设中 · 预计 {item['planned_milestone']}",
                "skill_count": 0,
                "skills": [],
                "gate_count": 0,
            }
            if q and q not in json.dumps(entry, ensure_ascii=False).lower():
                continue
            out.append(entry)
        return out

    def list_packs(self, *, domain: Optional[str] = None, query: str = "", include_planned: bool = False) -> List[Dict[str, Any]]:
        if not self.packs_root.is_dir():
            return self.list_planned_packs(domain=domain, query=query) if include_planned else []
        q = (query or "").strip().lower()
        out: List[Dict[str, Any]] = []
        seen_ids: Set[str] = set()
        for pack_file in sorted(self.packs_root.glob("*/pack.json")):
            try:
                manifest = DomainPackManifest.from_file(pack_file)
                errors = manifest.validate()
                summary = manifest.to_summary()
                summary["validation_errors"] = errors
                summary["healthy"] = not errors
                if (pack_file.parent / "workflow.json").is_file():
                    from .pack_workflow import load_pack_four_tabs
                    tabs = load_pack_four_tabs(pack_file.parent)
                    summary.update(tabs)
                    summary["four_tabs"] = tabs
                if domain and domain != "all" and manifest.domain != domain:
                    continue
                if q:
                    blob = json.dumps(summary, ensure_ascii=False).lower()
                    if q not in blob:
                        continue
                out.append(summary)
                seen_ids.add(manifest.pack_id)
            except Exception:
                continue
        if include_planned:
            for planned in self.list_planned_packs(domain=domain, query=query):
                if planned["pack_id"] not in seen_ids:
                    out.append(planned)
        return out

    def get_pack(self, pack_id: str) -> Optional[Dict[str, Any]]:
        pid = str(pack_id or "").strip()
        if not pid:
            return None
        for p in self.list_packs():
            if p["pack_id"] == pid:
                return p
        return None

    def bound_mcp_tools(self) -> List[str]:
        """Collect all declared MCP tool prefixes/names across active domain packs."""
        tools: List[str] = []
        for p in self.list_packs():
            if not p.get("healthy"):
                continue
            for m in p.get("mcp_bindings") or []:
                server = str(m.get("server") or "").strip()
                for t in m.get("tools") or []:
                    full = f"mcp_{server}_{t}" if server and not str(t).startswith("mcp_") else str(t)
                    if full not in tools:
                        tools.append(full)
        return tools


def doctor_packs(packs_root: Optional[Path] = None) -> Dict[str, Any]:
    cat = DomainPackCatalog(packs_root)
    packs = cat.list_packs()
    healthy = sum(1 for p in packs if p.get("healthy"))
    return {
        "total": len(packs),
        "healthy": healthy,
        "unhealthy": len(packs) - healthy,
        "packs": [
            {
                "pack_id": p["pack_id"],
                "name_cn": p["name_cn"],
                "version": p["version"],
                "healthy": p["healthy"],
                "skill_count": p["skill_count"],
                "dag_node_count": p["dag_node_count"],
                "gate_count": p["gate_count"],
                "errors": p["validation_errors"],
            }
            for p in packs
        ],
    }


__all__ = [
    "PACKS_ROOT",
    "PACK_SCHEMA_VERSION",
    "DomainPackManifest",
    "DomainPackCatalog",
    "doctor_packs",
]
