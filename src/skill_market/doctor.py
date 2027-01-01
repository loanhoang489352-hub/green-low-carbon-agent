"""
技能市场自检(doctor)

借鉴 REA 的 `rea doctor`:安装之后要能回答"这套技能到底能不能跑"。
对每个已安装包检查:
  - 清单是否完整/合法
  - 入口文件是否还在、能否导入
  - 依赖的宿主工具是否齐备(缺工具 → 降级提示,不是崩溃)
  - 校验和是否与安装时一致(文件被改过 → 报警)
  - 是否已注册进运行时(skills/tools/routes)

给前端一个"技能健康"面板,也给运维一个可自动化的检查入口。
"""

from __future__ import annotations

import importlib.util
import logging
import sys
from pathlib import Path
from typing import Any, Dict, List

from . import store
from .manifest import ManifestError, SkillManifest, compute_checksum
from .safety import scan_package, unauthorized

_log = logging.getLogger("skill_market")


def doctor_check(name: str, record: Dict[str, Any] | None = None) -> Dict[str, Any]:
    """检查单个已安装技能包。"""
    record = record or store.get_install(name) or {}
    pkg_dir = Path(record.get("path") or "")
    problems: List[str] = []
    warnings: List[str] = []
    manifest: SkillManifest | None = None

    if not pkg_dir.is_dir():
        return {
            "name": name,
            "ok": False,
            "problems": [f"安装目录不存在: {pkg_dir}"],
            "warnings": [],
            "skills": [],
            "tools": [],
        }

    try:
        manifest = SkillManifest.from_dir(pkg_dir)
        errors = manifest.validate()
        if errors:
            problems.extend(errors)
    except ManifestError as exc:
        problems.append(str(exc))
    except Exception as exc:
        problems.append(f"清单读取异常: {exc}")

    # 校验和漂移（先验哈希与权限，再执行入口模块！）
    checksum_ok = True
    if manifest is not None and record.get("checksum"):
        try:
            checksum_ok = compute_checksum(pkg_dir) == record["checksum"]
        except Exception:
            checksum_ok = False
        if not checksum_ok:
            warnings.append("文件内容与安装时不一致(可能被手工改动)")

    # 权限越界复查（静态 AST 扫描优先于导入执行）
    unauthorized_violations = []
    if manifest is not None:
        report = scan_package(pkg_dir)
        unauthorized_violations = unauthorized(report, manifest.permissions)
        if unauthorized_violations:
            warnings.append(
                "使用了未声明权限的行为: "
                + ", ".join(sorted({v.permission for v in unauthorized_violations if v.permission}))
            )

    entry_ok = False
    if manifest is not None:
        entry = pkg_dir / (manifest.entry or "skill.py")
        if entry.is_file():
            entry_ok = True
            if unauthorized_violations:
                problems.append("安全门禁阻止加载：检测到未声明权限调用，已跳过入口执行")
            else:
                module_name = f"skill_market_doctor_{manifest.name.replace('-', '_')}"
                try:
                    spec = importlib.util.spec_from_file_location(module_name, entry)
                    if spec and spec.loader:
                        module = importlib.util.module_from_spec(spec)
                        spec.loader.exec_module(module)
                        if not (callable(getattr(module, "register", None))
                                or getattr(module, "PLUGIN", None) is not None):
                            problems.append("入口既没有 register(api) 也没有 PLUGIN 对象")
                except Exception as exc:
                    problems.append(f"入口导入失败: {exc}")
                finally:
                    sys.modules.pop(module_name, None)
        else:
            problems.append(f"入口文件缺失: {entry}")

    # 依赖工具是否齐备
    missing_tools: List[str] = []
    if manifest is not None and manifest.requires_tools:
        try:
            from agent.tools.registry import get_registry

            available = set(get_registry().list_all())
            missing_tools = [t for t in manifest.requires_tools if t not in available]
        except Exception:
            missing_tools = []
        if missing_tools:
            warnings.append(f"依赖的宿主工具缺失: {', '.join(missing_tools)}(技能会降级)")

    # 运行时注册情况
    registered_skills: List[str] = []
    registered_tools: List[str] = []
    try:
        from agent.skills import get_skill_executor

        executor = get_skill_executor()
        registered_skills = [n for n in executor.list_all() if n == manifest.name] if manifest else []
    except Exception:
        pass
    try:
        from agent.tools.registry import get_registry

        registry = get_registry()
        if manifest is not None:
            registered_tools = [t for t in manifest.requires_tools if registry.exists(t)]
    except Exception:
        pass

    return {
        "name": name,
        "version": manifest.version if manifest else record.get("version", "0.0.0"),
        "ok": not problems,
        "entry_ok": entry_ok,
        "checksum_ok": checksum_ok,
        "problems": problems,
        "warnings": warnings,
        "missing_tools": missing_tools,
        "skills": registered_skills,
        "tools": registered_tools,
        "enabled": bool(record.get("enabled", True)),
        "path": str(pkg_dir),
    }


def doctor_all() -> Dict[str, Any]:
    """检查所有已安装技能包。"""
    records = store.list_installs()
    checks = [doctor_check(record["name"], record) for record in records]
    return {
        "checked": len(checks),
        "ok": all(c["ok"] for c in checks),
        "packages": checks,
        "generated_at": __import__("time").time(),
    }


__all__ = ["doctor_all", "doctor_check"]
