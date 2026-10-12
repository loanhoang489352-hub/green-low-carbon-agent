"""Regression contracts for source freshness, article extraction and changed-source indexing."""
from __future__ import annotations

import json
from pathlib import Path
import sys
from unittest.mock import Mock

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from knowledge.source_content import discover_articles, extract_publication_date
from knowledge.updater import KnowledgeUpdater, UpdateSource
from policy.updater import PolicyUpdater
from rag.rag_engine import RAGConfig, RAGEngine
from rag.retriever import BM25Retriever, HybridRetriever
from rag.vector_store import ChromaStore


def article(text="绿色低碳行动和可再生能源应用的真实内容。", date="2026-10-08", body=True):
    meta = f'<meta name="publishdate" content="{date}">' if date else ""
    html = f'<html><head><title>绿色低碳行动</title>{meta}</head><div id="detail"><p>{text * 20}</p></div></html>'
    return html.replace('<div id="detail">', '<body><div id="detail">').replace('</div>', '</div></body>') if body else html


@pytest.mark.parametrize("html, expected", [
    ('<meta name="ArticleDate" content="2026-10-08">', "2026-10-08"),
    ('<meta property="article:published_time" content="2026-10-08T09:00:00Z">', "2026-10-08"),
    ('<meta content="2026-10-08" name="PubDate">', "2026-10-08"),
    ('<p>发布日期：2026年10月8日</p>', "2026-10-08"),
    ('<p>2030年达峰目标，2024年出台的政策于2026年实施</p>', None),
    ('<meta name="last-modified" content="2026-10-08">', None),
    ('<meta name="publishdate" content="2036-10-08">', None),
])
def test_publication_dates_require_source_evidence(html, expected):
    assert extract_publication_date(html) == expected


def test_list_discovery_filters_navigation_and_external_urls():
    html = """<a href="index.html">低碳绿色栏目首页</a>
    <li><a href="/20261008/a/c.html">新能源车绿色出行通知</a><span>2026-10-08</span></li>
    <a href="https://other.invalid/c.html">新能源车绿色出行通知</a>
    <a href="/20261009/b/c.html">绿色品牌邀您参与展会</a>"""
    articles = discover_articles(html, {"url": "https://www.news.cn/energy/"})
    assert len(articles) == 1
    assert articles[0]["url"] == "https://www.news.cn/20261008/a/c.html"
    assert articles[0]["publish_date"] == "2026-10-08"


def test_url_date_orders_discovery_but_is_not_publication_evidence():
    html = '<a href="/20261008/a/c.html">新能源车绿色出行通知</a>'
    assert discover_articles(html, {"url": "https://www.news.cn/energy/"})[0]["publish_date"] is None


def test_policy_sync_uses_article_dates_and_updates_same_url(tmp_path, monkeypatch):
    updater = PolicyUpdater(tmp_path / "policies.db", tmp_path / "kb" / "policy")
    source = {"name": "真实来源fixture", "url": "https://www.news.cn/energy/a.html", "kind": "news"}
    assert updater._ingest_article(article(body=False), source) == (1, None)
    first = updater.get_latest_policies()[0]
    assert first["publish_date"] == "2026-10-08"
    assert first["fetched_at"] and first["article_type"] == "news"
    assert first["source_url"] == source["url"]
    assert updater._ingest_article(article(body=False), source) == (0, None)
    assert updater._ingest_article(article("修订后节能设备可再生能源信息。", "2026-10-09", body=False), source) == (1, None)
    updated = updater.get_latest_policies()
    assert len(updated) == 1 and updated[0]["id"] == first["id"]
    assert updated[0]["publish_date"] == "2026-10-09"
    assert "修订后" in updated[0]["summary"]
    assert len(list((tmp_path / "kb" / "policy" / "_versions").rglob("*.json"))) == 2


def test_unknown_publication_is_kept_unknown_and_image_only_article_rejected(tmp_path):
    updater = PolicyUpdater(tmp_path / "p.db", tmp_path / "kb")
    source = {"name": "fixture", "url": "https://www.news.cn/a.html", "kind": "news"}
    assert updater._ingest_article(article(date=None), source) == (1, None)
    assert updater.get_latest_policies()[0]["publish_date"] is None
    assert updater._ingest_article('<div id="detail"><img src="figure.jpg"></div><nav>' + "无关导航内容" * 50 + '</nav>', {**source, "url": "https://www.news.cn/b.html"})[0] == 0


def test_policy_failed_and_partial_runs_are_observable(tmp_path, monkeypatch):
    updater = PolicyUpdater(tmp_path / "p.db", tmp_path / "kb")
    updater.POLICY_SOURCES = [{"name": "fixture", "url": "https://www.news.cn/energy/", "sync_enabled": True, "kind": "news"}]
    monkeypatch.setattr(updater, "_fetch_and_ingest", lambda source: (0, "TLS失败fixture"))
    report = updater.check_updates(force=True)
    assert report["status"] == "partial"
    freshness = updater.get_freshness()
    assert freshness["last_attempt"] and freshness["last_success"] is None
    assert freshness["stale"] is True and "TLS失败fixture" in freshness["last_error"]
    assert freshness["sources"][0]["last_error"] == "TLS失败fixture"


