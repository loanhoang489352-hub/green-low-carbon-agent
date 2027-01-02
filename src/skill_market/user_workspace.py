"""User-isolated personal Skill & Pack workspace (create, online edit, safe .zip import, 4-Tab pack editing)."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import shutil
import stat
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional

import paths
from skill_market.pack_workflow import load_pack_four_tabs
from skill_market.safety import scan_package, unauthorized
from skill_market.standard import validate_package

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9\-]{1,48}$")
_MAX_ZIP_BYTES = 2 * 1024 * 1024
_MAX_UNZIP_BYTES = 5 * 1024 * 1024
_MAX_ZIP_FILES = 40
_FORBIDDEN_EXTS = {".py", ".sh", ".bat", ".cmd", ".ps1", ".exe", ".dll", ".so", ".js", ".mjs", ".cjs"}


class UserWorkspaceError(ValueError):
    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def _safe_user_dir(user_id: str) -> Path:
    uid = str(user_id or "").strip()
    if not uid:
        raise UserWorkspaceError("UNAUTHORIZED", "缺少用户身份", 401)
    digest = hashlib.sha256(uid.encode("utf-8")).hexdigest()[:24]
    base = paths.SKILL_MARKET_DIR / "user_workspaces" / f"u_{digest}"
    base.mkdir(parents=True, exist_ok=True)
    return base


def _validate_slug(slug: str) -> str:
    s = str(slug or "").strip().lower().replace("_", "-")
    if not _SLUG_RE.match(s):
        raise UserWorkspaceError("INVALID_SLUG", "标识须为 2-49 位小写字母、数字或连字符", 400)
    return s


def _safe_rel_path(base: Path, rel_path: str) -> Path:
    raw = str(rel_path or "").replace("\\", "/").strip("/")
    if not raw or ".." in raw.split("/") or raw.startswith("/") or ":" in raw:
        raise UserWorkspaceError("INVALID_PATH", "非法文件路径", 400)
    full = (base / raw).resolve()
    if not full.is_relative_to(base.resolve()):
        raise UserWorkspaceError("INVALID_PATH", "路径越界", 400)
    return full


# ==================== Personal Skills ====================

def list_user_skills(user_id: str) -> List[Dict[str, Any]]:
    root = _safe_user_dir(user_id) / "skills"
    if not root.is_dir():
        return []
    entries: List[Dict[str, Any]] = []
    for d in sorted(root.iterdir()):
        if not d.is_dir() or not (d / "SKILL.md").is_file():
            continue
        meta_path = d / ".user_meta.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
        slug = d.name
        entries.append({
            "entry_id": "user-skill-" + hashlib.sha256(f"{user_id}:{slug}".encode("utf-8")).hexdigest()[:20],
            "scope": "user",
            "user_owned": True,
            "editable": True,
            "scripts_enabled": False,
            "name": slug,
            "name_cn": meta.get("name_cn") or slug,
            "version": meta.get("version") or "1.0.0",
            "description": meta.get("description") or "个人自建低碳技能",
            "category": meta.get("category") or "general",
            "tools": [],
            "permissions": [],
            "source": f"user:{slug}",
            "gate": "approved",
            "execution_mode": "readonly_guidance",
            "installed": True,
            "enabled": bool(meta.get("enabled", True)),
            "effective_active": bool(meta.get("enabled", True)),
            "context_eligible": bool(meta.get("enabled", True)),
            "tool_callable": False,
            "admission_status": "approved",
            "error_reason": [],
            "installable": False,
            "status": "user_custom",
        })
    return entries


def create_user_skill(
    user_id: str,
    *,
    slug: str,
    name_cn: str,
    category: str = "general",
    description: str = "",
    skill_md: Optional[str] = None,
) -> Dict[str, Any]:
    clean_slug = _validate_slug(slug)
    title = str(name_cn or clean_slug).strip()
    desc = str(description or f"{title} 个人低碳指导技能").strip()
    skill_dir = _safe_user_dir(user_id) / "skills" / clean_slug
    if skill_dir.exists():
        raise UserWorkspaceError("ALREADY_EXISTS", f"个人技能 {clean_slug} 已存在", 409)
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "references").mkdir(exist_ok=True)

    md_text = skill_md if (isinstance(skill_md, str) and skill_md.strip()) else (
        f"---\nname: {clean_slug}\ndescription: {desc}\nmetadata:\n"
        f"  version: \"1.0.0\"\n  category: \"{category}\"\n  allow-implicit-invocation: \"true\"\n---\n\n"
        f"## When to use\n\n当用户咨询 {title} 相关场景时使用。\n\n# {title}\n\n{desc}\n"
    )
    (skill_dir / "SKILL.md").write_text(md_text, encoding="utf-8")
    (skill_dir / "references" / "guide.md").write_text(
        f"# {title} 参考细则\n\n- 按需加载的三层参考文档。\n", encoding="utf-8"
    )
    problems = validate_package(skill_dir)
    if problems:
        shutil.rmtree(skill_dir, ignore_errors=True)
        raise UserWorkspaceError("INVALID_SKILL", "技能规范校验未通过：" + "；".join(problems), 400)
    (skill_dir / ".user_meta.json").write_text(
        json.dumps({"name_cn": title, "category": category, "description": desc, "version": "1.0.0", "enabled": True}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return next(e for e in list_user_skills(user_id) if e["name"] == clean_slug)


def save_user_skill_file(user_id: str, slug: str, rel_path: str, content: str) -> Dict[str, Any]:
    clean_slug = _validate_slug(slug)
    skill_dir = _safe_user_dir(user_id) / "skills" / clean_slug
    if not skill_dir.is_dir():
        raise UserWorkspaceError("NOT_FOUND", "个人技能不存在", 404)
    target = _safe_rel_path(skill_dir, rel_path)
    if target.suffix.lower() != ".md":
        raise UserWorkspaceError("FORBIDDEN_FILE_TYPE", "个人技能仅允许在线编辑 Markdown (.md) 文件", 403)
    if target.name != "SKILL.md" and not target.resolve().is_relative_to((skill_dir / "references").resolve()):
        raise UserWorkspaceError("FORBIDDEN_PATH", "仅允许编辑 SKILL.md 或 references/*.md", 403)
    target.parent.mkdir(parents=True, exist_ok=True)
    prev = target.read_text(encoding="utf-8") if target.is_file() else None
    target.write_text(str(content or ""), encoding="utf-8")
    if target.name == "SKILL.md":
        problems = validate_package(skill_dir)
        if problems:
            if prev is not None:
                target.write_text(prev, encoding="utf-8")
            raise UserWorkspaceError("INVALID_SKILL", "SKILL.md 校验未通过：" + "；".join(problems), 400)
    return {
        "slug": clean_slug,
        "path": str(target.relative_to(skill_dir)).replace("\\", "/"),
        "size": target.stat().st_size,
        "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
    }


def list_user_skill_files(user_id: str, slug: str) -> List[Dict[str, Any]]:
    clean_slug = _validate_slug(slug)
    skill_dir = _safe_user_dir(user_id) / "skills" / clean_slug
    if not skill_dir.is_dir():
        raise UserWorkspaceError("NOT_FOUND", "个人技能不存在", 404)
    out = []
    for p in sorted(skill_dir.rglob("*")):
        if not p.is_file() or p.name == ".user_meta.json":
            continue
        rel = str(p.relative_to(skill_dir)).replace("\\", "/")
        raw = p.read_bytes()
        out.append({
            "path": rel,
            "size": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "previewable": True,
            "editable": p.suffix.lower() == ".md",
            "content": raw.decode("utf-8", errors="replace"),
        })
    out.sort(key=lambda x: (0 if x["path"] == "SKILL.md" else 1, x["path"]))
    return out


def import_user_skill_zip(user_id: str, slug: str, zip_bytes: bytes, *, name_cn: str = "") -> Dict[str, Any]:
    clean_slug = _validate_slug(slug)
    if not zip_bytes or len(zip_bytes) > _MAX_ZIP_BYTES:
        raise UserWorkspaceError("ZIP_TOO_LARGE", "压缩包为空或超过 2MB 上限", 400)
    stage = _safe_user_dir(user_id) / "_tmp_zip" / clean_slug
    if stage.exists():
        shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True, exist_ok=True)
    try:
        try:
            zf = zipfile.ZipFile(io.BytesIO(zip_bytes))
        except zipfile.BadZipFile:
            raise UserWorkspaceError("BAD_ZIP", "无效的 .zip 压缩包", 400) from None
        with zf:
            infos = [i for i in zf.infolist() if not i.is_dir()]
            if not infos or len(infos) > _MAX_ZIP_FILES:
                raise UserWorkspaceError("ZIP_FILE_COUNT", f"文件数须在 1~{_MAX_ZIP_FILES} 之间", 400)
            total_size = 0
            for info in infos:
                # Symlink check via external_attr unix mode bits
                mode = (info.external_attr >> 16) & 0xFFFF
                if stat.S_ISLNK(mode):
                    raise UserWorkspaceError("ZIP_SLIP_SYMLINK", "压缩包禁止包含符号链接", 400)
                raw_name = info.filename.replace("\\", "/")
                if raw_name.startswith("/") or ":" in raw_name or ".." in raw_name.split("/"):
                    raise UserWorkspaceError("ZIP_SLIP", f"检测到非法路径（防 Zip Slip）：{info.filename}", 400)
                parts = [p for p in raw_name.split("/") if p]
                if not parts:
                    continue
                # Strip single common top folder if matching slug
                if len(parts) > 1 and parts[0] == clean_slug:
                    parts = parts[1:]
                rel = "/".join(parts)
                ext = Path(rel).suffix.lower()
                if parts[0] == "scripts" or ext in _FORBIDDEN_EXTS:
                    raise UserWorkspaceError("FORBIDDEN_SCRIPT", f"个人上传技能禁止包含可执行脚本：{rel}", 403)
                data = zf.read(info)
                total_size += len(data)
                if total_size > _MAX_UNZIP_BYTES:
                    raise UserWorkspaceError("ZIP_UNZIP_LIMIT", "解压后总大小超过 5MB 上限", 400)
                dest = _safe_rel_path(stage, rel)
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)

        if not (stage / "SKILL.md").is_file():
            raise UserWorkspaceError("MISSING_SKILL_MD", "压缩包缺少根目录 SKILL.md", 400)
        problems = validate_package(stage)
        if problems:
            raise UserWorkspaceError("INVALID_SKILL", "技能规范校验未通过：" + "；".join(problems), 400)
        report = scan_package(stage)
        if unauthorized(report, []):
            raise UserWorkspaceError("SAFETY_BLOCKED", "安全静态扫描未通过", 403)

        target = _safe_user_dir(user_id) / "skills" / clean_slug
        if target.exists():
            shutil.rmtree(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(stage), str(target))
        (target / ".user_meta.json").write_text(
            json.dumps({"name_cn": name_cn or clean_slug, "category": "general", "description": f"通过 .zip 导入的个人技能 {clean_slug}", "version": "1.0.0", "enabled": True, "scripts_enabled": False}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return next(e for e in list_user_skills(user_id) if e["name"] == clean_slug)
    finally:
        if stage.exists():
            shutil.rmtree(stage, ignore_errors=True)


def delete_user_skill(user_id: str, slug: str) -> Dict[str, Any]:
    clean_slug = _validate_slug(slug)
    target = _safe_user_dir(user_id) / "skills" / clean_slug
    if not target.is_dir():
        raise UserWorkspaceError("NOT_FOUND", "个人技能不存在", 404)
    shutil.rmtree(target)
    return {"deleted": clean_slug}


def _skill_state_path(user_id: str) -> Path:
    return _safe_user_dir(user_id) / "skill_state.json"


def get_user_skill_state(user_id: str) -> Dict[str, Dict[str, Any]]:
    path = _skill_state_path(user_id)
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


def set_user_skill_installed(user_id: str, slug: str, installed: bool) -> Dict[str, Any]:
    """Per-user uninstall/disable or re-add/enable for market/atomic skills (isolated, never mutates repo)."""
    clean_slug = _validate_slug(slug)
    state = get_user_skill_state(user_id)
    state[clean_slug] = {"installed": bool(installed), "enabled": bool(installed)}
    _skill_state_path(user_id).write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"slug": clean_slug, "installed": bool(installed), "enabled": bool(installed)}


# ==================== Personal & CoW Packs (4-Tab Editable) ====================

def resolve_pack_dir_for_user(user_id: str, pack_id: str) -> tuple[Path, bool]:
    """Return (pack_dir, has_user_override) preferring the user's CoW overlay over official packs/."""
    from skill_market.packs import PLANNED_PACK_IDS
    clean_id = _validate_slug(pack_id)
    if clean_id in PLANNED_PACK_IDS:
        raise UserWorkspaceError("PACK_NOT_LAUNCHED", f"技能包 {clean_id} 正在建设中，暂不可安装、启用或编辑", 403)
    user_dir = _safe_user_dir(user_id) / "packs" / clean_id
    if user_dir.is_dir() and (user_dir / "pack.json").is_file():
        return user_dir, True
    official_dir = paths.PROJECT_ROOT / "packs" / clean_id
    if official_dir.is_dir() and (official_dir / "pack.json").is_file():
        return official_dir, False
    raise UserWorkspaceError("NOT_FOUND", f"技能包 {clean_id} 不存在", 404)


