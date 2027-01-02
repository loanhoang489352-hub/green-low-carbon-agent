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
import os
from pathlib import Path
import re
import secrets
import sys
import tempfile
import threading
import time
from typing import Any, Dict, List, Optional

from utils.egress_guard import EgressBlockedError, validate_egress_url
from utils.sandbox import (
    ApprovalPolicy,
    SandboxPolicy,
    SandboxProfile,
    check_sensitive_path_access,
    run_sandboxed,
)
from utils.sandbox_docker import (
    DockerContainerExecutor,
    get_sandbox_executor,
    is_docker_available,
)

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
        from utils.sandbox import calc_observer
        observer = calc_observer.get()
        if observer is not None:
            observer.prepare(script_path, cmd_bin, cmd_args, executor.backend_name)
        res = executor.run(
            cmd_bin,
            cmd_args,
            profile=profile,
            cwd=tmpdir,
        )
        if observer is not None:
            observer.completed(res)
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


_SELF_CHECK_TTL_SECONDS = 60.0
_SELF_CHECK_LOCK = threading.Lock()
_SELF_CHECK_CACHE: Optional[Dict[str, Any]] = None
_SELF_CHECK_CACHE_TS: float = 0.0


def sandbox_self_check(
    challenge: Optional[str] = None,
    force: bool = False,
) -> Dict[str, Any]:
    """Run a live runtime self-check against the sandbox and return structured health facts.

    Uses a 60s TTL cache when `challenge is None and not force`.
    """
    global _SELF_CHECK_CACHE, _SELF_CHECK_CACHE_TS

    if challenge is None and not force:
        with _SELF_CHECK_LOCK:
            if (
                _SELF_CHECK_CACHE is not None
                and (time.monotonic() - _SELF_CHECK_CACHE_TS) < _SELF_CHECK_TTL_SECONDS
            ):
                cached_copy = dict(_SELF_CHECK_CACHE)
                cached_copy["cached"] = True
                return cached_copy

    nonce = str(challenge) if challenge is not None else secrets.token_hex(12)
    canary_key = f"GREEN_SANDBOX_CANARY_{secrets.token_hex(4)}"
    canary_val = f"canary-{nonce}"

    docker_avail = False
    try:
        docker_avail = bool(is_docker_available())
    except Exception:
        docker_avail = False

    prev_canary = os.environ.get(canary_key)
    os.environ[canary_key] = canary_val
    try:
        calc_res = run_isolated_python_calc(
            "RESULT['echo'] = PAYLOAD['challenge']\nRESULT['sum'] = 2 + 3",
            {"challenge": nonce},
            timeout_seconds=5.0,
        )

        # Probe temp writability & environment sanitization inside the sandboxed subprocess
        probe_code = (
            "import json, os, sys, tempfile\n"
            "nonce, canary_key = sys.argv[1], sys.argv[2]\n"
            "probe_path = os.path.join(tempfile.gettempdir(), f'green_sbx_probe_{nonce}.txt')\n"
            "temp_ok = False\n"
            "try:\n"
            "    with open(probe_path, 'w', encoding='utf-8') as f:\n"
            "        f.write(nonce)\n"
            "    with open(probe_path, 'r', encoding='utf-8') as f:\n"
            "        temp_ok = (f.read() == nonce)\n"
            "finally:\n"
            "    try:\n"
            "        os.remove(probe_path)\n"
            "    except Exception:\n"
            "        pass\n"
            "secret_keys = (canary_key, 'OPENAI_API_KEY', 'DEEPSEEK_API_KEY', 'ANTHROPIC_API_KEY')\n"
            "env_ok = all(k not in os.environ for k in secret_keys)\n"
            "print(json.dumps({'echo': nonce, 'temp_writable': temp_ok, 'env_sanitized': env_ok}))\n"
        )
        probe_profile = SandboxProfile(
            policy=SandboxPolicy.ARTIFACT_RENDER,
            approval=ApprovalPolicy.NEVER,
            allow_network=False,
            max_memory_bytes=256 * 1024 * 1024,
            timeout_seconds=5.0,
            max_output_bytes=64 * 1024,
        )
        executor = get_sandbox_executor()
        with tempfile.TemporaryDirectory(prefix="green_selfcheck_") as tmpdir:
            probe_script = Path(tmpdir) / "probe.py"
            probe_script.write_text(probe_code, encoding="utf-8")
            if isinstance(executor, DockerContainerExecutor):
                probe_bin = "python3"
                probe_args = ["-I", "/workspace/probe.py", nonce, canary_key]
            else:
                probe_bin = sys.executable
                probe_args = ["-I", str(probe_script), nonce, canary_key]
            probe_res = executor.run(
                probe_bin,
                probe_args,
                profile=probe_profile,
                cwd=tmpdir,
            )
    finally:
        if prev_canary is None:
            os.environ.pop(canary_key, None)
        else:
            os.environ[canary_key] = prev_canary

    calc_ok = bool(calc_res.get("ok"))
    calc_payload = calc_res.get("result") if isinstance(calc_res.get("result"), dict) else {}
    calc_echo_ok = calc_payload.get("echo") == nonce
    sandbox_meta = calc_res.get("sandbox") if isinstance(calc_res.get("sandbox"), dict) else {}

    temp_writable = False
    env_sanitized = False
    probe_echo_ok = False
    if probe_res.ok and probe_res.stdout.strip():
        try:
            probe_data = json.loads(probe_res.stdout.strip().splitlines()[-1])
            probe_echo_ok = probe_data.get("echo") == nonce
            temp_writable = bool(probe_data.get("temp_writable"))
            env_sanitized = bool(probe_data.get("env_sanitized"))
        except Exception:
            pass

    job_enforced = bool(sandbox_meta.get("job_enforced", False) and probe_res.job_enforced)
    backend = str(sandbox_meta.get("backend") or executor.backend_name)
    overall_ok = bool(calc_ok and calc_echo_ok and probe_echo_ok and temp_writable and env_sanitized)

    result: Dict[str, Any] = {
        "ok": overall_ok,
        "challenge": nonce,
        "challenge_echo_ok": bool(calc_echo_ok and probe_echo_ok),
        "temp_writable": temp_writable,
        "env_sanitized": env_sanitized,
        "job_enforced": job_enforced,
        "backend": backend,
        "docker_available": docker_avail,
        "fallback_reason": sandbox_meta.get("fallback_reason"),
        "cached": False,
    }

    if challenge is None:
        with _SELF_CHECK_LOCK:
            _SELF_CHECK_CACHE = dict(result)
            _SELF_CHECK_CACHE_TS = time.monotonic()

    return result


__all__ = [
    "MAX_HTML_REPORT_BYTES",
    "HtmlSandboxAudit",
    "audit_html_artifact",
    "run_isolated_python_calc",
    "sandbox_self_check",
    "validate_egress_url",
    "EgressBlockedError",
    "check_sensitive_path_access",
    "get_sandbox_executor",
]
