"""
技能包安装器

支持四类来源:
  local:<路径>                    本地目录(开发/内测)
  gh:<owner>/<repo>[/<子目录>]     GitHub 仓库(默认分支 main)
  url:<https://...zip|.tar.gz>     直链压缩包
  catalog:<名字>                  远程目录里的一条(取其 source 再走上面的流程)

安装流程(每一步都可回滚):
  1. 取包 → 2. 解压到临时目录 → 3. 解析清单 → 4. 清单校验
  → 5. 静态安全扫描(未声明权限的危险调用 → 直接拒绝)
  → 6. 计算校验和 → 7. 原子落盘到 installed/<name>/
  → 8. 写安装记录 → 9. 热加载(注册工具/技能)

解压做了 zip-slip 防护(归档内路径越界直接拒绝)。
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import tarfile
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from paths import PROJECT_ROOT, SKILL_MARKET_DIR, SKILL_MARKET_TMP

from . import store
from .catalog import SkillCatalog
from .manifest import ManifestError, SkillManifest, compute_checksum
from .safety import ScanReport, scan_package, unauthorized

_log = logging.getLogger("skill_market")

_MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
_MAX_FILES = 2000


class InstallError(RuntimeError):
    """安装失败(带可展示给用户的原因)。"""

    def __init__(self, message: str, detail: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.message = message
        self.detail = detail or {}


class SkillInstaller:
    """技能包安装 / 卸载 / 更新。"""

    def __init__(self, catalog: Optional[SkillCatalog] = None):
        self.catalog = catalog or SkillCatalog()

    # ================= 安装 =================

    def install(
        self,
        source: str,
        *,
        name: Optional[str] = None,
        force: bool = False,
        enabled: bool = True,
    ) -> Dict[str, Any]:
        """安装一个技能包,返回安装记录(含安全扫描结果)。"""
        source = (source or "").strip()
        if not source:
            raise InstallError("安装来源不能为空")

        resolved_source, temp_dir = self._materialize(source)
        try:
            pkg_dir = self._locate_package(temp_dir, name)
            manifest = self._read_manifest(pkg_dir)
            errors = manifest.validate()
            if errors:
                raise InstallError("技能包清单校验未通过", {"errors": errors})

            report = scan_package(pkg_dir)
            violations = unauthorized(report, manifest.permissions)
            if violations:
                raise InstallError(
                    "技能包使用了未声明的敏感能力,已拒绝安装",
                    {
                        "violations": [v.to_dict() for v in violations],
                        "hint": "在 skill.json 的 permissions 里声明所需权限并重新审核",
                    },
                )

            checksum = compute_checksum(pkg_dir)
            if manifest.sha256 and manifest.sha256 != checksum:
                raise InstallError(
                    "技能包校验和不匹配(可能被篡改或已变更)",
                    {"expected": manifest.sha256, "actual": checksum},
                )

            target = SKILL_MARKET_DIR / "installed" / manifest.name
            installed_dir = self._commit(pkg_dir, target)

            record = {
                "name": manifest.name,
                "version": manifest.version,
                "source": resolved_source,
                "installed_at": time.time(),
                "updated_at": time.time(),
                "enabled": enabled,
                "checksum": checksum,
                "path": str(installed_dir),
                "manifest": manifest.to_dict(),
                "status": "installed",
            }
            store.upsert_install(record)

            execution_mode = self._execution_mode(installed_dir, manifest.to_dict())
            applied = self._apply(manifest.name)
            state_info = self._reconcile_applied(manifest.name, record, enabled, applied, execution_mode)
            record.update(state_info)
            record["applied"] = applied
            record["scan"] = report.to_dict()
            return record
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    # ================= 卸载 / 更新 =================

    def uninstall(self, name: str) -> Dict[str, Any]:
        record = store.get_install(name)
        if not record:
            raise InstallError(f"技能 '{name}' 未安装")
        from .loader import get_package_loader

        get_package_loader().unload(name)
        path = Path(record.get("path") or "")
        if path.is_dir() and path.name == name:
            shutil.rmtree(path, ignore_errors=True)
        store.remove_install(name)
        store.set_state(f"install_meta:{name}", "")
        return {
            "name": name,
            "status": "uninstalled",
            "effective_active": False,
            "admission_status": "uninstalled",
            "error_reason": [],
        }

    def rollback(self, name: str, *, remove: bool = False) -> Dict[str, Any]:
        """回退已安装扩展(仅影响扩展,不触碰内置技能)。"""
        record = store.get_install(name)
        if not record:
            raise InstallError(f"技能 '{name}' 未安装")
        if remove:
            return self.uninstall(name)
        from .loader import get_package_loader

        applied = get_package_loader().unload(name)
        record["enabled"] = False
        record["status"] = "rolled_back"
        record["updated_at"] = time.time()
        store.upsert_install(record)
        execution_mode = self._execution_mode(Path(record.get("path") or ""), record.get("manifest") or {})
        self._save_meta(
            name,
            admission_status="rolled_back",
            error_reason=[],
            effective_active=False,
            registration_empty=False,
            execution_mode=execution_mode,
        )
        return {
            "name": name,
            "status": "rolled_back",
            "enabled": False,
            "effective_active": False,
            "admission_status": "rolled_back",
            "error_reason": [],
            "execution_mode": execution_mode,
            "applied": applied,
        }

    def update(self, name: str) -> Dict[str, Any]:
        record = store.get_install(name)
        if not record:
            raise InstallError(f"技能 '{name}' 未安装")
        source = record.get("source") or ""
        if not source:
            raise InstallError(f"技能 '{name}' 缺少可更新的来源")
        result = self.install(source, name=name)
        if result.get("status") == "installed":
            result["status"] = "updated"
        return result

    def set_enabled(self, name: str, enabled: bool) -> Dict[str, Any]:
        record = store.get_install(name)
        if not record:
            raise InstallError(f"技能 '{name}' 未安装")
        from .loader import get_package_loader

        execution_mode = self._execution_mode(Path(record.get("path") or ""), record.get("manifest") or {})
        if enabled:
            store.set_enabled(name, True)
            applied = self._apply(name)
            state_info = self._reconcile_applied(name, record, True, applied, execution_mode)
            return {
                "name": name,
                "enabled": state_info["enabled"],
                "status": state_info["status"],
                "effective_active": state_info["effective_active"],
                "admission_status": state_info["admission_status"],
                "error_reason": state_info["error_reason"],
                "execution_mode": execution_mode,
                "applied": applied,
            }
        # 禁用 = 真正从运行时撤下(工具/技能/路由全部回滚),不影响同名内置技能
        store.set_enabled(name, False)
        applied = get_package_loader().unload(name)
        self._save_meta(
            name,
            admission_status="disabled",
            error_reason=[],
            effective_active=False,
            registration_empty=False,
            execution_mode=execution_mode,
        )
        return {
            "name": name,
            "enabled": False,
            "status": "disabled",
            "effective_active": False,
            "admission_status": "disabled",
            "error_reason": [],
            "execution_mode": execution_mode,
            "applied": applied,
        }

    # ================= 内部 =================

    @staticmethod
    def _execution_mode(pkg_dir: Path, manifest: Dict[str, Any]) -> str:
        entry_rel = str((manifest or {}).get("entry") or "").strip()
        has_entry = bool(entry_rel and pkg_dir.is_dir() and (pkg_dir / entry_rel).is_file())
        has_tools = bool((manifest or {}).get("requires_tools"))
        has_scripts = pkg_dir.is_dir() and (pkg_dir / "scripts").is_dir() and any((pkg_dir / "scripts").iterdir())
        return "executable" if (has_entry or has_tools or has_scripts) else "readonly_guidance"

    @staticmethod
    def _save_meta(
        name: str,
        *,
        admission_status: str,
        error_reason: List[str],
        effective_active: bool,
        registration_empty: bool,
        execution_mode: str,
    ) -> None:
        payload = {
            "admission_status": admission_status,
            "error_reason": list(error_reason),
            "effective_active": bool(effective_active),
            "registration_empty": bool(registration_empty),
            "execution_mode": execution_mode,
        }
        store.set_state(f"install_meta:{name}", json.dumps(payload, ensure_ascii=False))

    def _reconcile_applied(
        self,
        name: str,
        record: Dict[str, Any],
        requested_enabled: bool,
        applied: Dict[str, Any],
        execution_mode: str,
    ) -> Dict[str, Any]:
        applied_status = str((applied or {}).get("status") or "")
        failure_statuses = {"admission_rejected", "error", "bad_manifest", "missing_entry", "missing_files"}
        if not requested_enabled:
            self._save_meta(
                name,
                admission_status="disabled",
                error_reason=[],
                effective_active=False,
                registration_empty=False,
                execution_mode=execution_mode,
            )
            return {
                "enabled": False,
                "status": "installed",
                "effective_active": False,
                "admission_status": "disabled",
                "error_reason": [],
                "execution_mode": execution_mode,
            }

        if applied_status in failure_statuses:
            reasons: List[str] = []
            if isinstance(applied.get("errors"), list):
                reasons.extend(str(e) for e in applied["errors"] if e)
            if applied.get("reason") and str(applied["reason"]) not in reasons:
                reasons.insert(0, str(applied["reason"]))
            if applied.get("error") and str(applied["error"]) not in reasons:
                reasons.append(str(applied["error"]))
            if not reasons:
                reasons = [applied_status or "error"]
            admission_status = "admission_rejected" if applied_status in ("admission_rejected", "bad_manifest") else "error"
            record["enabled"] = False
            record["status"] = admission_status
            record["updated_at"] = time.time()
            store.upsert_install(record)
            self._save_meta(
                name,
                admission_status=admission_status,
                error_reason=reasons,
                effective_active=False,
                registration_empty=False,
                execution_mode=execution_mode,
            )
            return {
                "enabled": False,
                "status": admission_status,
                "effective_active": False,
                "admission_status": admission_status,
                "error_reason": reasons,
                "execution_mode": execution_mode,
            }

        registration_empty = bool(applied.get("registration_empty", False))
        effective_active = bool(applied.get("effective_active", not registration_empty))
        if registration_empty:
            reason = str(applied.get("reason") or ("host_first_shadowed" if applied.get("host_first_shadowed") else "empty_registration"))
            admission_status = "shadowed" if applied.get("host_first_shadowed") else "empty_registration"
            error_reason = [reason]
        else:
            admission_status = "approved"
            error_reason = []
        record["enabled"] = True
        record["status"] = "installed"
        record["updated_at"] = time.time()
        store.upsert_install(record)
        self._save_meta(
            name,
            admission_status=admission_status,
            error_reason=error_reason,
            effective_active=effective_active,
            registration_empty=registration_empty,
            execution_mode=execution_mode,
        )
        return {
            "enabled": True,
            "status": "installed",
            "effective_active": effective_active,
            "admission_status": admission_status,
            "error_reason": error_reason,
            "execution_mode": execution_mode,
        }

    def _apply(self, name: str) -> Dict[str, Any]:
        from .loader import get_package_loader

        try:
            return get_package_loader().apply(name)
        except Exception as exc:
            _log.warning("[skill-market] 技能 %s 热加载失败: %s", name, exc)
            return {"status": "error", "error": str(exc), "reason": "apply_exception", "errors": [str(exc)], "effective_active": False}

    def _read_manifest(self, pkg_dir: Path) -> SkillManifest:
        try:
            return SkillManifest.from_dir(pkg_dir)
        except ManifestError:
            raise
        except Exception as exc:
            raise InstallError(f"技能包清单读取失败: {exc}") from None

    def _locate_package(self, root: Path, name: Optional[str] = None) -> Path:
        """在解压结果里找到技能包根目录(兼容 GitHub zip 的单层顶层目录)。"""
        if (root / "skill.json").is_file() or (root / "SKILL.md").is_file():
            return root
        candidates = [
            p for p in sorted(root.iterdir())
            if p.is_dir() and ((p / "skill.json").is_file() or (p / "SKILL.md").is_file())
        ]
        if name:
            for candidate in candidates:
                if candidate.name == name:
                    return candidate
        if len(candidates) == 1:
            return candidates[0]
        if not candidates:
            raise InstallError("压缩包里没有找到技能包(缺少 skill.json / SKILL.md)")
        raise InstallError(
            "压缩包里找到多个技能包,请用 name 参数指定",
            {"candidates": [c.name for c in candidates]},
        )

    def _commit(self, pkg_dir: Path, target: Path) -> Path:
        """原子落盘:先写临时目录,再 rename 覆盖。"""
        target.parent.mkdir(parents=True, exist_ok=True)
        staging = target.parent / f".{target.name}.staging"
        backup = target.parent / f".{target.name}.backup"
        shutil.rmtree(staging, ignore_errors=True)
        shutil.rmtree(backup, ignore_errors=True)
        shutil.copytree(pkg_dir, staging)
        if target.exists():
            os.replace(target, backup)
        try:
            os.replace(staging, target)
        except OSError:
            if backup.exists():
                os.replace(backup, target)
            shutil.rmtree(staging, ignore_errors=True)
            raise
        shutil.rmtree(backup, ignore_errors=True)
        return target

    # ---------- 来源解析 ----------

    def _materialize(self, source: str) -> Tuple[str, Path]:
        """把来源取到临时目录,返回(规范化来源, 临时目录)。"""
        SKILL_MARKET_TMP.mkdir(parents=True, exist_ok=True)
        if source.startswith("local:"):
            path = Path(source[len("local:"):]).expanduser()
            if not path.is_absolute():
                # 相对路径按项目根解析(服务进程的工作目录可能是 src/)
                path = (PROJECT_ROOT / path).resolve()
            if not path.is_dir():
                raise InstallError(f"本地目录不存在: {path}")
            temp = Path(tempfile.mkdtemp(prefix="skill_", dir=str(SKILL_MARKET_TMP)))
            shutil.copytree(path, temp, dirs_exist_ok=True)
            return f"local:{path.resolve().as_posix()}", temp
        if source.startswith("catalog:"):
            name = source[len("catalog:"):].strip()
            entry = self._find_remote_entry(name)
            if not entry:
                raise InstallError(f"远程目录里没有技能 '{name}'")
            return self._materialize(entry.get("source") or "")
        if source.startswith("gh:"):
            spec = source[len("gh:"):].strip()
            return self._materialize_github(spec)
        if source.startswith("url:"):
            url = source[len("url:"):].strip()
            return self._materialize_url(url)
        # 裸路径当作本地目录
        path = Path(source).expanduser()
        if path.is_dir():
            return self._materialize(f"local:{path}")
        raise InstallError(f"无法识别的安装来源: {source}")

    def _find_remote_entry(self, name: str) -> Optional[Dict[str, Any]]:
        for entry in self.catalog.remote_entries():
            if entry.get("name") == name:
                return entry
        return None

    def _materialize_github(self, spec: str) -> Tuple[str, Path]:
        """gh:owner/repo[/subdir][@ref]"""
        ref = ""
        if "@" in spec:
            spec, _, ref = spec.partition("@")
        parts = [p for p in spec.split("/") if p]
        if len(parts) < 2:
            raise InstallError("GitHub 来源格式应为 gh:owner/repo[/子目录][@分支]")
        owner, repo = parts[0], parts[1]
        subdir = "/".join(parts[2:])
        branch = ref or self._github_default_branch(owner, repo)
        url = f"https://codeload.github.com/{owner}/{repo}/zip/refs/heads/{branch}"
        _, temp = self._materialize_url(url)
        if subdir:
            candidate = temp / subdir
            if candidate.is_dir():
                extracted = Path(tempfile.mkdtemp(prefix="skill_", dir=str(SKILL_MARKET_TMP)))
                shutil.copytree(candidate, extracted, dirs_exist_ok=True)
                shutil.rmtree(temp, ignore_errors=True)
                return f"gh:{owner}/{repo}/{subdir}@{branch}", extracted
        return f"gh:{owner}/{repo}@{branch}", temp

    def _github_default_branch(self, owner: str, repo: str) -> str:
        try:
            import httpx

            response = httpx.get(
                f"https://api.github.com/repos/{owner}/{repo}", timeout=15, follow_redirects=True
            )
            response.raise_for_status()
            return str(response.json().get("default_branch") or "main")
        except Exception:
            return "main"

    def _materialize_url(self, url: str) -> Tuple[str, Path]:
        if not url.startswith("https://"):
            raise InstallError("只允许 https 来源")
        temp = Path(tempfile.mkdtemp(prefix="skill_", dir=str(SKILL_MARKET_TMP)))
        try:
            payload = self._download(url)
        except InstallError:
            shutil.rmtree(temp, ignore_errors=True)
            raise
        try:
            if url.endswith(".zip") or payload[:2] == b"PK":
                self._extract_zip(payload, temp)
            elif url.endswith((".tar.gz", ".tgz")):
                self._extract_targz(payload, temp)
            else:
                raise InstallError("只支持 zip / tar.gz 压缩包")
        except Exception:
            shutil.rmtree(temp, ignore_errors=True)
            raise
        return url, temp

    def _download(self, url: str) -> bytes:
        try:
            import httpx

            with httpx.stream("GET", url, timeout=30, follow_redirects=True) as response:
                response.raise_for_status()
                chunks: List[bytes] = []
                total = 0
                for chunk in response.iter_bytes():
                    total += len(chunk)
                    if total > _MAX_ARCHIVE_BYTES:
                        raise InstallError("压缩包过大(上限 64MB)")
                    chunks.append(chunk)
                return b"".join(chunks)
        except InstallError:
            raise
        except Exception as exc:
            raise InstallError(f"下载失败: {exc}") from None

    def _extract_zip(self, payload: bytes, target: Path) -> None:
        import io

        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            names = archive.namelist()
            if len(names) > _MAX_FILES:
                raise InstallError("压缩包内文件过多")
            for name in names:
                if _is_unsafe_member(name):
                    raise InstallError(f"压缩包包含非法路径: {name}")
            archive.extractall(target)

    def _extract_targz(self, payload: bytes, target: Path) -> None:
        import io

        with tarfile.open(fileobj=io.BytesIO(payload), mode="r:gz") as archive:
            members = archive.getmembers()
            if len(members) > _MAX_FILES:
                raise InstallError("压缩包内文件过多")
            for member in members:
                if _is_unsafe_member(member.name) or member.issym() or member.islnk():
                    raise InstallError(f"压缩包包含非法成员: {member.name}")
            archive.extractall(target, filter="data")


def _is_unsafe_member(name: str) -> bool:
    """zip-slip 防护:拒绝绝对路径与 .. 越界路径。"""
    normalized = name.replace("\\", "/")
    if normalized.startswith("/") or (len(normalized) > 1 and normalized[1] == ":"):
        return True
    return any(part == ".." for part in normalized.split("/"))


__all__ = ["SkillInstaller", "InstallError"]