def test_knowledge_initial_ingest_and_interval_and_hash_commit(tmp_path, monkeypatch):
    import config_loader
    monkeypatch.setattr(config_loader, "get_sources_config", lambda: {"knowledge_sources": []})
    updater = KnowledgeUpdater(str(tmp_path))
    source = UpdateSource("fixture", "https://www.ipcc.ch/a", "basic", check_interval_hours=720)
    updater.sources = [source]
    monkeypatch.setattr(updater, "_fetch_html", lambda url: (article(), None, "text/html"))
    updates = updater.check_updates()
    assert updates[0].has_update is True and source.last_hash is None
    assert updater.process_updates(updates) == 1
    assert source.last_hash and updater.check_updates() == []
    assert updater.check_updates(force=True)[0].has_update is False
    assert len(list((tmp_path / "synced" / "basic").glob("*.md"))) == 1


def test_knowledge_failed_save_does_not_advance_hash(tmp_path, monkeypatch):
    import config_loader
    monkeypatch.setattr(config_loader, "get_sources_config", lambda: {"knowledge_sources": []})
    updater = KnowledgeUpdater(str(tmp_path))
    source = UpdateSource("fixture", "https://www.ipcc.ch/a", "basic")
    updater.sources = [source]
    monkeypatch.setattr(updater, "_fetch_html", lambda url: (article(), None, "text/html"))
    monkeypatch.setattr(updater, "_save_new_document", lambda *args: None)
    assert updater.process_updates(updater.check_updates()) == 0
    assert source.last_hash is None


def fake_engine():
    class Embedder:
        _dimension = 32
        def __init__(self):
            self.calls = 0
        def encode(self, texts):
            self.calls += 1
            if isinstance(texts, str):
                return np.ones(32, dtype="float32")
            return np.ones((len(texts), 32), dtype="float32")
    store = ChromaStore.__new__(ChromaStore)
    store._client = None
    store._inmemory_docs = {}
    store._inmemory_embeddings = []
    engine = RAGEngine(RAGConfig(rerank_enabled=False))
    engine._vector_store = store
    engine._embedder = Embedder()
    engine._retriever = HybridRetriever(store, engine._embedder)
    engine._initialized = True
    return engine


def test_incremental_replacement_removes_old_trailing_chunks_in_both_indexes(tmp_path):
    engine = fake_engine()
    file = tmp_path / "energy.md"
    file.write_text("# 节能\n" + "空调待机耗电。" * 1000, encoding="utf-8")
    initial = engine.upsert_documents([str(file)], str(tmp_path))
    assert initial > 1
    file.write_text("# 出行\n地铁骑行低碳出行。", encoding="utf-8")
    assert engine.upsert_documents([str(file)], str(tmp_path)) == 1
    assert engine._vector_store.count() == len(engine._bm25_documents) == 1
    assert "空调" not in engine._bm25_documents[0]["content"]
    assert engine._retriever.bm25_retriever.retrieve("地铁")
    assert engine._retriever.bm25_retriever.retrieve("空调") == []
    calls = engine._embedder.calls
    assert engine.upsert_documents([str(file)], str(tmp_path)) == 0
    assert engine._embedder.calls == calls
    assert engine.get_stats()["unique_chunk_count"] == 1


def test_source_path_disambiguates_identical_filenames(tmp_path):
    engine = fake_engine()
    for folder, text in [("basic", "基础节能常识。"), ("policy", "新的节能政策。")]:
        (tmp_path / folder).mkdir()
        file = tmp_path / folder / "energy.md"
        file.write_text(text, encoding="utf-8")
        engine.upsert_documents([str(file)], str(tmp_path))
    assert engine._vector_store.count() == 2
    assert engine.get_stats()["document_file_count"] == 2


def test_keyword_index_rebuild_does_not_accumulate_document_frequencies():
    docs = [{"id": "1", "content": "地铁能够减少碳排放", "metadata": {}}]
    bm = BM25Retriever(docs)
    score = bm.retrieve("地铁")[0].score
    bm.add_documents([])
    assert bm.retrieve("地铁")[0].score == score


def test_fallback_chunking_bounds_very_long_paragraphs_and_overlaps_previous():
    engine = RAGEngine()
    content = "0123456789" * 400
    chunks = engine._chunk_document_fallback(content, {"source": "one.md"}, 1200, 150)
    assert all(len(c["content"]) <= 1200 for c in chunks)
    assert chunks[0]["content"][-150:] == chunks[1]["content"][:150]