def ensure_user_pack_cow(user_id: str, pack_id: str) -> Path:
    """Materialize a user-isolated Copy-on-Write overlay for a builtin pack on first edit."""
    from skill_market.packs import PLANNED_PACK_IDS
    clean_id = _validate_slug(pack_id)
    if clean_id in PLANNED_PACK_IDS:
        raise UserWorkspaceError("PACK_NOT_LAUNCHED", f"技能包 {clean_id} 正在建设中，禁止写入或启用", 403)
    user_dir = _safe_user_dir(user_id) / "packs" / clean_id
    if user_dir.is_dir() and (user_dir / "pack.json").is_file():
        return user_dir
    official_dir = paths.PROJECT_ROOT / "packs" / clean_id
    if not official_dir.is_dir() or not (official_dir / "pack.json").is_file():
        raise UserWorkspaceError("NOT_FOUND", f"技能包 {clean_id} 不存在", 404)
    user_dir.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(official_dir, user_dir)
    return user_dir


def list_user_packs(user_id: str) -> List[Dict[str, Any]]:
    root = _safe_user_dir(user_id) / "packs"
    if not root.is_dir():
        return []
    user_skills_root = _safe_user_dir(user_id) / "skills"
    packs = []
    for d in sorted(root.iterdir()):
        if not d.is_dir() or not (d / "pack.json").is_file():
            continue
        meta = json.loads((d / "pack.json").read_text(encoding="utf-8"))
        four_tabs = load_pack_four_tabs(d, user_skills_root=user_skills_root)
        is_official_override = (paths.PROJECT_ROOT / "packs" / d.name / "pack.json").is_file()
        packs.append({
            **meta,
            **four_tabs,
            "pack_id": d.name,
            "name": d.name,
            "scope": "pack",
            "kind": "domain_pack",
            "user_owned": not is_official_override,
            "has_user_override": True,
            "is_builtin_override": is_official_override,
            "editable": True,
            "healthy": True,
            "enabled": True,
            "status": "active",
            "installed": True,
            "entry_id": ("pack-" if is_official_override else "user-pack-") + hashlib.sha256((d.name if is_official_override else f"{user_id}:{d.name}").encode("utf-8")).hexdigest()[:20],
            "skill_count": len(four_tabs.get("mounted_skills") or meta.get("skills") or []),
            "gate_count": len((meta.get("orchestration_dag") or {}).get("gates") or []),
            "four_tabs": four_tabs,
        })
    return packs


