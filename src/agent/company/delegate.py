"""Production adapter: wrap an existing domain handler in the company ticket layer.

Behaviour is unchanged unless AGENT_COMPANY is enabled. The real handler stays the
department worker; phase tickets are derived only from trace entries actually
observed (the live Trace object passed to the handler, or the response trace), so
status is never invented. Delegate mode suppresses the fixed plan rail and does
not fabricate artifacts.
"""
from __future__ import annotations

import os

from agent.company.org import PLAN_STEPS
from agent.company.orchestrator import CompanyOrchestrator

DEPT_NAMES = {"travel": "出行部", "energy": "节能部"}

_TRAVEL_HINTS = {
    "intake": ("确定本轮行程目标", "复用已保存日程", "继续补查当前公共行程道路", "intake", "问卷", "澄清", "收集", "资料"),
    "verify_places": ("核验目的地", "核验公共地点", "核验你指定的公共目的地", "核对地点查询结果",
                      "地点", "选站", "消歧", "geocode", "place"),
    "routes": ("查询跨城到达路线", "到达路线", "到达交通", "独立到达交通", "补查公共道路",
               "补查尚未核验", "比较分段交通", "路线", "route", "公交", "骑行", "天气", "weather", "地铁"),
    "carbon_cost": ("碳排", "carbon", "房晚", "费用", "cost"),
    "reviewer": ("校验", "审校", "核对", "validate", "check", "review", "复核"),
    "presenter": ("呈现", "报告", "report", "地图", "推荐", "present", "最终行程", "行程建议"),
}
_ENERGY_HINTS = {
    "intake": ("合并家庭画像与本轮需求", "确认缺失的家庭信息", "家庭画像", "家庭信息", "intake", "问卷", "澄清", "采集"),
    "estimate": ("估算", "estimate", "用量", "排放", "收益", "参数"),
    "candidates": ("筛选家庭措施", "比较家庭行动", "重规划恢复可行候选", "候选", "行动", "方案", "排名", "jev"),
    "reviewer": ("核对原草稿与当前家庭条件", "校验", "审校", "review", "validate", "约束", "守卫"),
    "weekly": ("周", "weekly", "tracker", "打卡", "今日", "日程"),
    "presenter": ("呈现", "报告", "report", "present", "卡片", "建议"),
}


def enabled() -> bool:
    return os.environ.get("AGENT_COMPANY", "off").strip().lower() in ("1", "true", "on", "yes")


def _trace_entries(response, kwargs):
    entries = []
    trace = kwargs.get("trace")
    steps = getattr(trace, "steps", None) if trace is not None else None
    if isinstance(steps, list):
        entries.extend(entry for entry in steps if isinstance(entry, dict))
    resp_trace = getattr(response, "trace", None)
    if isinstance(resp_trace, list):
        entries.extend(entry for entry in resp_trace if isinstance(entry, dict))
    if not entries:
        info = getattr(response, "personalization_info", None) or {}
        if isinstance(info.get("trace"), list):
            entries.extend(entry for entry in info["trace"] if isinstance(entry, dict))
    return entries


def _phase_status(department, trace_entries):
    """Map observed trace entries to department roles by the most specific label match."""
    hints = _TRAVEL_HINTS if department == "travel" else _ENERGY_HINTS
    order = PLAN_STEPS.get(department, ())
    states = {}   # role -> status
    labels = {}   # role -> latest observed label
    rank = {"blocked": 3, "done": 2, "running": 1}
    for entry in trace_entries or ():
        if not isinstance(entry, dict):
            continue
        text = " ".join(str(entry.get(key, "") or "") for key in ("step", "label")).lower()
        if not text.strip():
            continue
        best_role, best_len = None, 0
        for role in order:
            words = hints.get(role, ())
            matched = max((len(word) for word in words if word.lower() in text), default=0)
            if matched > best_len:
                best_role, best_len = role, matched
        if best_role is None:
            continue
        raw = str(entry.get("status", "done") or "done").lower()
        if raw in ("error", "failed", "cancelled"):
            status = "blocked"
        elif raw in ("running", "started", "pending"):
            status = "running"
        else:
            status = "done"
        previous = states.get(best_role)
        if previous is None or rank[status] > rank[previous]:
            states[best_role] = status
        label = str(entry.get("label", "") or "").strip()
        if label and best_role not in labels:
            labels[best_role] = label[:60]
    result = {role: states[role] for role in order if role in states}
    return result, labels


class DelegatingAdapter:
    # Delegate mode has no per-role plan; suppress the fixed pending rail so the
    # UI never shows misleading "待开始" steps for work already done.
    suppress_plan = True

    def __init__(self, department, handler, args, kwargs):
        self.department = department
        self.handler = handler
        self.args = args
        self.kwargs = kwargs
        self.raised = None
        self.response = None

    def run(self, *, board, lead, message, user_id, conversation_id, scope, policy, token_caps):
        try:
            response = self.handler(*self.args, **self.kwargs)
        except BaseException as exc:  # noqa: BLE001 - re-raised by run_department
            self.raised = exc
            raise
        self.response = response
        statuses, labels = _phase_status(self.department, _trace_entries(response, self.kwargs))
        for role, status in statuses.items():
            ticket = board.open(
                department=self.department, role=role, parent_id=lead.ticket_id,
                goal=role, budget={"tokens": int(token_caps.get(role, 800))},
            )
            board.start(ticket.ticket_id)
            if status == "running":
                continue
            if status == "blocked":
                board.block(ticket.ticket_id, "PHASE_ERROR", labels.get(role, role))
            else:
                board.finish(ticket.ticket_id, summary=labels.get(role, "") or "阶段已记录", status="done")
        name = DEPT_NAMES.get(self.department, self.department)
        summary = (f"{name}已完成 {len(statuses)} 个阶段" if statuses
                   else f"{name}已完成本轮处理")
        return {
            "status": "done",
            "summary": summary,
            "evidence_refs": [],
            "artifact_refs": [],
            "response": response,
        }


def run_department(department, handler, agent, args, kwargs):
    """Entry point used by GreenAgent._company_worker when AGENT_COMPANY=on."""
    if not enabled():
        return handler(*args, **kwargs)
    user_id = str(args[0]) if len(args) > 0 else str(kwargs.get("user_id", ""))
    message = str(args[1]) if len(args) > 1 else str(kwargs.get("message", ""))
    conversation_id = args[2] if len(args) > 2 else kwargs.get("conversation_id")
    adapter = DelegatingAdapter(department, handler, args, kwargs)
    try:
        result = CompanyOrchestrator().handle(
            user_id=user_id, message=message, conversation_id=conversation_id, adapter=adapter,
            resolved_department=department,
        )
    except BaseException:
        if adapter.raised is not None:
            raise adapter.raised
        if adapter.response is not None:
            return adapter.response
        raise
    if adapter.raised is not None:
        raise adapter.raised
    if result.response is not None:
        return result.response
    if adapter.response is not None:
        # The domain work already succeeded; never lose it to a bookkeeping error.
        return adapter.response
    raise RuntimeError("company delegate produced no response")
