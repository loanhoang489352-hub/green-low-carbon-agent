"""2026-10 内测:联网最新资讯(Tavily)—— 工具契约 + 时效性触发 + 降级不编造。

覆盖:
  1. 无 key → 结构化空结果 + degraded 标记,不抛异常
  2. 有 key → 解析出 title/url/published_date,丢弃没有原文链接的条目
  3. 网络失败 → success=False + error,不抛
  4. 触发条件:时效性问句 / 本地召回为空或陈旧 → 联网;闲聊则跳过
  5. 无 key 时 rag_context 里明说"未启用",不让用户误以为是最新的
  6. core 注入的引用规则要求带 URL 与发布日期
"""
import json
import sys
from pathlib import Path

project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root / "src"))

import pytest

from agent.tools.extended import LiveSearchTool


class _FakeResponse:
    def __init__(self, payload):
        self._payload = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _patch_urlopen(monkeypatch, handler):
    import urllib.request
    monkeypatch.setattr(urllib.request, "urlopen", handler)


# ===== 1/2/3. 工具本身 =====

def test_without_key_degrades_without_throwing(monkeypatch):
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    result = LiveSearchTool().execute(query="最近有什么低碳新政策")
    assert result.success is False
    assert result.data["degraded"] is True
    assert result.data["results"] == []
    assert "TAVILY_API_KEY" in (result.error or "")


def test_parses_results_and_drops_items_without_url(monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-test")
    payload = {
        "results": [
            {"title": "新政策 A", "url": "https://example.com/a", "content": "正文 A",
             "published_date": "2026-09-01", "score": 0.9},
            {"title": "没有链接的条目", "url": "", "content": "不该出现"},
            {"title": "动态 B", "url": "https://example.com/b", "content": "正文 B"},
        ]
    }
    _patch_urlopen(monkeypatch, lambda request, **kw: _FakeResponse(payload))
    result = LiveSearchTool().execute(query="最新动态", max_results=5)
    assert result.success is True
    urls = [r["url"] for r in result.data["results"]]
    assert urls == ["https://example.com/a", "https://example.com/b"]
    assert result.data["results"][0]["published_date"] == "2026-09-01"
    assert result.data["provider"] == "tavily"


def test_network_failure_is_structured_not_raised(monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-test")

    def boom(request, **kw):
        raise OSError("connection reset")

    _patch_urlopen(monkeypatch, boom)
    result = LiveSearchTool().execute(query="最新政策")
    assert result.success is False
    assert result.data["degraded"] is True
    assert result.data["results"] == []


def test_empty_query_rejected():
    result = LiveSearchTool().execute(query="   ")
    assert result.success is False


def test_risk_is_high_because_it_leaves_the_host():
    assert LiveSearchTool.risk == "high"


# ===== 4/5/6. core 的触发与注入 =====

def _bare_agent():
    """只挂测试需要的方法,不初始化整个 GreenAgent(避免拉 DB/LLM)。"""
    from agent.core import GreenAgent

    agent = GreenAgent.__new__(GreenAgent)
    return agent


class _Trace:
    """最小 Trace 替身:只记步骤名。"""

    def __init__(self):
        self.steps = []

    def start(self, step, label, detail=None):
        self.steps.append(step)
        return len(self.steps) - 1

    def finish(self, index, detail=None, status="done"):
        pass

    def add(self, step, label, detail=None, status="done"):
        self.steps.append(step)
        return len(self.steps) - 1


class _Intent:
    def __init__(self, name):
        self.intent = name


class _Hit:
    def __init__(self, published_at=None):
        self.metadata = {"published_at": published_at} if published_at else {}


@pytest.mark.parametrize("message", [
    "最近有什么新的绿色低碳政策",
    "有没有新动态",
    "2026 年碳中和进展",
])
def test_time_sensitive_questions_trigger(message):
    assert _bare_agent()._looks_time_sensitive(message) is True


def test_plain_question_with_fresh_local_kb_does_not_trigger(monkeypatch):
    """本地刚更新过、问的又不是时效 → 不花配额。"""
    from datetime import datetime
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-test")
    agent = _bare_agent()
    fresh = datetime.now().strftime("%Y-%m-%d")
    assert agent._live_search_section("垃圾怎么分类", [_Hit(fresh)], _Intent("KNOWLEDGE_QUERY"), _Trace()) == ""


def test_stale_local_kb_triggers_even_without_time_words(monkeypatch):
    """本地存档是 2024 年的 → 即使用户没提"最近",也该联网兜底。"""
    called = {}

    def fake_execute(self, **kwargs):
        called["query"] = kwargs.get("query")
        from agent.tools.base import ToolResult
        return ToolResult(success=True, data={"results": [
            {"title": "2026 新政策", "url": "https://example.com/new",
             "content": "内容", "published_date": "2026-08-01", "score": 0.8}]})

    monkeypatch.setenv("TAVILY_API_KEY", "tvly-test")
    monkeypatch.setattr(LiveSearchTool, "execute", fake_execute)
    section = _bare_agent()._live_search_section(
        "碳交易是怎么运作的", [_Hit("2024-03-01")], _Intent("KNOWLEDGE_QUERY"), _Trace())
    assert called["query"] == "碳交易是怎么运作的"
    assert "https://example.com/new" in section
    assert "2026-08-01" in section
    assert "原文" in section


def test_chitchat_intent_never_triggers(monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-test")
    assert _bare_agent()._live_search_section(
        "最近怎么样", [], _Intent("GREETING"), _Trace()) == ""


def test_missing_key_says_so_instead_of_pretending_fresh(monkeypatch):
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    section = _bare_agent()._live_search_section(
        "最近有什么新政策", [], _Intent("KNOWLEDGE_QUERY"), _Trace())
    assert "TAVILY_API_KEY" in section
    assert "可能不是最新" in section


def test_kill_switch_disables_live_search(monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-test")
    monkeypatch.setenv("LIVE_SEARCH_ENABLED", "false")
    assert _bare_agent()._live_search_section(
        "最新政策", [], _Intent("KNOWLEDGE_QUERY"), _Trace()) == ""


def test_loose_date_parsing():
    agent = _bare_agent()
    assert agent._parse_loose_date("2026-09-01") is not None
    assert agent._parse_loose_date("2026年9月1日") is not None
    assert agent._parse_loose_date("2026-09") is not None
    assert agent._parse_loose_date("去年") is None
    assert agent._parse_loose_date(None) is None
