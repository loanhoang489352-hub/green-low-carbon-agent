"""
Human-in-the-loop 确认流(P16)

出方案 / 花钱 / 不可逆操作前,暂停等用户确认,而不是自动提交。

设计:
  - ActionRisk: 动作风险分级(low / medium / high)
  - risk_for_action(category): 按动作类别映射风险
  - requires_confirmation(risk, delegation_level): 是否需确认
      · high   → 必确认
      · medium → delegation_level < 3 时确认(3 = 全权委托,自动提交)
      · low    → 不确认
  - PendingConfirmation + ConfirmationStore: 待确认动作的增查 + approve/reject

纯逻辑 + 线程安全内存存储,零外部依赖,可单测。持久化(TTL/DB)由调用方按需挂。
"""
from __future__ import annotations

import hashlib
import json
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Any, Dict, Iterable, List, Optional, Sequence


class ActionRisk(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class PermissionMode(str, Enum):
    """Named permission modes shared across generic confirmation and household delegation.

    Strictly ordered from most restrictive to most permissive for intersection:
      ECHO_ONLY < SUGGEST_ONLY < CONFIRM_BEFORE_WRITE < AUTO_WRITE
    Raw integers from legacy modules MUST NOT be passed directly where a
    PermissionMode is expected.
    """

    ECHO_ONLY = "echo_only"
    SUGGEST_ONLY = "suggest_only"
    CONFIRM_BEFORE_WRITE = "confirm_before_write"
    AUTO_WRITE = "auto_write"


_PERMISSION_MODE_RANK: Dict[PermissionMode, int] = {
    PermissionMode.ECHO_ONLY: 0,
    PermissionMode.SUGGEST_ONLY: 1,
    PermissionMode.CONFIRM_BEFORE_WRITE: 2,
    PermissionMode.AUTO_WRITE: 3,
}


def _coerce_strict_permission_mode(mode: Any) -> PermissionMode:
    """Require an explicit PermissionMode; forbid conflating raw integers."""
    if isinstance(mode, PermissionMode):
        return mode
    if isinstance(mode, int) or isinstance(mode, bool):
        raise TypeError(
            "Raw integer/bool delegation levels cannot be conflated across modules; "
            "convert explicitly to PermissionMode first."
        )
    raise TypeError(f"Expected PermissionMode, got {type(mode).__name__}")


def intersect_permission_modes(*modes: Any) -> PermissionMode:
    """Return the strictest (most restrictive) PermissionMode across all layers.

    Empty inputs fail closed to PermissionMode.ECHO_ONLY.
    Raw integers are explicitly rejected to prevent cross-module semantic drift.
    """
    if not modes:
        return PermissionMode.ECHO_ONLY
    coerced = [_coerce_strict_permission_mode(m) for m in modes]
    return min(coerced, key=lambda m: _PERMISSION_MODE_RANK[m])


@dataclass(frozen=True)
class WriteAuthorizationDecision:
    """Structured authorization decision: permission check precedes confirmation."""

    allowed: bool
    requires_confirmation: bool
    echo_only: bool
    effective_mode: PermissionMode
    reason: str


@dataclass
class ConfirmationContract:
    """Content-bound confirmation record (A04).

    Binds confirmation to session, user, purpose, action, canonical payload digest,
    object version, idempotency key, expiry, and withdrawal state.
    """

    session_id: str
    user_id: str
    purpose: str
    action: str
    payload_digest: str
    object_version: str
    idempotency_key: str
    expires_at: str
    withdrawn_at: Optional[str] = None
    confirmation_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    status: str = "approved"  # pending | approved | rejected | withdrawn

    def withdraw(self, at: Optional[datetime] = None) -> None:
        self.withdrawn_at = (at or datetime.now()).isoformat()
        self.status = "withdrawn"


@dataclass(frozen=True)
class ConfirmationVerificationResult:
    valid: bool
    code: str
    reason: str


def compute_payload_digest(payload: Any) -> str:
    """Compute a deterministic SHA-256 hex digest for structured action payloads."""
    canonical = json.dumps(
        payload,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def create_confirmation_contract(
    *,
    session_id: str,
    user_id: str,
    purpose: str,
    action: str,
    payload: Any = None,
    payload_digest: Optional[str] = None,
    object_version: Any = "1",
    idempotency_key: Optional[str] = None,
    ttl_seconds: int = 900,
    now: Optional[datetime] = None,
    status: str = "approved",
) -> ConfirmationContract:
    """Create a content-bound ConfirmationContract."""
    ts = now or datetime.now()
    digest = payload_digest if payload_digest is not None else compute_payload_digest(payload)
    return ConfirmationContract(
        session_id=str(session_id),
        user_id=str(user_id),
        purpose=str(purpose),
        action=str(action),
        payload_digest=str(digest),
        object_version=str(object_version),
        idempotency_key=str(idempotency_key or uuid.uuid4()),
        expires_at=(ts + timedelta(seconds=max(0, int(ttl_seconds)))).isoformat(),
        withdrawn_at=None,
        created_at=ts.isoformat(),
        status=status,
    )


def verify_confirmation(
    contract: Optional[ConfirmationContract],
    *,
    session_id: str,
    user_id: str,
    purpose: str,
    action: str,
    payload: Any = None,
    payload_digest: Optional[str] = None,
    object_version: Any = None,
    idempotency_key: Optional[str] = None,
    now: Optional[datetime] = None,
    permission_modes: Optional[Sequence[PermissionMode]] = None,
) -> ConfirmationVerificationResult:
    """Verify a content-bound ConfirmationContract against current execution context.

    Checks permission intersection first (if provided), then withdrawal, status,
    expiry, session/user/purpose/action, version, idempotency key, and payload digest.
    """
    if permission_modes is not None:
        effective = intersect_permission_modes(*permission_modes)
        if effective == PermissionMode.ECHO_ONLY:
            return ConfirmationVerificationResult(
                valid=False,
                code="ECHO_ONLY_FORBIDDEN",
                reason="当前权限为只看不存（ECHO_ONLY），即使已确认也禁止写入。",
            )

    if contract is None:
        return ConfirmationVerificationResult(
            valid=False,
            code="MISSING_CONFIRMATION",
            reason="缺少有效的确认凭证。",
        )

    if contract.withdrawn_at is not None or contract.status == "withdrawn":
        return ConfirmationVerificationResult(
            valid=False,
            code="CONFIRMATION_WITHDRAWN",
            reason="确认凭证已撤回，不能继续使用。",
        )

    if contract.status != "approved":
        return ConfirmationVerificationResult(
            valid=False,
            code="CONFIRMATION_NOT_APPROVED",
            reason=f"确认凭证状态为 {contract.status}，未处于已批准状态。",
        )

    check_time = now or datetime.now()
    try:
        expires_dt = datetime.fromisoformat(str(contract.expires_at))
    except Exception:
        return ConfirmationVerificationResult(
            valid=False,
            code="INVALID_EXPIRY",
            reason="确认凭证有效期格式无效。",
        )
    if check_time > expires_dt:
        return ConfirmationVerificationResult(
            valid=False,
            code="CONFIRMATION_EXPIRED",
            reason="确认凭证已过期，请重新确认。",
        )

    if str(contract.session_id) != str(session_id):
        return ConfirmationVerificationResult(
            valid=False,
            code="SESSION_MISMATCH",
            reason="会话身份变更，旧确认已失效。",
        )
    if str(contract.user_id) != str(user_id):
        return ConfirmationVerificationResult(
            valid=False,
            code="USER_MISMATCH",
            reason="用户身份变更，旧确认已失效。",
        )
    if str(contract.purpose) != str(purpose):
        return ConfirmationVerificationResult(
            valid=False,
            code="PURPOSE_MISMATCH",
            reason="用途变更，旧确认已失效。",
        )
    if str(contract.action) != str(action):
        return ConfirmationVerificationResult(
            valid=False,
            code="ACTION_MISMATCH",
            reason="动作变更，旧确认已失效。",
        )
    if object_version is not None and str(contract.object_version) != str(object_version):
        return ConfirmationVerificationResult(
            valid=False,
            code="VERSION_MISMATCH",
            reason="对象版本变更，旧确认已失效。",
        )
    if idempotency_key is not None and str(contract.idempotency_key) != str(idempotency_key):
        return ConfirmationVerificationResult(
            valid=False,
            code="IDEMPOTENCY_KEY_MISMATCH",
            reason="幂等键不匹配，旧确认已失效。",
        )

    expected_digest = (
        str(payload_digest)
        if payload_digest is not None
        else compute_payload_digest(payload)
    )
    if str(contract.payload_digest) != expected_digest:
        return ConfirmationVerificationResult(
            valid=False,
            code="PAYLOAD_DIGEST_MISMATCH",
            reason="操作内容（金额、目标或参数）已变更，旧确认已失效，需重新确认。",
        )

    return ConfirmationVerificationResult(valid=True, code="OK", reason="确认凭证校验通过。")


_HIGH_KEYWORDS = ("purchase", "payment", "irreversible", "delete", "reset", "transfer")
_MEDIUM_KEYWORDS = ("plan", "schedule", "commit", "activate", "register", "complete", "claim")


def risk_for_action(category: str) -> ActionRisk:
    """按动作类别(或描述)映射风险等级。默认 low。"""
    cat = (category or "").lower()
    if any(k in cat for k in _HIGH_KEYWORDS):
        return ActionRisk.HIGH
    if any(k in cat for k in _MEDIUM_KEYWORDS):
        return ActionRisk.MEDIUM
    return ActionRisk.LOW


def requires_confirmation(risk, delegation_level: Any = 1) -> bool:
    """是否需用户确认。risk 可为 ActionRisk 或字符串。

    Supports named PermissionMode explicitly. Rejects household DelegationLevel
    enum objects to prevent silent semantic conflict on raw integer 3.
    """
    r = risk if isinstance(risk, ActionRisk) else ActionRisk(str(risk or "low"))
    if isinstance(delegation_level, PermissionMode):
        if delegation_level == PermissionMode.ECHO_ONLY:
            return True
        if r == ActionRisk.HIGH:
            return True
        if delegation_level in (PermissionMode.SUGGEST_ONLY, PermissionMode.CONFIRM_BEFORE_WRITE):
            return r != ActionRisk.LOW
        # AUTO_WRITE
        return False
    # Forbid passing household DelegationLevel (where 3 == ECHO_ONLY) as a raw int
    if type(delegation_level).__name__ == "DelegationLevel":
        raise TypeError(
            "Cannot pass household DelegationLevel directly to generic requires_confirmation(); "
            "convert via permission_mode_from_delegation() first."
        )
    if r == ActionRisk.HIGH:
        return True
    if r == ActionRisk.MEDIUM:
        return int(delegation_level or 0) < 3
    return False


def evaluate_write_authorization(
    risk: Any,
    permission_modes: Any,
    *,
    confirmed: bool = False,
    contract: Optional[ConfirmationContract] = None,
    session_id: Optional[str] = None,
    user_id: Optional[str] = None,
    purpose: Optional[str] = None,
    action: Optional[str] = None,
    payload: Any = None,
    payload_digest: Optional[str] = None,
    object_version: Any = None,
    idempotency_key: Optional[str] = None,
    now: Optional[datetime] = None,
    require_contract: Optional[bool] = None,
) -> WriteAuthorizationDecision:
    """Unified A04 gate: check permission intersection first, then content-bound confirmation.

    - Forbids raw integers (must supply PermissionMode or sequence of PermissionMode).
    - ECHO_ONLY ALWAYS forbids persistence even when confirmed=True or a valid contract exists.
    - When multiple permission layers are provided, takes the strictest intersection.
    """
    if isinstance(permission_modes, PermissionMode):
        modes_list: List[PermissionMode] = [permission_modes]
    elif isinstance(permission_modes, (list, tuple, set, frozenset)):
        modes_list = [_coerce_strict_permission_mode(m) for m in permission_modes]
    else:
        modes_list = [_coerce_strict_permission_mode(permission_modes)]

    effective = intersect_permission_modes(*modes_list)
    if effective == PermissionMode.ECHO_ONLY:
        return WriteAuthorizationDecision(
            allowed=False,
            requires_confirmation=False,
            echo_only=True,
            effective_mode=effective,
            reason="echo_only_forbidden",
        )

    r = risk if isinstance(risk, ActionRisk) else ActionRisk(str(risk or "low"))
    needs_conf = (
        r == ActionRisk.HIGH
        or effective in (PermissionMode.SUGGEST_ONLY, PermissionMode.CONFIRM_BEFORE_WRITE)
    )
    if not needs_conf:
        return WriteAuthorizationDecision(
            allowed=True,
            requires_confirmation=False,
            echo_only=False,
            effective_mode=effective,
            reason="allowed_auto",
        )

    must_have_contract = (
        require_contract
        if require_contract is not None
        else (contract is not None or payload is not None or payload_digest is not None or r == ActionRisk.HIGH)
    )
    if contract is not None:
        verdict = verify_confirmation(
            contract,
            session_id=str(session_id or ""),
            user_id=str(user_id or ""),
            purpose=str(purpose or ""),
            action=str(action or ""),
            payload=payload,
            payload_digest=payload_digest,
            object_version=object_version,
            idempotency_key=idempotency_key,
            now=now,
            permission_modes=modes_list,
        )
        if verdict.valid:
            return WriteAuthorizationDecision(
                allowed=True,
                requires_confirmation=True,
                echo_only=False,
                effective_mode=effective,
                reason="allowed_with_verified_contract",
            )
        return WriteAuthorizationDecision(
            allowed=False,
            requires_confirmation=True,
            echo_only=False,
            effective_mode=effective,
            reason=f"confirmation_invalid:{verdict.code}",
        )

    if must_have_contract:
        return WriteAuthorizationDecision(
            allowed=False,
            requires_confirmation=True,
            echo_only=False,
            effective_mode=effective,
            reason="confirmation_contract_required",
        )

    if confirmed:
        return WriteAuthorizationDecision(
            allowed=True,
            requires_confirmation=True,
            echo_only=False,
            effective_mode=effective,
            reason="allowed_confirmed",
        )
    return WriteAuthorizationDecision(
        allowed=False,
        requires_confirmation=True,
        echo_only=False,
        effective_mode=effective,
        reason="confirmation_required",
    )


@dataclass
class PendingConfirmation:
    id: str
    user_id: str
    action_id: str
    description: str
    risk: str = "medium"
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    status: str = "pending"  # pending | approved | rejected


class ConfirmationStore:
    """待确认动作内存存储(线程安全),带 TTL 清理。"""

    TTL_HOURS = 24

    def __init__(self) -> None:
        self._items: Dict[str, PendingConfirmation] = {}
        self._contracts: Dict[str, ConfirmationContract] = {}
        self._lock = threading.Lock()

    def register_contract(self, contract: ConfirmationContract) -> ConfirmationContract:
        with self._lock:
            self._contracts[contract.confirmation_id] = contract
        return contract

    def get_contract(self, confirmation_id: str) -> Optional[ConfirmationContract]:
        with self._lock:
            return self._contracts.get(confirmation_id)

    def withdraw_contract(self, confirmation_id: str, *, at: Optional[datetime] = None) -> bool:
        with self._lock:
            contract = self._contracts.get(confirmation_id)
            if contract is None:
                return False
            contract.withdraw(at=at)
            return True

    def add(self, user_id: str, action_id: str, description: str, risk) -> PendingConfirmation:
        conf = PendingConfirmation(
            id=str(uuid.uuid4()),
            user_id=user_id,
            action_id=action_id,
            description=description,
            risk=risk.value if isinstance(risk, ActionRisk) else str(risk),
        )
        with self._lock:
            self._items[conf.id] = conf
        return conf

    def get(self, conf_id: str) -> Optional[PendingConfirmation]:
        with self._lock:
            return self._items.get(conf_id)

    def _set_status(self, conf_id: str, status: str) -> bool:
        with self._lock:
            conf = self._items.get(conf_id)
            if conf is None or conf.status != "pending":
                return False
            conf.status = status
            return True

    def approve(self, conf_id: str) -> bool:
        return self._set_status(conf_id, "approved")

    def reject(self, conf_id: str) -> bool:
        return self._set_status(conf_id, "rejected")

    def list_pending(self, user_id: str) -> List[PendingConfirmation]:
        with self._lock:
            return [c for c in self._items.values()
                    if c.user_id == user_id and c.status == "pending"]

    def cleanup_expired(self) -> int:
        cutoff = datetime.now() - timedelta(hours=self.TTL_HOURS)
        cutoff_iso = cutoff.isoformat()
        removed = 0
        with self._lock:
            expired = [cid for cid, c in self._items.items()
                       if c.status == "pending" and c.created_at < cutoff_iso]
            for cid in expired:
                self._items.pop(cid)
                removed += 1
        return removed

    def reset(self) -> None:
        with self._lock:
            self._items.clear()
            self._contracts.clear()


_store: Optional[ConfirmationStore] = None
_store_lock = threading.Lock()


def get_confirmation_store() -> ConfirmationStore:
    """全局单例"""
    global _store
    if _store is None:
        with _store_lock:
            if _store is None:
                _store = ConfirmationStore()
    return _store


__all__ = [
    "ActionRisk",
    "PermissionMode",
    "WriteAuthorizationDecision",
    "ConfirmationContract",
    "ConfirmationVerificationResult",
    "compute_payload_digest",
    "create_confirmation_contract",
    "verify_confirmation",
    "intersect_permission_modes",
    "evaluate_write_authorization",
    "risk_for_action",
    "requires_confirmation",
    "PendingConfirmation",
    "ConfirmationStore",
    "get_confirmation_store",
]
