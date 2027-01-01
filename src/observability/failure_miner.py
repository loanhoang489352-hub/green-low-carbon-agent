"""从最近对话、反馈和审计中提取固定类别的失败信号。

只在内存中检查原始内容；JSON 报告和 CLI 输出只包含固定类别、固定摘要与计数。
"""
from __future__ import annotations

import json
import logging
import re
import sqlite3
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from paths import (
    ACCOUNTS_DB,
    FEEDBACK_DB,
    LOG_DIR,
    SHORT_TERM_DB,
)

logger = logging.getLogger(__name__)

DEFAULT_REPORT_PATH = LOG_DIR / "failure_report.json"

_SIGNALS = {
    "negative_feedback": ("high", "用户提交了负面反馈"),
    "comment_review": ("medium", "用户提交了评论反馈，需复核倾向"),
    "server_error": ("high", "服务端出现错误审计记录"),
    "user_frustration": ("medium", "用户表达了操作未达预期"),
    "why_behavior_review": ("low", "用户询问产品结果原因，需结合上下文复核"),
    "unquantified_carbon": ("high", "低碳答复缺少量化结果或未量化说明"),
    "carbon_intake_clarification": ("low", "低碳答复处于信息澄清，需复核后续是否量化"),
    "assistant_fallback": ("medium", "助手返回了降级或暂不可用提示"),
}
_SOURCE_KEYS = ("conversations", "feedback", "server_errors")

# 用户消息中的挫败/失败信号词
_FRUSTRATION_MARKERS = (
    "不行", "没用", "不对", "还是不行", "没反应", "点不了", "打不开",
    "报错", "失败", "错误", "没用上", "没生效", "没拿到", "拿不到", "显示不了",
    "看不到", "没有绿色", "没有低碳", "没体现", "不低碳", "不绿色",
)
_WHY_OMISSION_MARKERS = (
    "还没", "没有", "没先", "尚未", "未能", "未确认", "未询问", "未给出",
    "未生成", "未显示", "未呈现", "未推荐", "未渲染", "未弹出", "未保存",
)
_EXPECTED_ACTION_MARKERS = ("确认", "问我", "询问", "给出", "生成", "报告", "显示", "呈现", "推荐", "渲染", "弹出", "保存")
_PRODUCT_RESULT_MARKERS = ("报告", "行程", "路线", "地图", "表单", "建议", "推荐", "生成", "图片", "形象")

# 助手兜底/降级回复标记(说明某条路径没真正闭环)
_FALLBACK_MARKERS = (
    "暂时无法", "暂不可用", "暂时不可用", "无法提供", "请稍后再试",
    "服务暂时不可用", "我无法", "不支持", "尚未支持", "未开放",
)

# 低碳/碳排诉求关键词
_CARBON_REQUEST_MARKERS = (
    "低碳", "碳排", "碳排放", "绿色出行", "绿色低碳", "碳足迹", "减排",
    "环保出行", "kgco2", "碳多少", "排多少", "省多少碳",
)

# 量化回应的证据:带单位的数字,或诚实的「未量化」声明
_CARBON_QUANTIFIED_RE = re.compile(r"\d+(\.\d+)?\s*(kg|kwh|g|克|吨|元|度)", re.I)
_CARBON_DISCLAIMER_MARKERS = ("未量化", "无法量化", "不承诺", "无法估算", "暂不量化", "宁可未量化")
_QUANTITY_REQUEST_MARKERS = ("碳排多少", "排放多少", "减排多少", "减少多少碳", "省多少碳", "碳排放量", "多少kgco2")
_CLARIFICATION_VERBS = ("告诉我", "请提供", "请补充", "需要你提供", "需要您提供", "还需要", "能否提供", "请确认")
_MISSING_TRIP_INPUTS = ("距离", "起点", "终点", "出发地", "目的地", "路线", "交通方式", "公里数")
_ACTIONABLE_ADVICE = ("建议选择", "建议乘坐", "优先选择", "优先乘坐", "可以选择", "推荐乘坐", "改乘", "更环保", "更低碳", "更适合")
_TRIP_DISTANCE_RE = re.compile(r"\d+(?:\.\d+)?\s*(?:公里|千米|km)", re.I)


