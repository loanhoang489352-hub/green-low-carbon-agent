"""
失败点挖掘器 — 从「对话记录 + 用户反馈 + 审计/错误日志」里挖失败信号。

这是「每 5 小时自主改进闭环」的**数据采集层**:只读、确定性、幂等、不修改任何业务数据。
产物是一份结构化 JSON 报告(默认 `data/logs/failure_report.json`),供 Claude 定时审阅、
复现、补测例、修复。

信号来源:
  - short_term.db  conversations / conversation_meta   最近对话
  - feedback.db    message_feedback                     点踩 / 评论
  - accounts.db    audit_log                            5xx / error 审计
  - data/logs/error.log                                 服务端异常堆栈(尾部)

挖掘出的每一条 finding 都带 `suggested_test`,是可落地的测例建议。
"""
from __future__ import annotations

import json
import logging
import re
import sqlite3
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

# 用户消息中的挫败/失败信号词
_FRUSTRATION_MARKERS = (
    "不行", "没用", "不对", "还是不行", "为什么", "没反应", "点不了", "打不开",
    "报错", "失败", "错误", "没用上", "没生效", "没拿到", "拿不到", "显示不了",
    "看不到", "没有绿色", "没有低碳", "没体现", "不低碳", "不绿色",
)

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
        logger.debug("failure_miner read %s skipped: %s", Path(db_path).name, e)
        return []


def _mask(text: str, limit: int = 240) -> str:
    """PII 脱敏 + 截断,避免把用户原文完整写进报告。"""
    if not text:
        return ""
    try:
        from utils.pii import mask_pii
        text = mask_pii(text)
    except Exception:  # noqa: BLE001
        pass
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit] + ("…" if len(text) > limit else "")


