"""Offline load/retrieval contracts for curated official carbon methodology evidence.

The production parser, chunker, loader, memory-store fallback and hybrid retriever
run here. Embeddings are a deterministic test double; no model download, external
API, user data or persistent vector database is touched. Semantic model quality
is intentionally outside this test's scope.
"""

from pathlib import Path
import shutil
from urllib.parse import urlparse

import numpy as np
import pytest

from rag.rag_engine import RAGConfig, RAGEngine
from rag.vector_store import ChromaStore


ROOT = Path(__file__).resolve().parents[1]
DOCUMENTS = {
    "basic/carbon_footprint_standard.md": "carbon_footprint_standard",
    "evidence/2023_china_electricity_emission_factors.md": "china_electricity_emission_factors_2023",
    "evidence/2024_china_electricity_lifecycle_factors.md": "china_electricity_lifecycle_factors_2024",
    "evidence/2024_jingjinji_low_carbon_travel_methodology.md": "jingjinji_low_carbon_travel_2024",
    "evidence/2025_guangzhou_residential_electricity_methodology.md": "guangzhou_residential_electricity_2025",
    "evidence/2025_shenzhen_residential_electricity_methodology.md": "shenzhen_residential_electricity_2025",
    "evidence/2026_national_emission_factor_database_v2.md": "national_emission_factor_database_v2_2026",
    "evidence/2018_beijing_transport_reference.md": "beijing_transport_reference_2018",
}
PROJECT_DOCUMENTS = {
    "evidence/household_carbon_estimation.md": "household_carbon_estimation",
}


@pytest.fixture(scope="module")
def evidence_engine(tmp_path_factory):
    import rag.rag_engine as module

    class OfflineEmbedder:
        dimension = 32

        def encode(self, texts):
            if isinstance(texts, str):
                return np.ones(32, dtype="float32")
            return np.ones((len(texts), 32), dtype="float32")

    # Reuse the application's actual in-memory fallback, without running a
    # Chroma constructor that might open a real persistent database.
    store = ChromaStore.__new__(ChromaStore)
    store._client = None
    store._is_persistent = False
    store._inmemory_docs = {}
    store._inmemory_embeddings = []
    base = tmp_path_factory.mktemp("official-carbon-kb")
    for relative in {**DOCUMENTS, **PROJECT_DOCUMENTS}:
        destination = base / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / "knowledge_base" / relative, destination)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(module, "create_embedder", lambda **kwargs: OfflineEmbedder())
        patch.setattr(module, "create_vector_store", lambda **kwargs: store)
        engine = RAGEngine(RAGConfig(rerank_enabled=False, min_similarity=0.0))
        assert engine.initialize(str(base))
    return engine


def test_evidence_documents_load_with_traceable_scalar_metadata(evidence_engine):
    chunks = evidence_engine._bm25_documents
    assert {item["metadata"]["slug"] for item in chunks} == set(DOCUMENTS.values()) | set(PROJECT_DOCUMENTS.values())
    assert evidence_engine._vector_store.count() == len(chunks)
    assert len({item["metadata"]["source_path"] for item in chunks}) == len(DOCUMENTS) + len(PROJECT_DOCUMENTS)
    for item in chunks:
        meta = item["metadata"]
        assert meta["source_url"].startswith("https://")
        assert urlparse(meta["source_url"]).hostname.endswith("gov.cn")
        assert meta["publisher"] and meta["published_at"] and meta["retrieved_at"]
        assert len(meta["content_hash"]) == 64
        assert meta["category"] in {"basic", "evidence"}
        if meta["slug"] in PROJECT_DOCUMENTS.values():
            assert meta["authority_tier"] == "C"
            assert meta["evidence_status"] == "project_scenario"
            assert "本项目" in meta["publisher"]
        else:
            assert meta["authority_tier"] == "A"
        # YAML dates/lists must remain compatible with Chroma scalar metadata.
        assert all(isinstance(value, (str, int, float, bool)) for value in meta.values())
        assert not item["content"].startswith("---")


@pytest.mark.parametrize("query, expected", [
    ("碳足迹 核证减排量 行为积分 个人量化", "carbon_footprint_standard"),
    ("2023 电力 二氧化碳 0.5306", "china_electricity_emission_factors_2023"),
    ("2024 电力 生命周期 0.5777", "china_electricity_lifecycle_factors_2024"),
    ("京津冀 DB11 3043 综合出行情景 基线 去重", "jingjinji_low_carbon_travel_2024"),
    ("广州 居民节电 温度修正 引导系数 0.3", "guangzhou_residential_electricity_2025"),
    ("深圳 居民低碳用电 常住人数 先进性系数 60%", "shenzhen_residential_electricity_2025"),
    ("国家温室气体排放因子数据库 第二版 上线", "national_emission_factor_database_v2_2026"),
    ("2018 北京 历史 公交0.054 高碳0.25", "beijing_transport_reference_2018"),
    ("月电费 粗估 淋浴物理情景 4.186 假设", "household_carbon_estimation"),
])
def test_official_topics_retrievable_through_real_hybrid_path(evidence_engine, query, expected):
    results = evidence_engine.retrieve(query, top_k=5)
    assert expected in {item.metadata["slug"] for item in results}


def test_historical_factor_and_unknown_expiry_are_not_misrepresented(evidence_engine):
    by_slug = {item["metadata"]["slug"]: item["metadata"] for item in evidence_engine._bm25_documents}
    electricity = by_slug["china_electricity_lifecycle_factors_2024"]
    assert electricity["factor_data_year"] == 2024
    assert electricity["published_at"] == "2025-10-24"
    assert electricity["gas_scope"] == "CO2e"
    assert electricity["evidence_status"] == "verified_historical"
    travel = by_slug["jingjinji_low_carbon_travel_2024"]
    assert travel["published_at"] == "2024-06-28"
    assert travel["valid_from"] == "2024-10-01"
    assert travel["valid_to"] == ""
    assert travel["gas_scope"] == "CO2"
    assert travel["evidence_status"] == "source_linked"
    historical = by_slug["beijing_transport_reference_2018"]
    assert historical["factor_data_year"] == 2018
    assert historical["evidence_status"] == "verified_historical"
    assert by_slug["household_carbon_estimation"]["evidence_status"] == "project_scenario"


def test_unsourced_scores_and_universal_emission_tables_removed_from_basic():
    body = (ROOT / "knowledge_base/basic/carbon_footprint_standard.md").read_text(encoding="utf-8")
    for misleading in ["一次性 0 投入", "中国城市居民 **4000-6000", "低碳先锋(< 3 吨/年)",
                       "私家车 1.5kg/km", "1 升汽油 ≈ 2.3-2.7 kg CO2e"]:
        assert misleading not in body
    assert "不能直接映射成年排放吨数" in body
    assert "不会自动成为核证碳资产" in body