def test_exact_hybrid_candidate_limits_and_final_topk():
    engine = fake_engine()
    store = engine._vector_store
    store.search = Mock(return_value=[])
    bm = engine._retriever.bm25_retriever
    bm.retrieve = Mock(return_value=[])
    assert engine.retrieve("低碳", top_k=5) == []
    assert store.search.call_args.kwargs["top_k"] == 40
    assert bm.retrieve.call_args.kwargs["top_k"] == 20
    pipeline = engine.get_stats()["retrieval_pipeline"]
    assert pipeline["default_rerank_candidates"] == 20
    assert pipeline["default_final_top_k"] == 5
    assert engine.get_stats()["last_retrieval"]["rerank_applied"] is False


def test_yaml_metadata_preserves_dates_without_quote_characters():
    meta = RAGEngine()._parse_metadata("---\npublished_at: '2026-10-08'\ntitle: '碳: 低碳'\nvalid_to:\n---\n真实正文")
    assert meta["published_at"] == "2026-10-08" and meta["title"] == "碳: 低碳"
    assert meta["valid_to"] == ""


def test_failed_vector_upsert_preserves_old_source(tmp_path, monkeypatch):
    engine = fake_engine()
    file = tmp_path / "one.md"
    file.write_text("# 原有节能内容\n使用节能灯。", encoding="utf-8")
    engine.upsert_documents([str(file)], str(tmp_path))
    file.write_text("# 新内容\n新设备节能。", encoding="utf-8")
    def fail(*args):
        raise RuntimeError("vector unavailable fixture")
    monkeypatch.setattr(engine._vector_store, "upsert", fail)
    with pytest.raises(RuntimeError):
        engine.upsert_documents([str(file)], str(tmp_path))
    assert engine._vector_store.count() == 1
    assert "原有节能" in engine._bm25_documents[0]["content"]


def test_startup_reconciliation_uses_persisted_vectors_instead_of_current_bm25(tmp_path):
    engine = fake_engine()
    file = tmp_path / "one.md"
    file.write_text("# 节能\n原有空调节能措施。", encoding="utf-8")
    engine.upsert_documents([str(file)], str(tmp_path))
    file.write_text("# 出行\n最新地铁绿色出行措施。", encoding="utf-8")
    engine._populate_bm25_only(tmp_path)
    assert "最新地铁" in engine._bm25_documents[0]["content"]
    assert engine.upsert_documents([str(file)], str(tmp_path)) == 1
    assert "最新地铁" in next(iter(engine._vector_store._inmemory_docs.values())).content


def test_metadata_only_change_reuses_stored_embedding(tmp_path):
    engine = fake_engine()
    file = tmp_path / "one.md"
    file.write_text("---\npublished_at: '2026-10-08'\n---\n# 出行\n地铁低碳出行。", encoding="utf-8")
    engine.upsert_documents([str(file)], str(tmp_path))
    calls = engine._embedder.calls
    file.write_text("---\npublished_at: '2026-10-09'\n---\n# 出行\n地铁低碳出行。", encoding="utf-8")
    assert engine.upsert_documents([str(file)], str(tmp_path)) == 1
    assert engine._embedder.calls == calls
    assert next(iter(engine._vector_store._inmemory_docs.values())).metadata["published_at"] == "2026-10-09"


def test_subscriber_incrementally_replaces_local_paths(tmp_path, monkeypatch):
    import rag.rag_subscriber as subscriber
    import rag.rag_engine as engine_module
    engine = Mock(is_enabled=True)
    engine.upsert_documents.return_value = 3
    monkeypatch.setattr(engine_module, "get_rag_engine", lambda: engine)
    subscriber._pending_paths.clear()
    subscriber._pending_paths.add(str(tmp_path / "changed.md"))
    subscriber._pending_rebuild = False
    subscriber._pending_full_rebuild = False
    subscriber._rebuild_worker()
    engine.upsert_documents.assert_called_once()
    engine.rebuild_index.assert_not_called()


def test_scheduler_registers_daily_and_weekly_in_shanghai(monkeypatch):
    import scheduler
    monkeypatch.setattr(scheduler, "_async_rag_rebuild_on_startup", lambda: None)
    import user_profile.obsidian_export
    monkeypatch.setattr(user_profile.obsidian_export, "sync_configured_wiki", lambda: None)
    scheduler.reset_scheduler()
    sched = scheduler.start_scheduler()
    try:
        daily = sched.get_job("daily_kb_update")
        weekly = sched.get_job("weekly_kb_refresh")
        assert str(daily.trigger.timezone) == str(weekly.trigger.timezone) == "Asia/Shanghai"
        assert "hour='2'" in str(daily.trigger) and "hour='4'" in str(weekly.trigger)
        assert "day_of_week='sun'" in str(weekly.trigger)
    finally:
        scheduler.stop_scheduler()
