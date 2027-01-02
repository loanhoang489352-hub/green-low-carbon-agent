"""Artifact & HTML Report Sandbox Runtime.

Provides two concrete, verifiable sandbox capabilities for Green Agent:
  1. `audit_html_artifact(html)`: deterministic CSP, external-script, XSS/URI, and byte-size
     security gate before persisting or serving any Travel / Household Energy HTML report.
  2. `run_isolated_python_calc(expression_script, payload)`: executes pure quantitative
     calculation / chart data synthesis in an isolated Python subprocess (`python -I`) under
     Win32 Job Object / POSIX rlimit with zero host secrets and blocked outbound network.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
import hashlib
import json
from pathlib import Path
import re
import sys
import tempfile
from typing import Any, Dict, List, Optional

from utils.egress_guard import EgressBlockedError, validate_egress_url
from utils.sandbox import (
    ApprovalPolicy,
    SandboxPolicy,
    SandboxProfile,
    check_sensitive_path_access,
    run_sandboxed,
)
from utils.sandbox_docker import DockerContainerExecutor, get_sandbox_executor

MAX_HTML_REPORT_BYTES = 512 * 1024  # 512 KiB clean self-contained HTML ceiling

_FORBIDDEN_HTML_PATTERNS = (
    (r"<script[^>]+src\s*=\s*['\"]?https?://", "external_remote_script_blocked"),
    (r"<link[^>]+href\s*=\s*['\"]?https?://", "external_remote_stylesheet_blocked"),
    (r"javascript\s*:", "javascript_uri_blocked"),
    (r"<iframe[^>]+src\s*=\s*['\"]?https?://", "external_iframe_blocked"),
    (r"document\.cookie", "cookie_access_blocked"),
    (r"fetch\s*\(\s*['\"]https?://", "external_fetch_blocked"),
)

_FORBIDDEN_CALC_TOKENS = (
    "__import__", "importlib", "subprocess", "socket", "urllib", "http.client",
    "ctypes", "os.system", "os.popen", "shutil", "pathlib", "open(", "eval(", "exec(",
    ".env", "data-prod", ".git/config",
)


@dataclass(frozen=True)
class HtmlSandboxAudit:
    passed: bool
    byte_size: int
    sha256: str
    has_csp_meta: bool
    violations: List[str]
    sandbox_mode: str = "artifact_render"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def audit_html_artifact(html: str, *, max_bytes: int = MAX_HTML_REPORT_BYTES) -> HtmlSandboxAudit:
    """Verify a generated HTML report strictly satisfies offline-safe, XSS-safe sandbox rules."""
    raw = str(html or "")
    encoded = raw.encode("utf-8", errors="replace")
    digest = hashlib.sha256(encoded).hexdigest()
    violations: List[str] = []

    if len(encoded) > max_bytes:
        violations.append(f"report_too_large:{len(encoded)}>{max_bytes}")
    if "<!doctype html>" not in raw[:200].lower():
        violations.append("missing_html5_doctype")
    has_csp = bool(re.search(r"<meta[^>]+Content-Security-Policy", raw, re.IGNORECASE))
    if not has_csp:
        violations.append("missing_csp_meta")

    for pattern, code in _FORBIDDEN_HTML_PATTERNS:
        if re.search(pattern, raw, re.IGNORECASE):
            violations.append(code)

    return HtmlSandboxAudit(
        passed=not violations,
        byte_size=len(encoded),
        sha256=digest,
        has_csp_meta=has_csp,
        violations=violations,
    )


_ALLOWED_CALC_IMPORTS = frozenset({"math", "statistics", "json", "decimal", "fractions"})
_FORBIDDEN_AST_CALLS = frozenset({
    "__import__", "eval", "exec", "compile", "open", "input", "breakpoint",
    "getattr", "setattr", "delattr", "globals", "locals", "vars", "dir", "type",
})


def _audit_calc_ast(code: str) -> Optional[str]:
    """Strict AST static gate: only pure-math/data code and allowlisted math modules."""
    import ast as _ast
    try:
        tree = _ast.parse(code, mode="exec")
    except SyntaxError as exc:
        return f"syntax_error:{exc.msg}"
    for node in _ast.walk(tree):
        if isinstance(node, _ast.Import):
            for alias in node.names:
                root_mod = (alias.name or "").split(".")[0]
                if root_mod not in _ALLOWED_CALC_IMPORTS:
                    return f"import:{root_mod}"
        elif isinstance(node, _ast.ImportFrom):
            root_mod = (node.module or "").split(".")[0]
            if root_mod not in _ALLOWED_CALC_IMPORTS:
                return f"from_import:{root_mod}"
        elif isinstance(node, _ast.Attribute):
            if str(node.attr).startswith("__"):
                return f"dunder_attr:{node.attr}"
        elif isinstance(node, _ast.Name):
            if str(node.id) in _FORBIDDEN_AST_CALLS or (str(node.id).startswith("__") and str(node.id).endswith("__")):
                return f"forbidden_name:{node.id}"
        elif isinstance(node, _ast.Constant) and isinstance(node.value, str):
            sensitive_reason = check_sensitive_path_access(node.value)
            if sensitive_reason:
                return sensitive_reason
    return None


def run_isolated_python_calc(
    script_body: str,
    payload: Dict[str, Any],
    *,
    timeout_seconds: float = 5.0,
) -> Dict[str, Any]:
    """Execute a bounded pure-Python quantitative calculation inside OS subprocess sandbox."""
    code = str(script_body or "")
    for bad in _FORBIDDEN_CALC_TOKENS:
        if bad in code:
            return {
                "ok": False,
                "error": f"sandbox_static_reject:{bad}",
                "sandbox": {"policy": SandboxPolicy.READ_ONLY.value, "job_enforced": False},
            }
    ast_err = _audit_calc_ast(code)
    if ast_err:
        return {
            "ok": False,
            "error": f"sandbox_static_reject:{ast_err}",
            "sandbox": {"policy": SandboxPolicy.READ_ONLY.value, "job_enforced": False},
        }

    wrapper = (
        "import json, math, statistics, sys\n"
        "PAYLOAD = json.loads(sys.argv[1])\n"
        "RESULT = {}\n"
        + code
        + "\nprint(json.dumps({'ok': True, 'result': RESULT}, ensure_ascii=False))\n"
    )
    profile = SandboxProfile(
        policy=SandboxPolicy.ARTIFACT_RENDER,
        approval=ApprovalPolicy.NEVER,
        allow_network=False,
        max_memory_bytes=256 * 1024 * 1024,
        timeout_seconds=timeout_seconds,
        max_output_bytes=256 * 1024,
    )
    executor = get_sandbox_executor()
    with tempfile.TemporaryDirectory(prefix="green_sandbox_") as tmpdir:
        script_path = Path(tmpdir) / "calc.py"
        script_path.write_text(wrapper, encoding="utf-8")
        if isinstance(executor, DockerContainerExecutor):
            cmd_bin = "python3"
            cmd_args = ["-I", "/workspace/calc.py", json.dumps(payload, ensure_ascii=False)]
        else:
            cmd_bin = sys.executable
            cmd_args = ["-I", str(script_path), json.dumps(payload, ensure_ascii=False)]
        res = executor.run(
            cmd_bin,
            cmd_args,
            profile=profile,
            cwd=tmpdir,
        )
    sandbox_meta = res.to_dict()
    sandbox_meta["backend"] = executor.backend_name
    if executor.fallback_reason:
        sandbox_meta["fallback_reason"] = executor.fallback_reason
    if not res.ok:
        return {
            "ok": False,
            "error": res.stderr.strip() or f"exit_code={res.exit_code}",
            "timed_out": res.timed_out,
            "sandbox": sandbox_meta,
        }
    try:
        parsed = json.loads(res.stdout.strip().splitlines()[-1])
        return {
            "ok": bool(parsed.get("ok")),
            "result": parsed.get("result"),
            "sandbox": sandbox_meta,
        }
    except Exception as exc:
        return {
            "ok": False,
            "error": f"invalid_sandbox_json:{exc}",
            "stdout": res.stdout[:400],
            "sandbox": sandbox_meta,
        }


__all__ = [
    "MAX_HTML_REPORT_BYTES",
    "HtmlSandboxAudit",
    "audit_html_artifact",
    "run_isolated_python_calc",
    "validate_egress_url",
    "EgressBlockedError",
    "check_sensitive_path_access",
    "get_sandbox_executor",
]