def _is_input_clarification(user_text: str, reply: str) -> bool:
    """An unanswered intake question is not a finished carbon estimate."""
    if "多少" in user_text or re.search(r"几\s*(?:公斤|千克|克|吨|kg)", user_text, re.I) \
            or any(marker in user_text for marker in _QUANTITY_REQUEST_MARKERS):
        return False
    if _TRIP_DISTANCE_RE.search(user_text) or any(marker in user_text for marker in ("到", "从", "去")):
        return False
    return (any(marker in reply for marker in _CLARIFICATION_VERBS)
            and any(marker in reply for marker in _MISSING_TRIP_INPUTS)
            and not any(marker in reply for marker in _ACTIONABLE_ADVICE))


def _frustration_signal(content: str) -> Optional[str]:
    """区分明确失败、产品结果问因与普通知识问因。"""
    if any(marker in content for marker in _FRUSTRATION_MARKERS):
        return "user_frustration"
    if "为什么" not in content:
        return None
    if (any(marker in content for marker in _WHY_OMISSION_MARKERS)
            and any(marker in content for marker in _EXPECTED_ACTION_MARKERS)):
        return "user_frustration"
    if any(marker in content for marker in _PRODUCT_RESULT_MARKERS):
        return "why_behavior_review"
    return None


def _iso_now() -> str:
    return datetime.now().isoformat()


def _cutoff(hours: int) -> str:
    return (datetime.now() - timedelta(hours=hours)).isoformat()


def _safe_sqlite_query(db_path: Path, sql: str, params: tuple = ()) -> List[sqlite3.Row]:
    """只读查询;DB/表不存在时返回空,绝不让挖掘器本身成为故障源。"""
    try:
        if not Path(db_path).exists():
            return []
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5000)
        conn.row_factory = sqlite3.Row
        try:
            return conn.execute(sql, params).fetchall()
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        logger.debug("failure_miner read %s skipped: %s", Path(db_path).name, type(e).__name__)
        return []


def _read_recent_conversations(hours: int) -> List[Dict[str, Any]]:
    """拉最近 N 小时有活动的会话，并排除有时间戳的窗口外旧消息。"""
    cutoff = _cutoff(hours)
    cutoff_dt = datetime.fromisoformat(cutoff)
    future_limit = datetime.now() + timedelta(minutes=5)
    rows = _safe_sqlite_query(
        SHORT_TERM_DB,
        """
        SELECT c.payload
        FROM conversation_meta m
        LEFT JOIN conversations c ON c.conversation_id = m.conversation_id
        WHERE m.last_activity >= ?
        ORDER BY m.last_activity DESC
        """,
        (cutoff,),
    )
    out: List[Dict[str, Any]] = []
    for r in rows:
        payload: List[Dict] = []
        try:
            payload = json.loads(r["payload"]) if r["payload"] else []
        except Exception:  # noqa: BLE001
            payload = []
        recent_payload = []
        for message in payload:
            if isinstance(message, dict) and message.get("timestamp"):
                try:
                    when = datetime.fromisoformat(str(message["timestamp"]).replace("Z", "+00:00"))
                    if when.tzinfo is not None:
                        when = when.astimezone().replace(tzinfo=None)
                    if when < cutoff_dt or when > future_limit:
                        continue
                except (TypeError, ValueError, OverflowError):
                    pass  # 旧格式或坏时间戳保留，避免静默丢信号
            recent_payload.append(message)
        out.append({
            "messages": recent_payload,
        })
    return out


def _read_recent_feedback(hours: int) -> List[Dict[str, Any]]:
    """仅取最近 N 小时反馈类型，不读取评论原文或身份。"""
    cutoff = _cutoff(hours)
    rows = _safe_sqlite_query(
        FEEDBACK_DB,
        """
        SELECT feedback_type
        FROM message_feedback
        WHERE created_at >= ? AND feedback_type IN ('dislike', 'comment')
        ORDER BY created_at DESC
        """,
        (cutoff,),
    )
    return [dict(r) for r in rows]


def _read_recent_server_errors(hours: int) -> Dict[str, Any]:
    """仅取最近 N 小时的错误审计类别，不读取异常详情。"""
    cutoff = _cutoff(hours)
    rows = _safe_sqlite_query(
        ACCOUNTS_DB,
        """
        SELECT status_code, action
        FROM audit_log
        WHERE created_at >= ? AND (status_code >= 500 OR lower(action) LIKE '%error%')
        ORDER BY created_at DESC
        """,
        (cutoff,),
    )
    return {"audit": [dict(r) for r in rows]}


