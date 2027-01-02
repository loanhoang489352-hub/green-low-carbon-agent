"""
技能市场路由(Skill Market)

端点:
  GET  /api/skills                 目录列表(q/scope 过滤)—— builtin/local/installed/remote
  GET  /api/skills/installed       已安装清单
  POST /api/skills/install         安装(local:/gh:/url:/catalog:)
  POST /api/skills/uninstall       卸载
  POST /api/skills/update          更新(按原来源重装)
  POST /api/skills/toggle          启用/禁用
  GET  /api/skills/doctor          自检(清单/入口/依赖/校验和/权限)
  POST /api/skills/catalog/refresh 刷新远程目录缓存

安装类操作会执行第三方代码,因此:
  - 全部需要登录
  - 写操作记审计
  - 安装前过静态安全扫描,未声明权限的危险调用直接拒绝
"""

from __future__ import annotations


def register_skill_market_routes(registry) -> None:
    """注册技能市场路由"""

    from server.errors import APIError
    from server.middleware.audit import record_audit
    from skill_market import InstallError, SkillCatalog, SkillInstaller
    from skill_market.doctor import doctor_all

    def _audit(user_id: str, action: str, target: str, status: int = 200) -> None:
        try:
            record_audit(action=action, user_id=user_id, target=target, status_code=status)
        except Exception:
            pass

    def _current_user_id(handler) -> str:
        current = getattr(handler, "current_user", None) or {}
        user_id = str(current.get("user_id") or "").strip()
        if not user_id:
            raise APIError("UNAUTHORIZED", "需要登录")
        return user_id

    # ---------- 目录 ----------

    def skills_list(handler, data=None):
        from urllib.parse import parse_qs, urlparse

        user_id = _current_user_id(handler)
        query = parse_qs(urlparse(handler.path).query)
        q = (query.get("q", [""])[0] or "").strip()
        scope = (query.get("scope", ["all"])[0] or "all").strip()
        refresh = (query.get("refresh", ["0"])[0] or "").lower() in ("1", "true", "yes")
        catalog = SkillCatalog()
        entries = catalog.search(q, scope=scope) if q else catalog.all_entries(scope=scope, refresh=refresh)
        from skill_market.packs import DomainPackCatalog
        from skill_market.user_workspace import get_user_skill_state, list_user_packs, list_user_skills
        user_skill_state = get_user_skill_state(user_id)
        entries = list(entries)
        for idx, item in enumerate(entries):
            slug_key = str(item.get("name") or "").strip().lower().replace("_", "-")
            if slug_key in user_skill_state:
                st = user_skill_state[slug_key]
                updated = dict(item)
                inst = bool(st.get("installed", True))
                updated["installed"] = inst
                updated["enabled"] = inst
                updated["effective_active"] = inst
                updated["context_eligible"] = inst
                updated["user_uninstalled"] = not inst
                updated["status"] = "active" if inst else "uninstalled"
                entries[idx] = updated
        packs = DomainPackCatalog().list_packs(query=q, include_planned=True)
        for p in packs:
            if p.get("release_status") != "planned":
                p["editable"] = True
            p["has_user_override"] = False
        if scope in ("all", "user", "installed"):
            u_skills = list_user_skills(user_id)
            if q:
                ql = q.lower()
                u_skills = [s for s in u_skills if ql in s["name"].lower() or ql in s["name_cn"].lower() or ql in s["description"].lower()]
            entries = entries + u_skills
        if scope in ("all", "pack", "user"):
            u_packs = list_user_packs(user_id)
            if q:
                ql = q.lower()
                u_packs = [p for p in u_packs if ql in p["pack_id"].lower() or ql in p.get("name_cn", "").lower()]
            override_map = {p["pack_id"]: p for p in u_packs}
            merged_packs = []
            seen_pids = set()
            for p in packs:
                pid = p["pack_id"]
                seen_pids.add(pid)
                merged_packs.append(override_map.get(pid, p))
            for p in u_packs:
                if p["pack_id"] not in seen_pids:
                    merged_packs.append(p)
            packs = merged_packs
        handler.send_json(
            {
                "skills": entries,
                "count": len(entries),
                "packs": packs,
                "pack_count": len(packs),
                "scopes": ["builtin", "system", "local", "installed", "remote"],
                "query": q,
                "scope": scope,
            }
        )

    def skills_installed(handler, data=None):
        _current_user_id(handler)
        from skill_market import SkillCatalog

        entries = SkillCatalog().installed_entries()
        handler.send_json({"skills": entries, "count": len(entries)})

    def skill_files(handler, data=None):
        _current_user_id(handler)
        from urllib.parse import parse_qs, urlsplit
        from skill_market.files import SkillFiles, FileBrowseError
        query = parse_qs(urlsplit(handler.path).query)
        one = lambda name: query.get(name, [''])[0]
        try:
            browser = SkillFiles()
            payload = (browser.read(one('entry_id'), one('origin_id'), one('path'), one('sha256'))
                       if urlsplit(handler.path).path == '/api/skills/file'
                       else browser.inventory(one('entry_id'), one('origin_id')))
        except FileBrowseError as error:
            raise APIError(error.code, error.message, status=error.status) from None
        except (OSError, ValueError, TypeError):
            raise APIError('DEPENDENCY_DOWN', '技能文件暂不可读取，请刷新或稍后重试。') from None
        handler.send_json(payload)

    # ---------- 安装 / 卸载 ----------

    def skills_install(handler, data):
        import os
        from pathlib import Path
        from paths import PROJECT_ROOT
        user_id = _current_user_id(handler)
        source = str(data.get("source") or "").strip()
        name = data.get("name")
        force = bool(data.get("force"))
        if not source:
            raise APIError("BAD_REQUEST", "请提供安装来源(source)。")
        # 公网实例严格限制: 仅允许安装已通过质量门禁(gate=approved)的官方本地技能包
        if os.environ.get("PUBLIC_GATEWAY", "false").lower() in ("1", "true", "yes", "on"):
            from skill_market import SkillCatalog
            approved_locals = SkillCatalog().local_entries()
            def _norm_local(src: str) -> str:
                if not src.startswith("local:"):
                    return ""
                p = Path(src[len("local:"):]).expanduser()
                if not p.is_absolute():
                    p = (PROJECT_ROOT / p).resolve()
                else:
                    p = p.resolve()
                return p.as_posix().lower()
            req_norm = _norm_local(source)
            matched = [e for e in approved_locals if e.get("gate") == "approved" and _norm_local(str(e.get("source") or "")) == req_norm and req_norm]
            if not matched:
                _audit(user_id, "skill.install", source, status=403)
                raise APIError("FORBIDDEN", "公网环境仅允许安装已通过人工审核的官方本地技能包。", status=403)
        installer = SkillInstaller()
        try:
            record = installer.install(source, name=str(name) if name else None, force=force)
        except InstallError as error:
            _audit(user_id, "skill.install", source, status=400)
            raise APIError("BAD_REQUEST", error.message, reason_code="SKILL_INSTALL_FAILED",
                           detail=error.detail) from None
        except Exception as error:
            _audit(user_id, "skill.install", source, status=500)
            raise APIError("INTERNAL", "技能安装失败,请稍后重试。") from error
        _audit(user_id, "skill.install", record.get("name", source))
        handler.send_json(
            {
                "status": record.get("status", "installed"),
                "skill": record,
                "effective_active": bool(record.get("effective_active", False)),
                "admission_status": record.get("admission_status", "approved"),
                "error_reason": list(record.get("error_reason") or []),
                "execution_mode": record.get("execution_mode", "executable"),
                "applied": record.get("applied"),
            }
        )

    def skills_uninstall(handler, data):
        user_id = _current_user_id(handler)
        name = str(data.get("name") or "").strip()
        if not name:
            raise APIError("BAD_REQUEST", "请提供技能名称。")
        installer = SkillInstaller()
        try:
            result = installer.uninstall(name)
        except InstallError as error:
            raise APIError("NOT_FOUND", error.message) from None
        _audit(user_id, "skill.uninstall", name)
        handler.send_json(result)

    def skills_update(handler, data):
        user_id = _current_user_id(handler)
        name = str(data.get("name") or "").strip()
        if not name:
            raise APIError("BAD_REQUEST", "请提供技能名称。")
        installer = SkillInstaller()
        try:
            result = installer.update(name)
        except InstallError as error:
            raise APIError("BAD_REQUEST", error.message) from None
        _audit(user_id, "skill.update", name)
        handler.send_json(
            {
                "status": result.get("status", "updated"),
                "skill": result,
                "effective_active": bool(result.get("effective_active", False)),
                "admission_status": result.get("admission_status", "approved"),
                "error_reason": list(result.get("error_reason") or []),
                "execution_mode": result.get("execution_mode", "executable"),
                "applied": result.get("applied"),
            }
        )

    def skills_rollback(handler, data):
        user_id = _current_user_id(handler)
        name = str(data.get("name") or "").strip()
        remove = bool(data.get("remove", False))
        if not name:
            raise APIError("BAD_REQUEST", "请提供技能名称。")
        installer = SkillInstaller()
        try:
            result = installer.rollback(name, remove=remove)
        except InstallError as error:
            raise APIError("NOT_FOUND", error.message) from None
        _audit(user_id, "skill.rollback", name)
        handler.send_json(result)

    def skills_toggle(handler, data):
        user_id = _current_user_id(handler)
        name = str(data.get("name") or "").strip()
        enabled = bool(data.get("enabled", True))
        if not name:
            raise APIError("BAD_REQUEST", "请提供技能名称。")
        installer = SkillInstaller()
        try:
            result = installer.set_enabled(name, enabled)
        except InstallError as error:
            builtin_names = {e.get("name") for e in SkillCatalog().builtin_entries()}
            if name in builtin_names:
                raise APIError("BAD_REQUEST", "内置技能不可通过扩展开关修改，仅支持管理已安装扩展。") from None
            raise APIError("NOT_FOUND", error.message) from None
        _audit(user_id, "skill.toggle", name)
        handler.send_json(result)

    # ---------- 自检 / 刷新 ----------

    def skills_doctor(handler, data=None):
        _current_user_id(handler)
        from skill_market.packs import doctor_packs
        result = doctor_all()
        if isinstance(result, dict):
            result["domain_packs"] = doctor_packs()
        handler.send_json(result)

    def packs_list(handler, data=None):
        from urllib.parse import parse_qs, urlparse
        from skill_market.packs import DomainPackCatalog

        _current_user_id(handler)
        query = parse_qs(urlparse(handler.path).query)
        q = (query.get("q", [""])[0] or "").strip()
        domain = (query.get("domain", ["all"])[0] or "all").strip()
        packs = DomainPackCatalog().list_packs(domain=domain, query=q, include_planned=True)
        handler.send_json({"packs": packs, "count": len(packs), "domain": domain, "query": q})

    def packs_detail(handler, data=None):
        import json as _json
        from urllib.parse import parse_qs, urlparse
        from skill_market.pack_workflow import load_pack_four_tabs
        from skill_market.user_workspace import UserWorkspaceError, _safe_user_dir, resolve_pack_dir_for_user

        user_id = _current_user_id(handler)
        query = parse_qs(urlparse(handler.path).query)
        pack_id = (query.get("pack_id", [""])[0] or "").strip()
        try:
            pack_dir, has_override = resolve_pack_dir_for_user(user_id, pack_id)
        except UserWorkspaceError as exc:
            raise APIError(exc.code, exc.message, status=exc.status) from None
        meta = _json.loads((pack_dir / "pack.json").read_text(encoding="utf-8"))
        tabs = load_pack_four_tabs(pack_dir, user_skills_root=_safe_user_dir(user_id) / "skills")
        pack = {
            **meta,
            **tabs,
            "pack_id": pack_dir.name,
            "editable": True,
            "has_user_override": has_override,
            "four_tabs": tabs,
        }
        handler.send_json({"pack": pack, "four_tabs": tabs, "has_user_override": has_override, "editable": True})

    def packs_file(handler, data=None):
        from urllib.parse import parse_qs, urlparse
        from skill_market.pack_workflow import read_pack_doc_file, PackWorkflowError
        from skill_market.user_workspace import UserWorkspaceError, resolve_pack_dir_for_user

        user_id = _current_user_id(handler)
        query = parse_qs(urlparse(handler.path).query)
        pack_id = (query.get("pack_id", [""])[0] or "").strip()
        rel_path = (query.get("path", [""])[0] or "").strip()
        if not pack_id or "/" in pack_id or "\\" in pack_id or ".." in pack_id:
            raise APIError("BAD_REQUEST", "无效的技能包标识")
        try:
            pack_dir, has_override = resolve_pack_dir_for_user(user_id, pack_id)
        except UserWorkspaceError as exc:
            raise APIError(exc.code, exc.message, status=exc.status) from None
        try:
            payload = read_pack_doc_file(pack_dir, rel_path)
        except PackWorkflowError as exc:
            raise APIError("BAD_REQUEST", str(exc)) from None
        payload["has_user_override"] = has_override
        handler.send_json({"pack_id": pack_id, **payload})

    def skills_catalog_refresh(handler, data):
        _current_user_id(handler)
        from skill_market import SkillCatalog

        entries = SkillCatalog().remote_entries(refresh=True)
        handler.send_json({"status": "refreshed", "count": len(entries), "skills": entries})

    def _run_user_ws(handler, fn):
        from skill_market.user_workspace import UserWorkspaceError
        try:
            handler.send_json(fn())
        except UserWorkspaceError as exc:
            raise APIError(exc.code, exc.message, status=exc.status) from None

    def user_skill_create(handler, data=None):
        user_id = _current_user_id(handler)
        body = data or {}
        from skill_market.user_workspace import create_user_skill
        _run_user_ws(handler, lambda: {"skill": create_user_skill(
            user_id,
            slug=body.get("slug", ""),
            name_cn=body.get("name_cn", ""),
            category=body.get("category", "general"),
            description=body.get("description", ""),
            skill_md=body.get("skill_md"),
        )})

    def user_skill_save_file(handler, data=None):
        user_id = _current_user_id(handler)
        body = data or {}
        from skill_market.user_workspace import save_user_skill_file
        _run_user_ws(handler, lambda: {"file": save_user_skill_file(
            user_id, body.get("slug", ""), body.get("path", ""), body.get("content", "")
        )})

    def user_skill_upload_zip(handler, data=None):
        import base64
        user_id = _current_user_id(handler)
        body = data or {}
        from skill_market.user_workspace import import_user_skill_zip
        raw_b64 = str(body.get("zip_base64") or "")
        try:
            raw_bytes = base64.b64decode(raw_b64, validate=True)
        except Exception:
            raise APIError("BAD_ZIP", "无效的 Base64 压缩包内容", status=400) from None
        _run_user_ws(handler, lambda: {"skill": import_user_skill_zip(
            user_id, body.get("slug", ""), raw_bytes, name_cn=body.get("name_cn", "")
        )})

    def user_skill_delete(handler, data=None):
        user_id = _current_user_id(handler)
        body = data or {}
        from skill_market.user_workspace import delete_user_skill
        _run_user_ws(handler, lambda: delete_user_skill(user_id, body.get("slug", "")))

    def user_pack_create(handler, data=None):
        user_id = _current_user_id(handler)
        body = data or {}
        from skill_market.user_workspace import create_user_pack
        _run_user_ws(handler, lambda: {"pack": create_user_pack(
            user_id,
            pack_id=body.get("pack_id", ""),
            name_cn=body.get("name_cn", ""),
            domain=body.get("domain", "travel"),
            description=body.get("description", ""),
            clone_from=body.get("clone_from"),
        )})

    def user_pack_workflow(handler, data=None):
        user_id = _current_user_id(handler)
        body = data or {}
        from skill_market.user_workspace import update_user_pack_workflow
        _run_user_ws(handler, lambda: {"four_tabs": update_user_pack_workflow(
            user_id, body.get("pack_id", ""), body.get("workflow")
        )})

    def user_pack_business(handler, data=None):
        user_id = _current_user_id(handler)
        body = data or {}
        from skill_market.user_workspace import update_user_pack_business
        _run_user_ws(handler, lambda: {"four_tabs": update_user_pack_business(
            user_id, body.get("pack_id", ""), body.get("content", "")
        )})

    def user_pack_stage_file(handler, data=None):
        user_id = _current_user_id(handler)
        body = data or {}
        from skill_market.user_workspace import save_user_pack_stage_file
        _run_user_ws(handler, lambda: {"four_tabs": save_user_pack_stage_file(
            user_id, body.get("pack_id", ""), body.get("stage_dir", ""), body.get("filename", "spec.md"), body.get("content", "")
        )})

    def user_pack_skills(handler, data=None):
        user_id = _current_user_id(handler)
        body = data or {}
        from skill_market.user_workspace import update_user_pack_skills
        _run_user_ws(handler, lambda: {"four_tabs": update_user_pack_skills(
            user_id, body.get("pack_id", ""), body.get("skills")
        )})

    def user_pack_delete(handler, data=None):
        user_id = _current_user_id(handler)
        body = data or {}
        from skill_market.user_workspace import delete_user_pack
        _run_user_ws(handler, lambda: delete_user_pack(user_id, body.get("pack_id", "")))

    def user_pack_stage_delete(handler, data=None):
        user_id = _current_user_id(handler)
        body = data or {}
        from skill_market.user_workspace import delete_user_pack_stage_file
        _run_user_ws(handler, lambda: {"four_tabs": delete_user_pack_stage_file(
            user_id, body.get("pack_id", ""), body.get("path", "")
        )})

    def user_pack_reset(handler, data=None):
        user_id = _current_user_id(handler)
        body = data or {}
        from skill_market.user_workspace import reset_user_pack
        _run_user_ws(handler, lambda: reset_user_pack(user_id, body.get("pack_id", "")))

    def user_skill_visibility(handler, data=None):
        user_id = _current_user_id(handler)
        body = data or {}
        from skill_market.user_workspace import set_user_skill_installed
        _run_user_ws(handler, lambda: set_user_skill_installed(
            user_id, body.get("slug", ""), bool(body.get("installed", True))
        ))

    registry.add_route("GET", "/api/skills", skills_list, auth_required=True,
                       description="技能市场目录(builtin/local/installed/remote + packs)")
    registry.add_route("GET", "/api/packs", packs_list, auth_required=True,
                       description="领域能力包目录(JSON编排DAG/知识库/MCP/HTML报告)")
    registry.add_route("GET", "/api/packs/detail", packs_detail, auth_required=True,
                       description="领域能力包详情、JSON流程编排与四Tab数据")
    registry.add_route("GET", "/api/packs/file", packs_file, auth_required=True,
                       description="技能包全局要求与阶段规范只读预览")
    registry.add_route("GET", "/api/skills/installed", skills_installed, auth_required=True,
                       description="已安装技能清单")
    registry.add_route('GET', '/api/skills/files', skill_files, auth_required=True, description='技能包来源与文件目录')
    registry.add_route('GET', '/api/skills/file', skill_files, auth_required=True, description='技能文件只读文本预览')
    registry.add_route("POST", "/api/skills/install", skills_install, auth_required=True,
                       description="安装技能包(local:/gh:/url:/catalog:)")
    registry.add_route("POST", "/api/skills/uninstall", skills_uninstall, auth_required=True,
                       description="卸载技能包")
    registry.add_route("POST", "/api/skills/update", skills_update, auth_required=True,
                       description="按原来源更新技能包")
    registry.add_route("POST", "/api/skills/rollback", skills_rollback, auth_required=True,
                       description="回退已安装技能包(不影响内置技能)")
    registry.add_route("POST", "/api/skills/toggle", skills_toggle, auth_required=True,
                       description="启用/禁用已安装技能包")
    registry.add_route("GET", "/api/skills/doctor", skills_doctor, auth_required=True,
                       description="技能包自检(清单/入口/依赖/校验和/权限)")
    registry.add_route("POST", "/api/skills/catalog/refresh", skills_catalog_refresh,
                       auth_required=True, description="刷新远程技能目录缓存")
    registry.add_route("POST", "/api/skills/user/create", user_skill_create, auth_required=True, description="新建个人自建技能")
    registry.add_route("POST", "/api/skills/user/file", user_skill_save_file, auth_required=True, description="在线编辑个人技能 Markdown 文件")
    registry.add_route("POST", "/api/skills/user/upload-zip", user_skill_upload_zip, auth_required=True, description="上传 .zip 创建或更新个人技能")
    registry.add_route("POST", "/api/skills/user/delete", user_skill_delete, auth_required=True, description="删除个人自建技能")
    registry.add_route("POST", "/api/skills/user/visibility", user_skill_visibility, auth_required=True, description="按用户卸载或重新加入原子技能")
    registry.add_route("POST", "/api/packs/user/create", user_pack_create, auth_required=True, description="新建或复制个人技能包")
    registry.add_route("POST", "/api/packs/user/workflow", user_pack_workflow, auth_required=True, description="编辑技能包 workflow.json (支持内置包CoW)")
    registry.add_route("POST", "/api/packs/user/business", user_pack_business, auth_required=True, description="编辑技能包业务要求 (支持内置包CoW)")
    registry.add_route("POST", "/api/packs/user/stage-file", user_pack_stage_file, auth_required=True, description="新建或编辑技能包阶段规范 (支持内置包CoW)")
    registry.add_route("POST", "/api/packs/user/stage-delete", user_pack_stage_delete, auth_required=True, description="删除技能包阶段规范文件 (支持内置包CoW)")
    registry.add_route("POST", "/api/packs/user/skills", user_pack_skills, auth_required=True, description="编辑技能包挂载原子技能 (支持内置包CoW)")
    registry.add_route("POST", "/api/packs/user/reset", user_pack_reset, auth_required=True, description="恢复官方技能包默认配置")
    registry.add_route("POST", "/api/packs/user/delete", user_pack_delete, auth_required=True, description="删除个人技能包")


__all__ = ["register_skill_market_routes"]