def _read_recent_conversations(hours: int) -> List[Dict[str, Any]]:
    """拉最近 N 小时有活动的会话(含消息列表)。"""
    cutoff = _cutoff(hours)
    rows = _safe_sqlite_query(
        SHORT_TERM_DB,
        """
        SELECT m.conversation_id, m.user_id, m.last_activity, c.payload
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
        out.append({
            "conversation_id": r["conversation_id"],
            "user_id": r["user_id"],
            "last_activity": r["last_activity"],
            "messages": payload,
        })
    return out


def _read_recent_feedback(hours: int) -> List[Dict[str, Any]]:
    """拉最近 N 小时的点踩/评论反馈。"""
    cutoff = _cutoff(hours)
    rows = _safe_sqlite_query(
        FEEDBACK_DB,
        """
        SELECT id, message_id, user_id, conversation_id, feedback_type, reason, comment, created_at
        FROM message_feedback
        WHERE created_at >= ? AND feedback_type IN ('dislike', 'comment')
        ORDER BY created_at DESC
        """,
        (cutoff,),
    )
    return [dict(r) for r in rows]


def _read_recent_server_errors(hours: int) -> List[Dict[str, Any]]:
    """拉最近 N 小时的 5xx 审计记录 + error.log 尾部。"""
    cutoff = _cutoff(hours)
    rows = _safe_sqlite_query(
        ACCOUNTS_DB,
        """
        SELECT id, user_id, action, target, status_code, detail, created_at
        FROM audit_log
        WHERE created_at >= ? AND (status_code >= 500 OR lower(action) LIKE '%error%')
        ORDER BY created_at DESC
        """,
        (cutoff,),
    )
    errors = [dict(r) for r in rows]

    # error.log 尾部(最多 40 行,去 PII)
    log_tail: List[str] = []
    try:
        err_log = Path(LOG_DIR) / "error.log"
        if err_log.exists():
            lines = err_log.read_text(encoding="utf-8", errors="ignore").splitlines()[-40:]
            log_tail = [_mask(ln, limit=200) for ln in lines if ln.strip()]
    except Exception:  # noqa: BLE001
        pass

    return {"audit": errors, "error_log_tail": log_tail}


def _flag_findings(
    conversations: List[Dict],
    feedback: List[Dict],
    server_errors: Dict,
) -> List[Dict[str, Any]]:
    findings: List[Dict[str, Any]] = []
    seen: set = set()

    def add(ftype: str, severity: str, conv_id: str, user_id: Optional[str],
            evidence: str, suggested_test: str) -> None:
        key = (ftype, conv_id or "global", evidence[:60])
        if key in seen:
            return
        seen.add(key)
        findings.append({
            "type": ftype,
            "severity": severity,
            "user_id": user_id,
            "conversation_id": conv_id,
            "evidence": _mask(evidence),
            "suggested_test": suggested_test,
        })

    # 1) 显式点踩
    for fb in feedback:
        reason = (fb.get("reason") or "") + " " + (fb.get("comment") or "")
        add(
            "negative_feedback",
            "high",
            fb.get("conversation_id"),
            fb.get("user_id"),
            reason.strip() or f"feedback_id={fb.get('id')}",
            f"复现点踩场景:断言该回复不被 {fb.get('feedback_type')} 理由再次触发",
        )

    # 2) 服务端 5xx / error 审计
    for err in server_errors.get("audit", []):
        add(
            "server_error",
            "high",
            None,
            err.get("user_id"),
            f"{err.get('action')} -> {err.get('status_code')} {err.get('detail') or ''}",
            f"对 action={err.get('action')} 增加边界/异常输入测例,断言不 5xx",
        )

    # 3) 逐会话:挫败信号 / 兜底降级 / 低碳未量化
    for conv in conversations:
        conv_id = conv["conversation_id"]
        user_id = conv["user_id"]
        msgs = [m for m in conv["messages"] if isinstance(m, dict)]
        for i, m in enumerate(msgs):
            role = m.get("role")
            content = str(m.get("content") or "")
            if role != "user":
                continue
            # 挫败信号
            for marker in _FRUSTRATION_MARKERS:
                if marker in content:
                    add("user_frustration", "medium", conv_id, user_id, content,
                        f"用户消息含 '{marker}':补测该意图/边界,断言不再触发挫败")
                    break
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
                    add(
                        "unquantified_carbon",
                        "high",
                        conv_id,
                        user_id,
                        assistant_reply,
                        "低碳诉求必须返回可追溯碳排量或明确「未量化」声明;补量化测例",
                    )
            # 助手兜底降级
            if any(marker in content for marker in _FALLBACK_MARKERS) and role == "assistant":
                add("assistant_fallback", "medium", conv_id, user_id, content,
                    "助手出现降级/兜底文案:补测该路径为何未闭环")

    return findings


def mine_failures(hours: int = 5, limit: int = 200) -> Dict[str, Any]:
    """主入口:拉取 + 挖掘 → 结构化报告。"""
    conversations = _read_recent_conversations(hours)
    feedback = _read_recent_feedback(hours)
    server_errors = _read_recent_server_errors(hours)
    findings = _flag_findings(conversations, feedback, server_errors)

    report = {
        "generated_at": _iso_now(),
        "window_hours": hours,
        "sources": {
            "conversations": len(conversations),
            "feedback": len(feedback),
            "server_errors": len(server_errors.get("audit", [])),
            "error_log_tail_lines": len(server_errors.get("error_log_tail", [])),
        },
        "findings_count": len(findings),
        "findings": findings[:limit],
        "error_log_tail": server_errors.get("error_log_tail", [])[-20:],
    }
    return report


def write_report(report: Dict[str, Any], path: Optional[Path] = None) -> Path:
    """把报告落盘为 JSON(幂等覆盖)。"""
    dest = Path(path) if path else DEFAULT_REPORT_PATH
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".tmp")
    tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(dest)
    return dest


def run_and_write(hours: int = 5) -> Dict[str, Any]:
    """采集 + 落盘,返回报告(供调度器直接调用)。"""
    report = mine_failures(hours=hours)
    try:
        write_report(report)
        logger.info("failure_miner: %d findings -> %s", report["findings_count"], DEFAULT_REPORT_PATH)
    except Exception as e:  # noqa: BLE001
        logger.warning("failure_miner write_report failed: %s", e)
    return report


__all__ = ["mine_failures", "write_report", "run_and_write", "DEFAULT_REPORT_PATH"]