def _flag_findings(
    conversations: List[Dict],
    feedback: List[Dict],
    server_errors: Dict,
) -> List[Dict[str, Any]]:
    counts: Counter[str] = Counter()

    # 1) 显式点踩
    for fb in feedback:
        if fb.get("feedback_type") == "dislike":
            counts["negative_feedback"] += 1
        elif fb.get("feedback_type") == "comment":
            counts["comment_review"] += 1

    # 2) 服务端 5xx / error 审计
    counts["server_error"] += len(server_errors.get("audit", []))

    # 3) 逐会话:挫败信号 / 兜底降级 / 低碳未量化
    for conv in conversations:
        msgs = [m for m in conv.get("messages", []) if isinstance(m, dict)]
        for i, m in enumerate(msgs):
            role = m.get("role")
            content = str(m.get("content") or "")
            if role == "assistant":
                if any(marker in content for marker in _FALLBACK_MARKERS):
                    counts["assistant_fallback"] += 1
                continue
            if role != "user":
                continue
            # 明确挫败与未确定的产品结果问因分级
            frustration = _frustration_signal(content)
            if frustration:
                counts[frustration] += 1
            # 低碳诉求是否被量化回应
            low = content.lower()
            if any(k in low for k in _CARBON_REQUEST_MARKERS):
                # 找该用户消息之后最近的助手回复
                assistant_reply = ""
                for later in msgs[i + 1:]:
                    if later.get("role") == "assistant":
                        assistant_reply = str(later.get("content") or "")
                        break
                if assistant_reply and not _CARBON_QUANTIFIED_RE.search(assistant_reply) \
                        and not any(d in assistant_reply for d in _CARBON_DISCLAIMER_MARKERS):
                    signal = ("carbon_intake_clarification" if _is_input_clarification(content, assistant_reply)
                              else "unquantified_carbon")
                    counts[signal] += 1

    return [
        {"type": signal, "severity": severity, "summary": summary, "count": counts[signal]}
        for signal, (severity, summary) in _SIGNALS.items()
        if counts[signal]
    ]


def mine_failures(hours: int = 5, limit: int = 200) -> Dict[str, Any]:
    """主入口:拉取 + 挖掘 → 结构化报告。"""
    conversations = _read_recent_conversations(hours)
    feedback = _read_recent_feedback(hours)
    server_errors = _read_recent_server_errors(hours)
    findings = _flag_findings(conversations, feedback, server_errors)

    return {
        "generated_at": _iso_now(),
        "window_hours": hours,
        "sources": {
            "conversations": len(conversations),
            "feedback": len(feedback),
            "server_errors": len(server_errors.get("audit", [])),
        },
        "findings_count": sum(finding["count"] for finding in findings),
        "findings": findings[:limit],
    }


def _safe_report(report: Dict[str, Any]) -> Dict[str, Any]:
    """落盘边界再次执行字段白名单；绝不序列化调用者附带的自由文本。"""
    def nonnegative_int(value: Any) -> int:
        return value if type(value) is int and value >= 0 else 0

    raw_sources = report.get("sources") if isinstance(report.get("sources"), dict) else {}
    counts: Counter[str] = Counter()
    for finding in report.get("findings", []):
        if isinstance(finding, dict) and finding.get("type") in _SIGNALS:
            counts[finding["type"]] += nonnegative_int(finding.get("count"))
    findings = [
        {"type": signal, "severity": severity, "summary": summary, "count": counts[signal]}
        for signal, (severity, summary) in _SIGNALS.items()
        if counts[signal]
    ]
    return {
        "generated_at": _iso_now(),
        "window_hours": nonnegative_int(report.get("window_hours")),
        "sources": {key: nonnegative_int(raw_sources.get(key)) for key in _SOURCE_KEYS},
        "findings_count": sum(counts.values()),
        "findings": findings,
    }


def write_report(report: Dict[str, Any], path: Optional[Path] = None) -> Path:
    """把报告落盘为 JSON(幂等覆盖)。"""
    dest = Path(path) if path else DEFAULT_REPORT_PATH
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".tmp")
    tmp.write_text(json.dumps(_safe_report(report), ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(dest)
    return dest


def run_and_write(hours: int = 5) -> Dict[str, Any]:
    """采集 + 落盘,返回报告(供调度器直接调用)。"""
    report = mine_failures(hours=hours)
    write_report(report)
    logger.info("failure_miner: %d findings -> %s", report["findings_count"], DEFAULT_REPORT_PATH)
    return report


__all__ = ["mine_failures", "write_report", "run_and_write", "DEFAULT_REPORT_PATH"]
