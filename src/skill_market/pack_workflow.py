"""Structured Pack JSON Workflow Engine with 4-layer context injection & CE-7.1~7.4 guards.

Layers:
  1. workflow.json (simple_request_policy, global_instructions, steps[], skill_routing_rule)
  2. global_requirements/ (platform.md + business.md) -> full injection into context (budget-capped)
  3. stage_specs/<stage_dir>/*.md -> directory-only index in context; body loaded ONLY for active step
  4. mounted atomic skills -> verified recursively (CE-7.4), narrow-only permission intersection
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path, PurePosixPath
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from paths import PROJECT_ROOT
from agent.skill_router import _parse_frontmatter, validate_skill_package_three_tier
from .manifest import SkillManifest, compute_checksum


MAX_GLOBAL_CHARS = 3600
MAX_STAGE_INDEX_CHARS = 1200
MAX_STAGE_BODY_CHARS = 2400
REQUIRED_RECEIPT_FIELDS = frozenset({"skill_id", "skill_sha256", "status", "artifacts", "unresolved_slots"})


class PackWorkflowError(RuntimeError):
    """Base error for PackWorkflowEngine violations."""


class CheckpointError(PackWorkflowError):
    """CE-7.1: Human checkpoint missing, stale, replayed, or forged."""


class HandoffReceiptError(PackWorkflowError):
    """CE-7.3: Step-to-step handoff receipt missing required fields or invalid."""


class PackSecurityError(PackWorkflowError):
    """CE-7.4: Atomic skill tamper/validation failure or privilege escalation."""


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_json(obj: Any) -> str:
    return _sha256_bytes(json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8"))


def compute_pack_sha256(pack_dir: Path) -> str:
    root = Path(pack_dir).resolve()
    h = hashlib.sha256()
    for f in sorted(root.rglob("*")):
        if f.is_file() and "__pycache__" not in f.parts and not f.name.startswith("."):
            rel = f.relative_to(root).as_posix()
            h.update(rel.encode("utf-8") + b"\x00" + f.read_bytes() + b"\x00")
    return h.hexdigest()


def load_pack_four_tabs(
    pack_dir: Path,
    *,
    skills_root: Optional[Path] = None,
    user_skills_root: Optional[Path] = None,
) -> Dict[str, Any]:
    """Load the 4-Tab presentation & runtime structure for a pack directory."""
    pack_dir = Path(pack_dir).resolve()
    skills_base = Path(skills_root or (PROJECT_ROOT / "skills")).resolve()
    user_skills_base = Path(user_skills_root).resolve() if user_skills_root else None
    wf_path = pack_dir / "workflow.json"
    workflow: Dict[str, Any] = {}
    if wf_path.is_file():
        workflow = json.loads(wf_path.read_text(encoding="utf-8"))
    pack_meta: Dict[str, Any] = {}
    if (pack_dir / "pack.json").is_file():
        try:
            pack_meta = json.loads((pack_dir / "pack.json").read_text(encoding="utf-8"))
        except Exception:
            pack_meta = {}
    pack_skill_lookup: Dict[str, Dict[str, Any]] = {}
    for ps in (pack_meta.get("skills") or []):
        if isinstance(ps, dict) and ps.get("id"):
            raw_id = str(ps["id"]).strip()
            pack_skill_lookup[raw_id] = ps
            pack_skill_lookup[raw_id.replace("_", "-")] = ps

    # Tab 2: global_requirements (full injection)
    gr_dir = pack_dir / "global_requirements"
    platform_md = (gr_dir / "platform.md").read_text(encoding="utf-8").strip() if (gr_dir / "platform.md").is_file() else ""
    business_md = (gr_dir / "business.md").read_text(encoding="utf-8").strip() if (gr_dir / "business.md").is_file() else ""
    global_requirements = {
        "injection_mode": "full_context",
        "injection_badge": "全量注入上下文 · 每个会话可见",
        "platform": {"title": "平台要求（官方维护）", "path": "global_requirements/platform.md", "content": platform_md},
        "business": {"title": "业务要求", "path": "global_requirements/business.md", "content": business_md},
    }

    # Tab 3: stage_specs (directory-only injection)
    ss_dir = pack_dir / "stage_specs"
    stages: List[Dict[str, Any]] = []
    if ss_dir.is_dir():
        for folder in sorted(p for p in ss_dir.iterdir() if p.is_dir() and not p.name.startswith(".")):
            files = []
            for f in sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in (".md", ".txt", ".json")):
                raw = f.read_bytes()
                files.append({
                    "name": f.name,
                    "path": f.relative_to(pack_dir).as_posix(),
                    "size": len(raw),
                    "sha256": _sha256_bytes(raw),
                })
            stages.append({
                "stage_dir": folder.name,
                "path": folder.relative_to(pack_dir).as_posix(),
                "files": files,
            })
    stage_specs = {
        "injection_mode": "directory_only",
        "injection_badge": "仅目录注入上下文 · 使用时按需加载",
        "stages": stages,
    }

    # Tab 4: mounted atomic skills (merge workflow.mounted_skills + pack.json skills without duplicates)
    mounted_ids: List[str] = []
    seen_norm: Set[str] = set()

    def _add_mid(raw_slug: str) -> None:
        s = str(raw_slug or "").strip()
        if not s:
            return
        norm = s.replace("_", "-")
        if norm not in seen_norm:
            seen_norm.add(norm)
            mounted_ids.append(norm)

    for sid in workflow.get("mounted_skills") or []:
        _add_mid(sid)
    if not mounted_ids:
        for st in workflow.get("steps") or []:
            for sid in st.get("skills") or []:
                _add_mid(sid)
    for ps in pack_meta.get("skills") or []:
        if isinstance(ps, dict) and ps.get("id"):
            _add_mid(str(ps["id"]))

    mounted_skills: List[Dict[str, Any]] = []
    for slug in mounted_ids:
        pinfo = pack_skill_lookup.get(slug) or {}
        candidates = [skills_base / slug, skills_base / slug.replace("_", "-")]
        if user_skills_base and user_skills_base.is_dir():
            candidates.extend([user_skills_base / slug, user_skills_base / slug.replace("_", "-")])
        sdir = next((c for c in candidates if c.is_dir() and (c / "SKILL.md").is_file()), None)
        is_user_skill = bool(sdir and user_skills_base and sdir.resolve().is_relative_to(user_skills_base))
        info: Dict[str, Any] = {
            "id": slug,
            "slug": slug,
            "name": slug,
            "name_cn": str(pinfo.get("name_cn") or slug),
            "version": str(pinfo.get("version") or "1.0.0"),
            "description": str(pinfo.get("description") or "").strip(),
            "role": str(pinfo.get("role") or "critical"),
            "scope": "user" if is_user_skill else "builtin",
            "source": f"user:{slug}" if is_user_skill else f"skills/{slug}",
            "status": "missing",
        }
        if sdir is not None:
            raw = (sdir / "SKILL.md").read_text(encoding="utf-8", errors="replace")
            fm, _ = _parse_frontmatter(raw)
            meta = fm.get("metadata") if isinstance(fm.get("metadata"), dict) else {}
            ver = meta.get("version") or fm.get("version") or info["version"]
            name_cn = str(meta.get("name-cn") or pinfo.get("name_cn") or fm.get("name") or slug).strip()
            desc = str(fm.get("description") or pinfo.get("description") or "").strip()
            info.update(
                name=str(fm.get("name") or slug),
                name_cn=name_cn,
                version=str(ver or "1.0.0"),
                description=desc,
                category=str(meta.get("category") or "general"),
                sha256=compute_checksum(sdir),
                status="ready",
            )
        mounted_skills.append(info)

    return {
        "pack_sha256": compute_pack_sha256(pack_dir),
        "workflow": workflow,
        "global_requirements": global_requirements,
        "stage_specs": stage_specs,
        "mounted_skills": mounted_skills,
    }


def read_pack_doc_file(pack_dir: Path, relative: str) -> Dict[str, Any]:
    """Read-only, traversal-safe file preview under global_requirements/, stage_specs/, or workflow.json."""
    pack_dir = Path(pack_dir).resolve()
    rel = str(relative or "").strip().replace("\\", "/")
    if not rel or rel.startswith("/") or ".." in PurePosixPath(rel).parts or ":" in rel:
        raise PackWorkflowError("非法文件路径")
    allowed_top = {"workflow.json", "pack.json", "global_requirements", "stage_specs"}
    top = PurePosixPath(rel).parts[0]
    if top not in allowed_top:
        raise PackWorkflowError("文件不在允许浏览的技能包规范目录内")
    target = (pack_dir / rel).resolve()
    if not target.is_relative_to(pack_dir) or not target.is_file():
        raise PackWorkflowError("技能包文件不存在")
    raw = target.read_bytes()
    if len(raw) > 256 * 1024:
        raise PackWorkflowError("文件超过预览大小上限")
    return {
        "path": rel,
        "size": len(raw),
        "sha256": _sha256_bytes(raw),
        "content": raw.decode("utf-8", errors="replace"),
        "read_only": True,
    }


@dataclass
class WorkflowRunState:
    run_id: str
    pack_id: str
    pack_sha256: str
    user_id: str
    current_step_index: int = 0
    state_version: int = 1
    status: str = "READY"  # READY | AWAITING_SKILL_SELECTION | AWAITING_HUMAN_CHECKPOINT | COMPLETED
    selected_skill: Optional[str] = None
    active_stage_dir: Optional[str] = None
    active_stage_body: str = ""
    pending_checkpoint_token: Optional[str] = None
    consumed_tokens: Set[str] = field(default_factory=set)
    receipts: List[Dict[str, Any]] = field(default_factory=list)


class PackWorkflowEngine:
    """Deterministic pack workflow engine enforcing CE-7.1, CE-7.2, CE-7.3, and CE-7.4."""

    def __init__(
        self,
        pack_dir: Path,
        *,
        skills_root: Optional[Path] = None,
        expected_skill_hashes: Optional[Dict[str, str]] = None,
        pack_permissions: Optional[Sequence[str]] = None,
        pack_scripts_enabled: bool = False,
    ) -> None:
        self.pack_dir = Path(pack_dir).resolve()
        self.skills_root = Path(skills_root or (PROJECT_ROOT / "skills")).resolve()
        self.data = load_pack_four_tabs(self.pack_dir, skills_root=self.skills_root)
        self.workflow = self.data["workflow"]
        if not self.workflow or not isinstance(self.workflow.get("steps"), list) or not self.workflow["steps"]:
            raise PackWorkflowError("workflow.json 缺少有效的 steps 定义")
        self.pack_id = str(self.workflow.get("pack_id") or self.pack_dir.name)
        self.pack_sha256 = self.data["pack_sha256"]
        self.pack_permissions: Set[str] = set(pack_permissions or ())
        self.pack_scripts_enabled = bool(pack_scripts_enabled)
        self._atomic_skill_meta: Dict[str, Dict[str, Any]] = {}
        self._verify_mounted_skills(expected_skill_hashes=expected_skill_hashes)

    @classmethod
    def for_user(cls, user_id: str, pack_id: str, **kwargs: Any) -> "PackWorkflowEngine":
        """Load PackWorkflowEngine preferring the user's CoW overlay over official packs/."""
        from .user_workspace import resolve_pack_dir_for_user
        pack_dir, _ = resolve_pack_dir_for_user(user_id, pack_id)
        return cls(pack_dir, **kwargs)

    def _verify_mounted_skills(self, *, expected_skill_hashes: Optional[Dict[str, str]] = None) -> None:
        """CE-7.4: Recursively verify every mounted atomic skill's checksum and 3-tier static check."""
        mounted: Set[str] = set(self.workflow.get("mounted_skills") or [])
        for st in self.workflow.get("steps") or []:
            mounted.update(st.get("skills") or [])
        for slug in sorted(mounted):
            sdir = self.skills_root / slug
            if not sdir.is_dir():
                raise PackSecurityError(f"挂载的原子技能不存在: {slug}")
            check = validate_skill_package_three_tier(sdir)
            if not check["valid"]:
                raise PackSecurityError(f"挂载的原子技能未通过三层体检 ({slug}): {check['errors']}")
            sha = compute_checksum(sdir)
            if expected_skill_hashes and slug in expected_skill_hashes and expected_skill_hashes[slug] != sha:
                raise PackSecurityError(f"挂载的原子技能摘要不匹配(疑似篡改): {slug}")
            perms: Set[str] = set()
            allowed_tools: Set[str] = set()
            try:
                m = SkillManifest.from_dir(sdir)
                perms.update(m.permissions or [])
                allowed_tools.update(m.requires_tools or [])
            except Exception:
                pass
            raw_md = (sdir / "SKILL.md").read_text(encoding="utf-8", errors="replace")
            fm, _ = _parse_frontmatter(raw_md)
            raw_at = fm.get("allowed-tools") or fm.get("allowed_tools") or ""
            if isinstance(raw_at, str):
                allowed_tools.update(tok for tok in raw_at.replace(",", " ").split() if tok)
            self._atomic_skill_meta[slug] = {
                "sha256": sha,
                "permissions": perms,
                "allowed_tools": allowed_tools,
                # Atomic skills default to scripts_enabled=False; pack can NEVER override this to True
                "scripts_enabled": False,
            }

    def effective_permissions(
        self,
        skill_slug: str,
        *,
        user_role_permissions: Iterable[str],
        env_policy_permissions: Iterable[str],
        user_scripts_enabled: bool = False,
        env_scripts_enabled: bool = False,
    ) -> Dict[str, Any]:
        """CE-7.4: Narrow-only intersection pack ∩ atomic_skill ∩ user_role ∩ env_policy; scripts_enabled=all()."""
        if skill_slug not in self._atomic_skill_meta:
            raise PackSecurityError(f"技能 '{skill_slug}' 未挂载于当前技能包")
        meta = self._atomic_skill_meta[skill_slug]
        intersected = (
            set(self.pack_permissions)
            & set(meta["permissions"])
            & set(user_role_permissions)
            & set(env_policy_permissions)
        )
        scripts_ok = bool(
            self.pack_scripts_enabled
            and meta["scripts_enabled"]
            and user_scripts_enabled
            and env_scripts_enabled
        )
        return {
            "permissions": sorted(intersected),
            "allowed_tools": sorted(meta["allowed_tools"]),
            "scripts_enabled": scripts_ok,
        }

    def start_run(self, *, run_id: str, user_id: str) -> WorkflowRunState:
        return WorkflowRunState(
            run_id=str(run_id),
            pack_id=self.pack_id,
            pack_sha256=self.pack_sha256,
            user_id=str(user_id),
        )

    def current_step(self, state: WorkflowRunState) -> Optional[Dict[str, Any]]:
        steps = self.workflow["steps"]
        if 0 <= state.current_step_index < len(steps):
            return steps[state.current_step_index]
        return None

    def build_context(
        self,
        state: WorkflowRunState,
        *,
        simple_request_short_circuit: bool = False,
        max_global_chars: int = MAX_GLOBAL_CHARS,
        max_stage_index_chars: int = MAX_STAGE_INDEX_CHARS,
        max_stage_body_chars: int = MAX_STAGE_BODY_CHARS,
    ) -> Dict[str, Any]:
        """CE-7.2: Full global_requirements, directory-only stage_specs index, active-stage-only body."""
        gr = self.data["global_requirements"]
        global_text = (gr["platform"]["content"] + "\n\n" + gr["business"]["content"]).strip()
        if len(global_text) > max_global_chars:
            global_text = global_text[:max_global_chars] + "\n…[全局要求已截断]"

        stage_index = [
            {"stage_dir": s["stage_dir"], "files": [f["name"] for f in s["files"]]}
            for s in self.data["stage_specs"]["stages"]
        ]
        index_json = json.dumps(stage_index, ensure_ascii=False, separators=(",", ":"))
        if len(index_json) > max_stage_index_chars:
            index_json = index_json[:max_stage_index_chars]

        step = self.current_step(state)
        # CE-7.1: human_checkpoint.required=true strictly overrides simple_request_short_circuit
        hc_required = bool(step and (step.get("human_checkpoint") or {}).get("required"))
        if simple_request_short_circuit and not hc_required:
            # CE-7.2: Simple request short-circuit loads ZERO stage spec bodies
            state.active_stage_dir = None
            state.active_stage_body = ""
            return {
                "global_requirements": global_text,
                "stage_specs_index": index_json,
                "active_stage_dir": None,
                "active_stage_body": "",
                "short_circuited": True,
            }

        active_dir = step.get("stage_spec_dir") if step else None
        active_body = ""
        if active_dir:
            folder = self.pack_dir / "stage_specs" / active_dir
            if folder.is_dir():
                parts = []
                for f in sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in (".md", ".txt")):
                    parts.append(f.read_text(encoding="utf-8", errors="replace").strip())
                active_body = "\n\n".join(parts)
                if len(active_body) > max_stage_body_chars:
                    active_body = active_body[:max_stage_body_chars] + "\n…[阶段规范已截断]"
        # Evict any previous stage body; only current stage stays in active_stage_body
        state.active_stage_dir = active_dir
        state.active_stage_body = active_body
        return {
            "global_requirements": global_text,
            "stage_specs_index": index_json,
            "active_stage_dir": active_dir,
            "active_stage_body": active_body,
            "short_circuited": False,
        }

    def route_step_skill(self, state: WorkflowRunState, *, chosen_skill: Optional[str] = None) -> Dict[str, Any]:
        """CE-7.3: Multi-candidate ambiguity halts for confirmation; strictly bounded to step allowlist."""
        step = self.current_step(state)
        if not step:
            return {"status": "COMPLETED", "candidates": []}
        candidates = list(step.get("skills") or [])
        if chosen_skill is not None:
            if chosen_skill not in candidates:
                raise PackWorkflowError(f"技能 '{chosen_skill}' 不在当前步骤候选白名单 {candidates} 内")
            state.selected_skill = chosen_skill
            state.status = "READY"
            return {"status": "SELECTED", "selected_skill": chosen_skill, "loaded_skills": [chosen_skill]}
        if len(candidates) == 1:
            state.selected_skill = candidates[0]
            state.status = "READY"
            return {"status": "SELECTED", "selected_skill": candidates[0], "loaded_skills": [candidates[0]]}
        # Multiple candidates without explicit choice -> HALT, never bulk-preload!
        state.selected_skill = None
        state.status = "AWAITING_SKILL_SELECTION"
        return {
            "status": "AWAITING_SKILL_SELECTION",
            "candidates": candidates,
            "loaded_skills": [],
            "message": "当前步骤有多个候选技能，请先确认选择后再按需加载。",
        }

    def _make_checkpoint_token(self, state: WorkflowRunState, step_id: int, payload_digest: str, approver_user_id: str) -> str:
        raw = json.dumps({
            "run_id": state.run_id,
            "step_id": step_id,
            "pack_sha256": state.pack_sha256,
            "state_version": state.state_version,
            "payload_digest": payload_digest,
            "approver_user_id": str(approver_user_id),
        }, sort_keys=True, separators=(",", ":"))
        return "chk_" + _sha256_bytes(raw.encode("utf-8"))[:32]

    def request_step_advance(
        self,
        state: WorkflowRunState,
        *,
        receipt: Dict[str, Any],
        payload_for_checkpoint: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Validate handoff receipt (CE-7.3) and enforce human_checkpoint (CE-7.1) before advancing."""
        step = self.current_step(state)
        if not step:
            state.status = "COMPLETED"
            return {"status": "COMPLETED"}

        # CE-7.3: Strictly validate handoff receipt required fields
        if not isinstance(receipt, dict):
            raise HandoffReceiptError("步间交接回执必须为字典对象")
        missing = sorted(REQUIRED_RECEIPT_FIELDS - set(receipt.keys()))
        if missing:
            raise HandoffReceiptError(f"步间交接回执缺少必填字段: {missing}")
        if receipt["skill_id"] not in (step.get("skills") or []):
            raise HandoffReceiptError(f"回执 skill_id '{receipt['skill_id']}' 不属于当前步骤")
        expected_sha = self._atomic_skill_meta.get(receipt["skill_id"], {}).get("sha256")
        if expected_sha and receipt["skill_sha256"] != expected_sha:
            raise HandoffReceiptError("回执 skill_sha256 与已核验原子技能摘要不一致")
        if receipt["status"] not in ("ok", "partial"):
            raise HandoffReceiptError(f"回执状态 '{receipt['status']}' 不允许推进下游步骤")

        # CE-7.1: If human_checkpoint.required=true, MUST pause in AWAITING_HUMAN_CHECKPOINT
        hc = step.get("human_checkpoint") or {}
        if hc.get("required"):
            payload_digest = _sha256_json(payload_for_checkpoint or receipt)
            token = self._make_checkpoint_token(state, int(step["step"]), payload_digest, state.user_id)
            state.status = "AWAITING_HUMAN_CHECKPOINT"
            state.pending_checkpoint_token = token
            return {
                "status": "AWAITING_HUMAN_CHECKPOINT",
                "step": step["step"],
                "message": hc.get("message") or "请确认当前阶段结果后再继续。",
                "checkpoint_token": token,
                "payload_digest": payload_digest,
                "state_version": state.state_version,
            }

        return self._commit_advance(state, receipt)

    def confirm_checkpoint(
        self,
        state: WorkflowRunState,
        *,
        token: str,
        approver_user_id: str,
        payload_digest: str,
        receipt: Dict[str, Any],
    ) -> Dict[str, Any]:
        """CE-7.1: Confirm human checkpoint with bound token; rejects stale/replayed/forged/wrong-user tokens."""
        step = self.current_step(state)
        if not step or state.status != "AWAITING_HUMAN_CHECKPOINT" or not state.pending_checkpoint_token:
            raise CheckpointError("当前不在待人工确认卡点状态")
        if token in state.consumed_tokens:
            raise CheckpointError("确认令牌已被使用(禁止重放)")
        expected = self._make_checkpoint_token(state, int(step["step"]), payload_digest, approver_user_id)
        if str(approver_user_id) != state.user_id or token != state.pending_checkpoint_token or token != expected:
            raise CheckpointError("确认令牌无效、已过期或审批主体不匹配")
        state.consumed_tokens.add(token)
        state.pending_checkpoint_token = None
        return self._commit_advance(state, receipt)

    def assert_write_tool_allowed(self, state: WorkflowRunState) -> None:
        """CE-7.1: Hard-block any write tool while waiting on a human checkpoint."""
        if state.status == "AWAITING_HUMAN_CHECKPOINT":
            raise CheckpointError("当前处于人工卡点等待确认(AWAITING_HUMAN_CHECKPOINT)，禁止执行后续写工具")

    def _commit_advance(self, state: WorkflowRunState, receipt: Dict[str, Any]) -> Dict[str, Any]:
        state.receipts.append(deepcopy(receipt))
        state.current_step_index += 1
        state.state_version += 1
        state.selected_skill = None
        # Evict departed stage body immediately (CE-7.2)
        state.active_stage_dir = None
        state.active_stage_body = ""
        if state.current_step_index >= len(self.workflow["steps"]):
            state.status = "COMPLETED"
            return {"status": "COMPLETED", "state_version": state.state_version}
        state.status = "READY"
        return {
            "status": "ADVANCED",
            "next_step": self.workflow["steps"][state.current_step_index]["step"],
            "state_version": state.state_version,
        }


__all__ = [
    "PackWorkflowError",
    "CheckpointError",
    "HandoffReceiptError",
    "PackSecurityError",
    "WorkflowRunState",
    "PackWorkflowEngine",
    "compute_pack_sha256",
    "load_pack_four_tabs",
    "read_pack_doc_file",
]
