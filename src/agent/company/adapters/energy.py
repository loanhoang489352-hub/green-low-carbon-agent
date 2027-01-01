"""Energy department adapter: deterministic 6-role orchestration for home energy saving.

Only编排与事件: no LLM / network / database calls. Each role service sees a
scope-trimmed minimal context (scoped_context), never the raw message history
or other departments' data.
"""
from __future__ import annotations

from typing import Any, Callable, Iterable, Optional

from .. import events
from ..org import PLAN_STEPS

EVIDENCE_MAX = 32
SUMMARY_MAX = 200
APPROVAL_TARGET = "本次节能方案"
DATA_SCOPE_KEYS = ("delegation_level", "period")
DEFAULT_TOKEN_CAP = 800


def _summary(out: dict, role: str, fallback: str = "") -> str:
    raw = out.get("summary")
    text = str(raw).strip() if raw else ""
    if not text:
        text = fallback or f"{role}完成"
    return text[:SUMMARY_MAX]


def _merge_evidence(evidence: list, refs: Any) -> list:
    if isinstance(refs, (list, tuple)):
        incoming = list(refs)
    elif refs:
        incoming = [refs]
    else:
        incoming = []
    merged = list(evidence)
    for ref in incoming:
        if ref is None or ref == "":
            continue
        if ref not in merged:
            merged.append(ref)
    return merged[:EVIDENCE_MAX]


