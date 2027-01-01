"""失败挖掘器仅输出固定信号，并把落盘失败显式交给调度器。"""

import json
import logging
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from observability import failure_miner as miner  # noqa: E402


def test_assistant_fallback_is_detected_without_flagging_normal_user_message():
    findings = miner._flag_findings(
        [{"messages": [
            {"role": "user", "content": "请规划明天的出行"},
            {"role": "assistant", "content": "路线服务暂不可用，请稍后再试"},
        ]}],
        [],
        {"audit": []},
    )
    assert findings == [{
        "type": "assistant_fallback",
        "severity": "medium",
        "summary": "助手返回了降级或暂不可用提示",
        "count": 1,
    }]


@pytest.mark.parametrize(("user_text", "expected_medium", "expected_low"), [
    ("为什么需要提供出发时间？", 0, 0),
    ("为什么要确认第一站？", 0, 0),
    ("路线打不开", 1, 0),
    ("为什么路线打不开？", 1, 0),
    ("路线服务失败", 1, 0),
    ("为什么还没确认第一站就跳到第二站？", 1, 0),
    ("为什么直接给出行程，没有先问我？", 1, 0),
    ("为什么家庭节能方案没有报告？", 1, 0),
    ("为什么未生成报告？", 1, 0),
    ("为什么报告需要这么多数据？", 0, 1),
    ("为什么未来报告怎么写？", 0, 1),
])
def test_frustration_signal_levels_require_failure_semantics(user_text, expected_medium, expected_low):
    findings = miner._flag_findings(
        [{"messages": [
            {"role": "user", "content": user_text},
            {"role": "assistant", "content": "我来说明。"},
        ]}], [], {"audit": []})
    medium = sum(item["count"] for item in findings if item["type"] == "user_frustration")
    low = sum(item["count"] for item in findings if item["type"] == "why_behavior_review")
    assert (medium, low) == (expected_medium, expected_low)


@pytest.mark.parametrize(("user_text", "reply", "expected"), [
    ("想做低碳出行，怎么安排？", "请告诉我出发地、目的地和距离，我再核对路线。", 0),
    ("从海淀到朝阳，碳排多少？", "请告诉我距离，我再估算。", 1),
    ("想做低碳出行", "建议选择地铁；请告诉我距离，我可以再细化。", 1),
    ("想做低碳出行", "步行预计减少 2 kg 碳排。", 0),
    ("想做低碳出行", "缺少路线，暂不量化碳排。", 0),
    ("北京到上海低碳怎么走", "请告诉我距离，我再估算。", 1),
    ("低碳出行可以减少多少二氧化碳", "请告诉我距离，我再估算。", 1),
    ("想做低碳出行", "地铁比开车更环保，请告诉我距离。", 1),
    ("北京去上海低碳怎么走", "请告诉我距离，我再估算。", 1),
    ("低碳出行能减少几公斤二氧化碳", "请告诉我距离，我再估算。", 1),
    ("想做低碳出行", "步行或地铁更适合短途，请告诉我距离。", 1),
])
def test_carbon_signal_excludes_only_input_clarification(user_text, reply, expected):
    findings = miner._flag_findings(
        [{"messages": [{"role": "user", "content": user_text},
                       {"role": "assistant", "content": reply}]}], [], {"audit": []})
    assert sum(item["count"] for item in findings if item["type"] == "unquantified_carbon") == expected
    if expected == 0 and not (miner._CARBON_QUANTIFIED_RE.search(reply) or
                              any(marker in reply for marker in miner._CARBON_DISCLAIMER_MARKERS)):
        assert sum(item["count"] for item in findings
                   if item["type"] == "carbon_intake_clarification") == 1


