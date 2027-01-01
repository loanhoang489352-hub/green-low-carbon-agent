"""Travel department adapter: deterministic 6-role ticket pipeline over scoped contexts.

No LLM / network / database calls here. Each role service only ever sees the
whitelisted, token-capped context produced by ``scope(...)``.
"""
from __future__ import annotations

import inspect
from typing import Any, Callable, Iterable, Optional

from .. import events
from ..org import PLAN_STEPS

DEPARTMENT = "travel"
SUMMARY_MAX = 200
EVIDENCE_MAX = 32
DEFAULT_TOKEN_CAP = 800
_APPROVAL_TARGET = "本次出行方案"


def _dedupe_append(target: list, items: Iterable, *, limit: Optional[int] = None) -> None:
    for item in items:
        if item not in target:
            target.append(item)
            if limit is not None and len(target) >= limit:
                break


def _as_dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _scoped(scope, role: str, inputs: dict, *, max_tokens: int, evidence_refs: list) -> dict:
    """Call scope; forward evidence_refs only when the scope callable accepts it."""
    try:
        params = inspect.signature(scope).parameters
        accepts_refs = "evidence_refs" in params or any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
        )
    except (TypeError, ValueError):
        accepts_refs = False
    if accepts_refs:
        return scope(role, inputs, max_tokens=max_tokens, evidence_refs=evidence_refs)
    return scope(role, inputs, max_tokens=max_tokens)


def _as_ref_list(value: Any) -> list:
    if isinstance(value, (list, tuple)):
        return list(value)
    return []


class TravelDepartment:
    def __init__(self, services=None, approval_actions=()):
        self.services: dict[str, Callable[[dict], dict]] = dict(services or {})
        self.approval_actions = tuple(approval_actions or ())

    # ------------------------------------------------------------ role inputs
    def _build_inputs(self, role: str, *, message: str, slots: dict, data: dict, evidence: list) -> dict:
        if role == "intake":
            return {"message": message}
        if role == "verify_places":
            return {
                "places": slots.get("places", []),
                "location": slots.get("location"),
                "slots": slots,
            }
        if role == "routes":
            return {
                "origin": slots.get("origin"),
                "destination": slots.get("destination"),
                "depart_at": slots.get("depart_at"),
                "modes": slots.get("modes"),
                "slots": slots,
                "location": slots.get("location"),
            }
        if role == "carbon_cost":
            return {
                "routes": data.get("routes", []),
                "factors_ref": data.get("factors_ref"),
                "slots": slots,
            }
        if role == "reviewer":
            return {
                "candidates": data.get("candidates", data.get("options", [])),
                "constraints": slots.get("constraints", []),
                "evidence_refs": list(evidence),
                "slots": slots,
            }
        if role == "presenter":
            return {
                "options": data.get("options", data.get("candidates", [])),
                "recommendation": data.get("recommendation"),
                "artifacts": data.get("artifacts", []),
                "confirmed": bool(data.get("confirmed", False)),
                "slots": slots,
            }
        return {}

    # -------------------------------------------------------------- approvals
    def _emit_approvals(self, *, policy, slots: dict) -> None:
        data_scope: dict = {}
        for key in ("origin", "destination", "modes"):
            if slots.get(key) is not None:
                data_scope[key] = slots[key]
        for action in self.approval_actions:
            try:
                needed = policy.needs_approval(DEPARTMENT, action)
            except Exception:
                needed = False
            if needed:
                events.emit(
                    "approval",
                    events.approval_payload(action, target=_APPROVAL_TARGET, data_scope=data_scope),
                )

    # --------------------------------------------------------------- artifacts
    def _emit_artifacts(self, out: dict, *, run_id: str, artifact_refs: list) -> None:
        candidates: list = []
        if isinstance(out.get("artifact"), dict):
            candidates.append(out["artifact"])
        artifacts = out.get("artifacts")
        if isinstance(artifacts, list):
            candidates.extend(a for a in artifacts if isinstance(a, dict))
        for artifact in candidates:
            ref = artifact.get("ref")
            if not ref:
                continue
            artifact_id = artifact.get("artifact_id") or f"art_{run_id}_{DEPARTMENT}"
            payload = events.artifact_payload(
                artifact_id,
                artifact.get("type") or "travel_routes",
                artifact.get("version") or 1,
                ref,
                artifact.get("sha256"),
            )
            events.emit("artifact", payload)
            _dedupe_append(artifact_refs, [artifact_id])

    # ------------------------------------------------------------------- run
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
        steps = PLAN_STEPS[DEPARTMENT]
        caps = token_caps or {}
        slots: dict = {}
        data: dict = {}
        evidence: list = []
        artifact_refs: list = []
        presenter_summary = ""
        presenter_response = None

        for role in steps:
            if role == "presenter":
                self._emit_approvals(policy=policy, slots=slots)

            max_tokens = int(caps.get(role, DEFAULT_TOKEN_CAP))
            ticket = board.open(
                department=DEPARTMENT,
                role=role,
                parent_id=lead.ticket_id,
                goal=role,
                budget={"tokens": max_tokens},
            )
            board.start(ticket.ticket_id)

            inputs = self._build_inputs(role, message=message, slots=slots, data=data, evidence=evidence)
            ctx = _scoped(scope, role, inputs, max_tokens=max_tokens, evidence_refs=list(evidence))

            service = self.services.get(role)
            if service is None:
                out: Any = {
                    "status": "ok",
                    "summary": f"{role}完成",
                    "evidence_refs": [],
                    "data": {},
                }
            else:
                try:
                    out = service(ctx)
                except Exception:
                    out = {
                        "status": "error",
                        "reason_code": "SERVICE_ERROR",
                        "summary": f"{role}执行失败",
                    }
                if not isinstance(out, dict):
                    out = {
                        "status": "error",
                        "reason_code": "INVALID_SERVICE_OUTPUT",
                        "summary": f"{role}返回无效输出",
                    }

            summary = str(out.get("summary") or "")[:SUMMARY_MAX]
            status = out.get("status", "ok")
            if status != "ok" or out.get("blocked"):
                reason_code = out.get("reason_code") or "BLOCKED"
                board.block(ticket.ticket_id, reason_code, summary)
                return {
                    "status": "blocked",
                    "error_code": reason_code,
                    "summary": summary,
                    "response": None,
                    "evidence_refs": list(evidence),
                }

            out_refs = _as_ref_list(out.get("evidence_refs"))
            out_data = _as_dict(out.get("data"))

            ticket_artifact_refs: list = []
            if role == "presenter":
                self._emit_artifacts(out, run_id=lead.run_id, artifact_refs=artifact_refs)
                ticket_artifact_refs = list(artifact_refs)

            board.finish(
                ticket.ticket_id,
                summary=summary,
                evidence_refs=out_refs,
                artifact_refs=ticket_artifact_refs,
                status="done",
            )
            _dedupe_append(evidence, out_refs, limit=EVIDENCE_MAX)
            if out_data:
                data.update(out_data)
                if role == "intake" and isinstance(out_data.get("slots"), dict):
                    slots = out_data["slots"]
            if role == "presenter":
                presenter_summary = summary
                presenter_response = out.get("response")

        return {
            "status": "done",
            "summary": presenter_summary or "出行方案完成",
            "evidence_refs": evidence,
            "artifact_refs": artifact_refs,
            "response": presenter_response or data.get("response"),
        }