class EnergyDepartment:
    """能源部: 6 role tickets in order, scope-trimmed services, approval + artifact events."""

    def __init__(
        self,
        services: Optional[dict[str, Callable[[dict], Any]]] = None,
        approval_actions: Iterable[str] = (),
    ):
        self.services: dict[str, Callable[[dict], Any]] = dict(services or {})
        if isinstance(approval_actions, str):
            approval_actions = (approval_actions,)
        self.approval_actions = tuple(approval_actions or ())

    # ------------------------------------------------------------------ run

    def run(
        self,
        *,
        board,
        lead,
        message,
        user_id,
        conversation_id,
        scope,
        policy,
        token_caps,
    ) -> dict:
        caps = token_caps or {}
        data: dict[str, Any] = {}
        evidence: list = []
        artifact_ids: list = []
        presenter_summary = ""
        presenter_response = None

        for role in PLAN_STEPS["energy"]:
            cap = int(caps.get(role, DEFAULT_TOKEN_CAP))
            ticket = board.open(
                department="energy",
                role=role,
                parent_id=lead.ticket_id,
                goal=role,
                budget={"tokens": cap},
            )
            board.start(ticket.ticket_id)

            if role == "presenter":
                self._emit_approvals(policy, data)

            inputs = self._inputs(role, message=message, data=data, evidence=evidence)
            ctx = self._scoped(scope, role, inputs, evidence, cap)
            out = self._invoke(role, ctx)

            status = out.get("status", "ok")
            if status != "ok" or out.get("blocked"):
                reason = str(out.get("reason_code") or "BLOCKED")
                summary = _summary(out, role, fallback=reason)
                board.block(ticket.ticket_id, reason, summary)
                return {
                    "status": "blocked",
                    "error_code": reason,
                    "summary": summary,
                    "response": None,
                    "evidence_refs": list(evidence),
                }

            summary = _summary(out, role)
            out_data = out.get("data")
            if isinstance(out_data, dict):
                data.update(out_data)
            role_refs = out.get("evidence_refs")
            evidence = _merge_evidence(evidence, role_refs)

            artifact_refs: list = []
            if role == "presenter":
                presenter_summary = summary
                presenter_response = out.get("response")
                artifact_refs = self._emit_artifacts(out, lead)
                artifact_ids.extend(artifact_refs)

            board.finish(
                ticket.ticket_id,
                summary=summary,
                evidence_refs=role_refs if isinstance(role_refs, (list, tuple)) else (),
                artifact_refs=artifact_refs,
                status="done",
            )

        return {
            "status": "done",
            "summary": presenter_summary or "节能方案完成",
            "evidence_refs": list(evidence),
            "artifact_refs": artifact_ids,
            "response": presenter_response or data.get("response"),
        }

    # ------------------------------------------------------------- internals

    def _invoke(self, role: str, ctx: dict) -> dict:
        service = self.services.get(role)
        if service is None:
            return {"status": "ok", "summary": f"{role}完成", "evidence_refs": [], "data": {}}
        try:
            out = service(ctx)
        except Exception:
            return {
                "status": "error",
                "reason_code": "SERVICE_FAILED",
                "summary": f"{role}失败",
                "evidence_refs": [],
                "data": {},
            }
        if not isinstance(out, dict):
            return {
                "status": "error",
                "reason_code": "SERVICE_FAILED",
                "summary": f"{role}返回格式错误",
                "evidence_refs": [],
                "data": {},
            }
        return out

    def _scoped(self, scope, role: str, inputs: dict, evidence: list, cap: int) -> dict:
        ctx = scope(role, inputs, max_tokens=cap)
        if not isinstance(ctx, dict):
            return {"role": role, "evidence_refs": list(evidence)}
        # scoped_context puts evidence_refs via keyword arg, not from inputs; fill it
        # with the whitelisted accumulated refs when the scope did not carry them.
        if not ctx.get("evidence_refs") and inputs.get("evidence_refs"):
            ctx["evidence_refs"] = list(inputs["evidence_refs"])
        return ctx

    def _inputs(self, role: str, *, message: str, data: dict, evidence: list) -> dict:
        if role == "intake":
            return {
                "message": message,
                "household": {},
                "period": None,
                "constraints": [],
                "delegation_level": None,
                "slots": {},
            }
        if role == "estimate":
            return {
                "household": data.get("household", {}),
                "usage": data.get("usage"),
                "factors_ref": data.get("factors_ref"),
                "delegation_level": data.get("delegation_level"),
            }
        if role == "candidates":
            return {
                "estimate": data.get("estimate"),
                "constraints": data.get("constraints", []),
                "delegation_level": data.get("delegation_level"),
                "evidence_refs": list(evidence),
            }
        if role == "reviewer":
            return {
                "candidates": data.get("candidates", []),
                "constraints": data.get("constraints", []),
                "evidence_refs": list(evidence),
                "delegation_level": data.get("delegation_level"),
            }
        if role == "weekly":
            return {
                "plan": data.get("plan"),
                "today": data.get("today"),
                "tracker": data.get("tracker"),
            }
        # presenter
        return {
            "plan": data.get("plan"),
            "alternatives": data.get("alternatives", []),
            "sources": data.get("sources", []),
            "evidence_refs": list(evidence),
        }

    def _emit_approvals(self, policy, data: dict) -> None:
        needs = getattr(policy, "needs_approval", None)
        for action in self.approval_actions:
            if needs is None or not needs("energy", action):
                continue
            data_scope = {k: data[k] for k in DATA_SCOPE_KEYS if data.get(k) is not None}
            events.emit(
                events.EVENT_APPROVAL,
                events.approval_payload(action, target=APPROVAL_TARGET, data_scope=data_scope),
            )

    def _emit_artifacts(self, out: dict, lead) -> list:
        raw = []
        single = out.get("artifact")
        if isinstance(single, dict):
            raw.append(single)
        multi = out.get("artifacts")
        if isinstance(multi, (list, tuple)):
            raw.extend(a for a in multi if isinstance(a, dict))
        artifact_ids: list = []
        for artifact in raw:
            ref = artifact.get("ref")
            if not ref:
                continue
            artifact_id = str(artifact.get("artifact_id") or f"art_{lead.run_id}_energy")
            payload = events.artifact_payload(
                artifact_id,
                artifact.get("type") or "energy_plan",
                artifact.get("version") or 1,
                ref,
                artifact.get("sha256"),
            )
            events.emit(events.EVENT_ARTIFACT, payload)
            if artifact_id not in artifact_ids:
                artifact_ids.append(artifact_id)
        return artifact_ids
