"""
技能包清单(Skill Manifest)—— 技能市场的"契约层"

设计借鉴 REA(morluto/rea)的 MCP catalog:每个可安装单元都有一份机器可读的
能力描述(capability descriptor),而不是靠目录约定猜。

一份清单可以从两种来源解析:
  1. `skill.json` —— 完整字段(市场用)
  2. `SKILL.md` 的 YAML front-matter —— Anthropic Skills 规范(兼容用)

字段:
  name           包名 ^[a-z0-9_-]+$ —— 全局唯一,安装目录名
  version        语义化版本 x.y.z
  description    一句话说明(LLM 选技能时看这个)
  entry          入口模块,默认 skill.py,导出 register(api)
  when_to_use    触发短语(Anthropic 规范字段)
  requires_tools 依赖的宿主工具(缺失时技能降级而非崩溃)
  permissions    申请的权限(process:spawn / network:outbound / fs:write ...)
  sha256         内容校验和(安装时重算,防篡改/防漂移)
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

NAME_RE = re.compile(r"^[a-z0-9_-]+$")
SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+")
MAX_NAME_LEN = 64
MAX_DESC_LEN = 1024

# 全部权限白名单 —— 声明之外的敏感行为一律在安装时被拦下
KNOWN_PERMISSIONS = (
    "process:spawn",     # 启动子进程
    "network:outbound",  # 发起外部网络请求
    "fs:write",          # 写文件
    "fs:delete",         # 删文件/目录
    "eval:dynamic",      # eval/exec/compile
    "native:ffi",        # ctypes
)


class ManifestError(ValueError):
    """清单解析/校验失败"""


@dataclass
class SkillManifest:
    """一个技能包的机器可读描述"""

    name: str
    version: str = "1.0.0"
    description: str = ""
    author: str = ""
    license: str = ""
    category: str = "general"
    homepage: str = ""
    entry: str = "skill.py"
    when_to_use: str = ""
    requires_tools: List[str] = field(default_factory=list)
    permissions: List[str] = field(default_factory=list)
    tags: List[str] = field(default_factory=list)
    sha256: str = ""
    extra: Dict[str, Any] = field(default_factory=dict)

    # ---------- 解析 ----------

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SkillManifest":
        known = {
            "name", "version", "description", "author", "license", "category",
            "homepage", "entry", "when_to_use", "requires_tools", "permissions",
            "tags", "sha256", "allowed_tools",
        }
        extra = {k: v for k, v in (data or {}).items() if k not in known}
        # Anthropic Skills 规范里的 allowed_tools == 我们的 requires_tools(依赖的宿主工具)
        requires = data.get("requires_tools")
        if not requires:
            requires = data.get("allowed_tools")
        if not requires and isinstance(data.get('allowed-tools'), str):
            requires = data['allowed-tools'].split()
        metadata = data.get('metadata') if isinstance(data.get('metadata'), dict) else {}
        return cls(
            name=str(data.get("name") or "").strip(),
            version=str(data.get("version") or metadata.get('version') or "1.0.0").strip(),
            description=str(data.get("description") or "").strip(),
            author=str(data.get("author") or "").strip(),
            license=str(data.get("license") or "").strip(),
            category=str(data.get("category") or metadata.get('category') or "general").strip(),
            homepage=str(data.get("homepage") or "").strip(),
            entry=str(data.get("entry") or "skill.py").strip(),
            when_to_use=str(data.get("when_to_use") or "").strip(),
            requires_tools=_as_list(requires),
            permissions=_as_list(data.get("permissions")),
            tags=_as_list(data.get("tags")),
            sha256=str(data.get("sha256") or "").strip(),
            extra=extra,
        )

    @classmethod
    def from_dir(cls, pkg_dir: Path) -> "SkillManifest":
        """从技能包目录解析清单:优先 skill.json,回退 SKILL.md front-matter。"""
        pkg_dir = Path(pkg_dir)
        json_path = pkg_dir / "skill.json"
        if json_path.is_file():
            try:
                data = json.loads(json_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise ManifestError(f"skill.json 解析失败: {exc}") from None
            if not isinstance(data, dict):
                raise ManifestError("skill.json 必须是 JSON 对象")
            manifest = cls.from_dict(data)
            if not manifest.name:
                manifest.name = pkg_dir.name
            return manifest

        md_path = pkg_dir / "SKILL.md"
        if md_path.is_file():
            data = _parse_front_matter(md_path.read_text(encoding="utf-8"))
            manifest = cls.from_dict(data)
            if not manifest.name:
                manifest.name = pkg_dir.name
            return manifest

        raise ManifestError("技能包缺少 skill.json 或 SKILL.md")

    # ---------- 校验 ----------

    def validate(self) -> List[str]:
        """返回错误列表(空 = 通过)"""
        errors: List[str] = []
        if not self.name:
            errors.append("name 不能为空")
        else:
            if len(self.name) > MAX_NAME_LEN:
                errors.append(f"name 长度 {len(self.name)} > {MAX_NAME_LEN}")
            if not NAME_RE.match(self.name):
                errors.append(f"name '{self.name}' 必须匹配 ^[a-z0-9_-]+$")
        if not self.description:
            errors.append("description 不能为空")
        elif len(self.description) > MAX_DESC_LEN:
            errors.append(f"description 长度 {len(self.description)} > {MAX_DESC_LEN}")
        if not SEMVER_RE.match(self.version or ""):
            errors.append(f"version '{self.version}' 不是语义化版本(x.y.z)")
        unknown = [p for p in self.permissions if p not in KNOWN_PERMISSIONS]
        if unknown:
            errors.append(f"未知权限 {unknown};可用权限: {list(KNOWN_PERMISSIONS)}")
        if self.entry and (self.entry.startswith("/") or ".." in self.entry):
            errors.append("entry 必须是包内相对路径")
        return errors

    # ---------- 序列化 ----------

    def to_dict(self) -> Dict[str, Any]:
        data = {
            "name": self.name,
            "version": self.version,
            "description": self.description,
            "author": self.author,
            "license": self.license,
            "category": self.category,
            "homepage": self.homepage,
            "entry": self.entry,
            "when_to_use": self.when_to_use,
            "requires_tools": list(self.requires_tools),
            "permissions": list(self.permissions),
            "tags": list(self.tags),
            "sha256": self.sha256,
        }
        if self.extra:
            data["extra"] = dict(self.extra)
        return data

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, sort_keys=True)


def _as_list(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    return []


def _parse_front_matter(text: str) -> Dict[str, Any]:
    """解析 SKILL.md 的 YAML front-matter(无 PyYAML 时退化为简易解析)。"""
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end == -1:
        return {}
    block = text[3:end].strip()
    try:
        import yaml  # type: ignore

        data = yaml.safe_load(block)
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    # 简易回退:key: value / key: [a, b] / 列表块
    data: Dict[str, Any] = {}
    current_key: Optional[str] = None
    for line in block.splitlines():
        if not line.strip() or line.strip().startswith("#"):
            continue
        if line.startswith(("  - ", "- ")) and current_key:
            data.setdefault(current_key, [])
            if isinstance(data[current_key], list):
                data[current_key].append(line.split("-", 1)[1].strip().strip("'\""))
            continue
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        key = key.strip()
        value = value.strip().strip("'\"")
        if value.startswith("[") and value.endswith("]"):
            items = [v.strip().strip("'\"") for v in value[1:-1].split(",")]
            data[key] = [v for v in items if v]
            current_key = None
        elif value == "":
            data[key] = []
            current_key = key
        else:
            data[key] = value
            current_key = None
    return data


def compute_checksum(pkg_dir: Path, ignore: Optional[List[str]] = None) -> str:
    """计算技能包内容校验和(排序后的文件哈希拼接再哈希)。"""
    pkg_dir = Path(pkg_dir)
    skip = {".git", "__pycache__", ".pytest_cache", ".mypy_cache"}
    ignore = ignore or []
    digest = hashlib.sha256()
    for path in sorted(p for p in pkg_dir.rglob("*") if p.is_file()):
        rel = path.relative_to(pkg_dir).as_posix()
        if any(part in skip for part in path.parts):
            continue
        if rel in ignore or rel.endswith(".pyc"):
            continue
        digest.update(rel.encode("utf-8"))
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


__all__ = [
    "SkillManifest",
    "ManifestError",
    "KNOWN_PERMISSIONS",
    "compute_checksum",
]