def test_report_and_cli_payload_never_contain_identity_prose_or_error_log(monkeypatch, tmp_path):
    secret = "敏感哨兵-海淀区-13800001234-sk-demo"
    monkeypatch.setattr(miner, "_read_recent_conversations", lambda _hours: [{
        "conversation_id": "private-conversation",
        "user_id": "private-user",
        "messages": [
            {"role": "user", "content": "为什么绿色低碳出行失败 " + secret},
            {"role": "assistant", "content": "服务暂时不可用 " + secret},
        ],
    }])
    monkeypatch.setattr(miner, "_read_recent_feedback", lambda _hours: [{
        "feedback_type": "dislike", "comment": secret, "user_id": "private-user",
    }])
    monkeypatch.setattr(miner, "_read_recent_server_errors", lambda _hours: {
        "audit": [{"status_code": 500, "detail": secret}],
        "error_log_tail": [secret],
    })

    # Even a broken PII masker cannot cause raw text to be persisted: the report
    # has no free-text field and never needs the masker.
    from utils import pii
    monkeypatch.setattr(pii, "mask_pii", lambda _text: (_ for _ in ()).throw(RuntimeError(secret)))

    report = miner.mine_failures()
    assert {finding["type"] for finding in report["findings"]} == {
        "assistant_fallback", "negative_feedback", "server_error",
        "user_frustration", "unquantified_carbon",
    }
    assert report["findings_count"] == 5
    serialized = json.dumps(report, ensure_ascii=False)
    miner.write_report(report, tmp_path / "report.json")
    persisted = (tmp_path / "report.json").read_text(encoding="utf-8")
    for output in (serialized, persisted):
        assert secret not in output
        assert "private-user" not in output
        assert "private-conversation" not in output
        assert "error_log_tail" not in output
        assert "evidence" not in output
        assert "comment" not in output
        assert "user_id" not in output
        assert "conversation_id" not in output
    assert set(json.loads(persisted)) == {
        "generated_at", "window_hours", "sources", "findings_count", "findings"
    }


def test_write_report_rejects_extra_fields_at_persistence_boundary(tmp_path):
    unsafe_report = {
        "generated_at": "private-user",
        "window_hours": 5,
        "sources": {"conversations": 1, "error_log_tail": ["private-user"]},
        "findings": [{
            "type": "assistant_fallback", "count": 2, "summary": "private-user",
            "evidence": "private-user", "user_id": "private-user",
        }],
        "error_log_tail": ["private-user"],
    }
    dest = miner.write_report(unsafe_report, tmp_path / "report.json")
    text = dest.read_text(encoding="utf-8")
    assert "private-user" not in text
    report = json.loads(text)
    assert report["findings"] == [{
        "type": "assistant_fallback", "severity": "medium",
        "summary": "助手返回了降级或暂不可用提示", "count": 2,
    }]
    assert report["sources"] == {"conversations": 1, "feedback": 0, "server_errors": 0}


def test_sqlite_sources_are_read_without_private_columns_or_error_log(monkeypatch, tmp_path):
    stamp = datetime.now().isoformat()
    conversation_db = tmp_path / "conversations.db"
    feedback_db = tmp_path / "feedback.db"
    accounts_db = tmp_path / "accounts.db"
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    (log_dir / "error.log").write_text("private-stack-tail", encoding="utf-8")
    with sqlite3.connect(conversation_db) as conn:
        conn.execute("CREATE TABLE conversation_meta (conversation_id TEXT, user_id TEXT, last_activity TEXT)")
        conn.execute("CREATE TABLE conversations (conversation_id TEXT, payload TEXT)")
        conn.execute("INSERT INTO conversation_meta VALUES (?,?,?)", ("private-conversation", "private-user", stamp))
        conn.execute("INSERT INTO conversations VALUES (?,?)", ("private-conversation", json.dumps([
            {"role": "user", "content": "出行怎么走"},
            {"role": "assistant", "content": "路线服务暂不可用 private-answer"},
        ], ensure_ascii=False)))
    with sqlite3.connect(feedback_db) as conn:
        conn.execute("CREATE TABLE message_feedback (feedback_type TEXT, reason TEXT, comment TEXT, created_at TEXT)")
        conn.execute("INSERT INTO message_feedback VALUES (?,?,?,?)", ("dislike", "private-reason", "private-comment", stamp))
    with sqlite3.connect(accounts_db) as conn:
        conn.execute("CREATE TABLE audit_log (status_code INTEGER, action TEXT, detail TEXT, created_at TEXT)")
        conn.execute("INSERT INTO audit_log VALUES (?,?,?,?)", (500, "private-action", "private-error", stamp))
    monkeypatch.setattr(miner, "SHORT_TERM_DB", conversation_db)
    monkeypatch.setattr(miner, "FEEDBACK_DB", feedback_db)
    monkeypatch.setattr(miner, "ACCOUNTS_DB", accounts_db)
    monkeypatch.setattr(miner, "LOG_DIR", log_dir)

    report = miner.mine_failures(hours=1)
    assert report["sources"] == {"conversations": 1, "feedback": 1, "server_errors": 1}
    assert report["findings_count"] == 3
    text = json.dumps(report, ensure_ascii=False)
    for private in ("private-conversation", "private-user", "private-answer", "private-reason",
                    "private-comment", "private-action", "private-error", "private-stack-tail"):
        assert private not in text