def create_user_pack(
    user_id: str,
    *,
    pack_id: str,
    name_cn: str,
    domain: str = "travel",
    description: str = "",
    clone_from: Optional[str] = None,
) -> Dict[str, Any]:
    clean_id = _validate_slug(pack_id)
    target = _safe_user_dir(user_id) / "packs" / clean_id
    if target.exists():
        raise UserWorkspaceError("ALREADY_EXISTS", f"个人技能包 {clean_id} 已存在", 409)
    if clone_from:
        src = paths.PROJECT_ROOT / "packs" / str(clone_from).strip()
        if not src.is_dir():
            raise UserWorkspaceError("NOT_FOUND", "源官方技能包不存在", 404)
        shutil.copytree(src, target)
        meta = json.loads((target / "pack.json").read_text(encoding="utf-8"))
        meta["pack_id"] = clean_id
        meta["name_cn"] = name_cn or (meta.get("name_cn", clean_id) + "（个人副本）")
        if description:
            meta["description"] = description
        (target / "pack.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        wf_path = target / "workflow.json"
        if wf_path.is_file():
            wf = json.loads(wf_path.read_text(encoding="utf-8"))
            wf["pack_id"] = clean_id
            wf_path.write_text(json.dumps(wf, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        target.mkdir(parents=True, exist_ok=True)
        (target / "global_requirements").mkdir(exist_ok=True)
        (target / "stage_specs" / "01-需求澄清").mkdir(parents=True, exist_ok=True)
        title = str(name_cn or clean_id).strip()
        desc = str(description or f"{title} 个人低碳编排技能包").strip()
        pack_meta = {
            "pack_id": clean_id,
            "name_cn": title,
            "version": "1.0.0",
            "domain": domain,
            "description": desc,
            "skills": [{"id": "low-carbon-travel", "name_cn": "低碳出行规划", "role": "critical", "mandatory": True}],
            "orchestration_dag": {"nodes": [], "edges": [], "gates": [{"id": "g1", "label": "真实数据核验"}]},
        }
        workflow = {
            "schema_version": "1.0.0",
            "pack_id": clean_id,
            "name": title,
            "simple_request_policy": {"description": "简单请求可快速响应，但不绕过人工卡点。", "allow_short_circuit_for_simple_route": True},
            "global_instructions": {"scope": desc, "anti_forgetting_rules": ["保留已确认约束"]},
            "steps": [
                {"step": 1, "step_name": "需求澄清", "goal": "明确用户目标与约束", "skills": ["low-carbon-travel"], "human_checkpoint": {"required": False, "message": ""}},
                {"step": 2, "step_name": "方案核验与交付", "goal": "确认后交付可执行方案", "skills": ["low-carbon-travel"], "human_checkpoint": {"required": True, "message": "请确认方案参数"}},
            ],
            "skill_routing_rule": {"mode": "explicit_confirm_on_ambiguity", "load_on_demand": True},
        }
        (target / "pack.json").write_text(json.dumps(pack_meta, ensure_ascii=False, indent=2), encoding="utf-8")
        (target / "workflow.json").write_text(json.dumps(workflow, ensure_ascii=False, indent=2), encoding="utf-8")
        (target / "global_requirements" / "platform.md").write_text("# 平台要求（官方维护·只读）\n\n- 严禁绕过人工确认卡点与权限交集。\n", encoding="utf-8")
        (target / "global_requirements" / "business.md").write_text(f"# 业务要求\n\n- {desc}\n", encoding="utf-8")
        (target / "stage_specs" / "01-需求澄清" / "spec.md").write_text("# 阶段 01 · 需求澄清\n\n- 明确关键约束后再执行。\n", encoding="utf-8")
    return next(p for p in list_user_packs(user_id) if p["pack_id"] == clean_id)


def update_user_pack_workflow(user_id: str, pack_id: str, workflow: Dict[str, Any]) -> Dict[str, Any]:
    clean_id = _validate_slug(pack_id)
    target = ensure_user_pack_cow(user_id, clean_id)
    if not isinstance(workflow, dict) or not isinstance(workflow.get("steps"), list) or not workflow["steps"]:
        raise UserWorkspaceError("INVALID_WORKFLOW", "workflow.json 必须包含非空 steps 数组", 400)
    workflow = dict(workflow)
    workflow["pack_id"] = clean_id
    (target / "workflow.json").write_text(json.dumps(workflow, ensure_ascii=False, indent=2), encoding="utf-8")
    return load_pack_four_tabs(target, user_skills_root=_safe_user_dir(user_id) / "skills")


def update_user_pack_business(user_id: str, pack_id: str, content: str) -> Dict[str, Any]:
    clean_id = _validate_slug(pack_id)
    target = ensure_user_pack_cow(user_id, clean_id)
    gr = target / "global_requirements"
    gr.mkdir(exist_ok=True)
    (gr / "business.md").write_text(str(content or ""), encoding="utf-8")
    return load_pack_four_tabs(target, user_skills_root=_safe_user_dir(user_id) / "skills")


def save_user_pack_stage_file(user_id: str, pack_id: str, stage_dir: str, filename: str, content: str) -> Dict[str, Any]:
    clean_id = _validate_slug(pack_id)
    target = ensure_user_pack_cow(user_id, clean_id)
    stage_clean = str(stage_dir or "").strip().replace("\\", "/").strip("/")
    fname = str(filename or "spec.md").strip().replace("\\", "/").strip("/")
    if not fname.endswith(".md"):
        fname += ".md"
    dest = _safe_rel_path(target / "stage_specs", f"{stage_clean}/{fname}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(str(content or ""), encoding="utf-8")
    return load_pack_four_tabs(target, user_skills_root=_safe_user_dir(user_id) / "skills")


def delete_user_pack_stage_file(user_id: str, pack_id: str, rel_path: str) -> Dict[str, Any]:
    clean_id = _validate_slug(pack_id)
    target = ensure_user_pack_cow(user_id, clean_id)
    raw_rel = str(rel_path or "").strip().replace("\\", "/").lstrip("/")
    if raw_rel.startswith("stage_specs/"):
        raw_rel = raw_rel[len("stage_specs/"):]
    dest = _safe_rel_path(target / "stage_specs", raw_rel)
    if not dest.is_file():
        raise UserWorkspaceError("NOT_FOUND", "阶段规范文件不存在", 404)
    dest.unlink()
    return load_pack_four_tabs(target, user_skills_root=_safe_user_dir(user_id) / "skills")


def update_user_pack_skills(user_id: str, pack_id: str, skills: List[Dict[str, Any]]) -> Dict[str, Any]:
    clean_id = _validate_slug(pack_id)
    target = ensure_user_pack_cow(user_id, clean_id)
    if not isinstance(skills, list):
        raise UserWorkspaceError("INVALID_SKILLS", "skills 必须为数组", 400)
    meta = json.loads((target / "pack.json").read_text(encoding="utf-8"))
    norm_skills: List[Dict[str, Any]] = []
    mounted_slugs: List[str] = []
    for item in skills:
        if isinstance(item, str):
            sid = item.strip().replace("_", "-")
            if sid and sid not in mounted_slugs:
                mounted_slugs.append(sid)
                norm_skills.append({"id": sid, "name_cn": sid, "role": "critical", "version": "1.0.0"})
        elif isinstance(item, dict):
            sid = str(item.get("id") or item.get("slug") or item.get("name") or "").strip().replace("_", "-")
            if sid and sid not in mounted_slugs:
                mounted_slugs.append(sid)
                norm_skills.append({
                    "id": sid,
                    "name_cn": str(item.get("name_cn") or item.get("name") or sid),
                    "role": str(item.get("role") or "critical"),
                    "version": str(item.get("version") or "1.0.0"),
                })
    meta["skills"] = norm_skills
    (target / "pack.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    wf_path = target / "workflow.json"
    if wf_path.is_file():
        wf = json.loads(wf_path.read_text(encoding="utf-8"))
        wf["mounted_skills"] = mounted_slugs
        wf_path.write_text(json.dumps(wf, ensure_ascii=False, indent=2), encoding="utf-8")
    return load_pack_four_tabs(target, user_skills_root=_safe_user_dir(user_id) / "skills")


def reset_user_pack(user_id: str, pack_id: str) -> Dict[str, Any]:
    """Delete a user's CoW overlay for an official builtin pack and restore official defaults."""
    clean_id = _validate_slug(pack_id)
    official_dir = paths.PROJECT_ROOT / "packs" / clean_id
    if not official_dir.is_dir() or not (official_dir / "pack.json").is_file():
        raise UserWorkspaceError("NOT_FOUND", "仅官方内置技能包支持恢复官方默认", 404)
    overlay_dir = _safe_user_dir(user_id) / "packs" / clean_id
    if overlay_dir.is_dir():
        shutil.rmtree(overlay_dir)
    return {
        "pack_id": clean_id,
        "has_user_override": False,
        "four_tabs": load_pack_four_tabs(official_dir, user_skills_root=_safe_user_dir(user_id) / "skills"),
    }


def delete_user_pack(user_id: str, pack_id: str) -> Dict[str, Any]:
    clean_id = _validate_slug(pack_id)
    target = _safe_user_dir(user_id) / "packs" / clean_id
    if not target.is_dir():
        raise UserWorkspaceError("NOT_FOUND", "个人技能包不存在", 404)
    shutil.rmtree(target)
    return {"deleted": clean_id}
