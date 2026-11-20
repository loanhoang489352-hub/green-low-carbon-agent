"""
技能包静态安全扫描(安装前的"安检")

思路:技能包里的 Python 代码最终会在本进程内执行(和插件系统同一信任域),
所以"能装"不等于"能跑"。这里用 AST 静态扫描,把危险行为和清单里声明的
permissions 对账 —— 声明了才允许,没声明直接拦下安装。

规则 → 所需权限:
  eval/exec/compile/__import__     → eval:dynamic
  os.system/os.popen/subprocess.*  → process:spawn
  socket/requests/httpx/urllib    → network:outbound
  shutil.rmtree/os.remove/os.unlink→ fs:delete
  open(...,'w'/'a')/Path.write_*    → fs:write
  pickle.loads/marshal.loads       → eval:dynamic
  ctypes.*                         → native:ffi

严重级别:
  block —— 未声明权限时拒绝安装
  warn  —— 允许但记入 doctor 报告
  info  —— 仅提示
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

BLOCK = "block"
WARN = "warn"
INFO = "info"


@dataclass
class Finding:
    rule: str
    severity: str
    detail: str
    file: str = ""
    line: int = 0
    permission: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "rule": self.rule,
            "severity": self.severity,
            "detail": self.detail,
            "file": self.file,
            "line": self.line,
            "permission": self.permission,
        }


@dataclass
class ScanReport:
    findings: List[Finding] = field(default_factory=list)
    scanned_files: List[str] = field(default_factory=list)

    def blocks(self) -> List[Finding]:
        return [f for f in self.findings if f.severity == BLOCK]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "scanned_files": list(self.scanned_files),
            "findings": [f.to_dict() for f in self.findings],
            "blocked": [f.to_dict() for f in self.blocks()],
        }


# 危险调用名 → (规则名, 所需权限)
_CALL_RULES: Dict[str, tuple] = {
    "eval": ("dynamic-eval", "eval:dynamic"),
    "exec": ("dynamic-exec", "eval:dynamic"),
    "compile": ("dynamic-compile", "eval:dynamic"),
    "__import__": ("dynamic-import", "eval:dynamic"),
    "system": ("process-system", "process:spawn"),
    "popen": ("process-popen", "process:spawn"),
    "Popen": ("process-popen", "process:spawn"),
    "run": ("process-run", "process:spawn"),
    "call": ("process-call", "process:spawn"),
    "check_output": ("process-run", "process:spawn"),
    "socket": ("network-socket", "network:outbound"),
    "create_connection": ("network-connect", "network:outbound"),
    "urlopen": ("network-urlopen", "network:outbound"),
    "get": ("network-http", "network:outbound"),
    "post": ("network-http", "network:outbound"),
    "request": ("network-http", "network:outbound"),
    "loads": ("pickle-loads", "eval:dynamic"),
    "rmtree": ("fs-delete", "fs:delete"),
    "remove": ("fs-delete", "fs:delete"),
    "unlink": ("fs-delete", "fs:delete"),
    "rmdir": ("fs-delete", "fs:delete"),
    "write_text": ("fs-write", "fs:write"),
    "write_bytes": ("fs-write", "fs:write"),
    "writelines": ("fs-write", "fs:write"),
    "cdll": ("native-ffi", "native:ffi"),
    "CDLL": ("native-ffi", "native:ffi"),
}

# 模块级白名单:某些调用名只有在特定 owner 下才算危险
_SAFE_OWNERS = {"self", "cls", "super", "json", "os", "environ", "config", "settings"}

_IMPORT_RULES = {
    "subprocess": ("process-import", "process:spawn"),
    "socket": ("network-import", "network:outbound"),
    "requests": ("network-import", "network:outbound"),
    "httpx": ("network-import", "network:outbound"),
    "urllib": ("network-import", "network:outbound"),
    "ctypes": ("native-import", "native:ffi"),
    "pickle": ("pickle-import", "eval:dynamic"),
    "marshal": ("pickle-import", "eval:dynamic"),
}

_SKIP_DIRS = {"__pycache__", ".git", ".pytest_cache", ".mypy_cache", "node_modules"}


def _dotted(node: ast.AST) -> str:
    """把 ast 节点还原成点分名称(best effort)。"""
    parts: List[str] = []
    current = node
    while isinstance(current, ast.Attribute):
        parts.append(current.attr)
        current = current.value
    if isinstance(current, ast.Name):
        parts.append(current.id)
    return ".".join(reversed(parts))


def _root_module(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return _root_module(node.value)
    return ""


def scan_source(source: str, filename: str = "") -> List[Finding]:
    """扫描单个 Python 文件的源码。"""
    try:
        tree = ast.parse(source, filename=filename or "<skill>")
    except SyntaxError as exc:
        return [Finding(rule="syntax-error", severity=BLOCK,
                        detail=f"语法错误,无法解析: {exc}", file=filename, line=exc.lineno or 0)]

    findings: List[Finding] = []
    imported_roots: Dict[str, str] = {}

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                imported_roots[alias.asname or root] = root
                rule = _IMPORT_RULES.get(root)
                if rule:
                    findings.append(Finding(rule=rule[0], severity=BLOCK,
                                            detail=f"导入 {alias.name}", file=filename,
                                            line=node.lineno, permission=rule[1]))
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                root = node.module.split(".")[0]
                alias = node.names[0].asname if node.names else None
                imported_roots[alias or root] = root
                rule = _IMPORT_RULES.get(root)
                if rule:
                    findings.append(Finding(rule=rule[0], severity=BLOCK,
                                            detail=f"from {node.module} import ...",
                                            file=filename, line=node.lineno, permission=rule[1]))

        if isinstance(node, ast.Call):
            full = _dotted(node.func)
            rule = None
            if isinstance(node.func, ast.Name):
                # 裸调用:eval/exec/compile/__import__ 这几个名字本身就是危险信号
                if node.func.id in ("eval", "exec", "compile", "__import__"):
                    rule = _CALL_RULES[node.func.id]
            else:
                # 属性调用:只认"限定模块前缀"或极少数专有名字,避免 re.compile 这类误报
                owner = _root_module(node.func.value)
                real_owner = imported_roots.get(owner, owner)
                qualified = f"{real_owner}.{node.func.attr}" if real_owner else ""
                attr = node.func.attr
                if qualified.startswith(("os.system", "os.popen", "os.spawn")):
                    rule = _CALL_RULES["system"]
                elif qualified.startswith(("os.remove", "os.unlink", "os.rmdir", "os.removedirs")):
                    rule = _CALL_RULES["remove"]
                elif qualified.startswith("subprocess."):
                    rule = ("process-subprocess", "process:spawn")
                elif qualified.startswith(("shutil.rmtree", "shutil.move", "shutil.copy",
                                           "shutil.copytree")):
                    rule = _CALL_RULES["rmtree"]
                elif qualified.startswith("socket.") or qualified.startswith("ssl."):
                    rule = _CALL_RULES["socket"]
                elif qualified.startswith("urllib."):
                    rule = _CALL_RULES["urlopen"]
                elif qualified.startswith(("requests.", "httpx.")):
                    rule = _CALL_RULES["request"]
                elif qualified.startswith(("pickle.", "marshal.")):
                    rule = _CALL_RULES["loads"]
                elif qualified.startswith("ctypes."):
                    rule = _CALL_RULES["cdll"]
                elif attr in ("system", "popen", "Popen", "rmtree") and real_owner not in _SAFE_OWNERS:
                    rule = _CALL_RULES.get(attr, ("dangerous-call", "process:spawn"))
                elif attr in ("write_text", "write_bytes", "unlink", "rmdir") and real_owner in (
                    "Path", "pathlib", "os", "shutil"
                ):
                    rule = _CALL_RULES["write_text" if attr.startswith("write") else "remove"]
            if rule:
                findings.append(Finding(rule=rule[0], severity=BLOCK, detail=f"调用 {full}",
                                        file=filename, line=node.lineno, permission=rule[1]))

        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "open":
            mode = ""
            if len(node.args) > 1 and isinstance(node.args[1], ast.Constant):
                mode = str(node.args[1].value)
            for kw in node.keywords:
                if kw.arg == "mode" and isinstance(kw.value, ast.Constant):
                    mode = str(kw.value.value)
            if any(flag in mode for flag in ("w", "a", "x", "+")):
                findings.append(Finding(rule="fs-write", severity=WARN,
                                        detail=f"open(mode={mode!r}) 写文件", file=filename,
                                        line=node.lineno, permission="fs:write"))

        if isinstance(node, ast.Attribute) and node.attr.startswith("__") and node.attr.endswith("__"):
            if node.attr in ("__reduce__", "__reduce_ex__", "__getattribute__", "__globals__"):
                findings.append(Finding(rule="dynamic-attr", severity=WARN,
                                        detail=f"访问 {node.attr}", file=filename,
                                        line=node.lineno, permission="eval:dynamic"))

    return findings


def scan_package(pkg_dir: Path) -> ScanReport:
    """扫描整个技能包目录里的 .py 文件。"""
    pkg_dir = Path(pkg_dir)
    report = ScanReport()
    if not pkg_dir.is_dir():
        return report
    for path in sorted(pkg_dir.rglob("*.py")):
        if any(part in _SKIP_DIRS for part in path.parts):
            continue
        rel = path.relative_to(pkg_dir).as_posix()
        try:
            source = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        report.scanned_files.append(rel)
        report.findings.extend(scan_source(source, filename=rel))
    return report


def unauthorized(report, granted_permissions: List[str]) -> List[Finding]:
    """挑出"用了但没声明权限"的 block 级发现。

    接受 ScanReport 或 findings 列表。
    """
    granted = set(granted_permissions or [])
    findings = report.blocks() if isinstance(report, ScanReport) else list(report or [])
    return [
        f for f in findings
        if getattr(f, "severity", BLOCK) == BLOCK
        and f.permission and f.permission not in granted
    ]


__all__ = [
    "Finding",
    "ScanReport",
    "scan_package",
    "scan_source",
    "unauthorized",
    "BLOCK",
    "WARN",
    "INFO",
]