def test_recent_conversation_excludes_timestamped_old_messages(monkeypatch, tmp_path):
    now = datetime.now()
    old = now - timedelta(hours=2)
    recent = now - timedelta(minutes=10)
    db = tmp_path / "conversations.db"
    messages = [
        {"role": "user", "content": "旧路线打不开", "timestamp": old.isoformat()},
        {"role": "user", "content": "旧按钮没反应", "timestamp": old.astimezone().isoformat()},
        {"role": "user", "content": "旧 UTC 错误", "timestamp": old.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")},
        {"role": "user", "content": "为什么要确认第一站？", "timestamp": recent.isoformat()},
        {"role": "assistant", "content": "用于避免次序错误。", "timestamp": recent.astimezone().isoformat()},
        {"role": "assistant", "content": "近期 UTC 回复。", "timestamp": recent.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")},
        {"role": "user", "content": "近期按钮没反应", "timestamp": recent.isoformat()},
        {"role": "user", "content": "未来路线打不开", "timestamp": (now + timedelta(days=1)).isoformat()},
        {"role": "user", "content": "无时间戳旧格式"},
    ]
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE conversation_meta (conversation_id TEXT, last_activity TEXT)")
        conn.execute("CREATE TABLE conversations (conversation_id TEXT, payload TEXT)")
        conn.execute("INSERT INTO conversation_meta VALUES (?,?)", ("synthetic", now.isoformat()))
        conn.execute("INSERT INTO conversations VALUES (?,?)", ("synthetic", json.dumps(messages, ensure_ascii=False)))
    monkeypatch.setattr(miner, "SHORT_TERM_DB", db)
    rows = miner._read_recent_conversations(hours=1)
    assert len(rows) == 1
    assert [message["content"] for message in rows[0]["messages"]] == [
        "为什么要确认第一站？", "用于避免次序错误。", "近期 UTC 回复。",
        "近期按钮没反应", "无时间戳旧格式",
    ]
    assert sum(item["count"] for item in miner._flag_findings(rows, [], {"audit": []})
               if item["type"] == "user_frustration") == 1


def test_write_failure_propagates_and_scheduler_does_not_log_success(monkeypatch, caplog):
    monkeypatch.setattr(miner, "mine_failures", lambda **_kwargs: {
        "findings_count": 0, "findings": [], "sources": {}, "window_hours": 5,
    })

    def fail_write(_report, _path=None):
        raise OSError("synthetic write failure")

    monkeypatch.setattr(miner, "write_report", fail_write)
    with pytest.raises(OSError, match="synthetic write failure"):
        miner.run_and_write()

    from scheduler import _mine_failures_job
    with caplog.at_level(logging.INFO, logger="scheduler"):
        _mine_failures_job()
    scheduler_messages = [record.getMessage() for record in caplog.records if record.name == "scheduler"]
    assert any("失败点挖掘失败" in message for message in scheduler_messages)
    assert not any("失败点挖掘完成" in message for message in scheduler_messages)
