"""Wave 21 tests: K1 curated_v2 docs, K2 Ontology v2.5, K3 local.green_context Wiki."""
from __future__ import annotations

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


def test_k1_new_curated_docs_and_sources_registry():
    from knowledge.storage_router import classify_document, parse_yaml_frontmatter

    kb_dir = ROOT / "knowledge_base" / "curated_v2"
    new_docs = [
        "ncsc_ghg_factor_db_v2_2026.md",
        "cpcd_lifestyle_product_lca_china.md",
        "water_heating_winter_space_heating_china.md",
        "international_carbon_factors_boundary_guide.md",
    ]
    for name in new_docs:
        p = kb_dir / name
        assert p.is_file(), f"missing {name}"
        body = p.read_text(encoding="utf-8")
        meta, _ = parse_yaml_frontmatter(body)
        assert meta.get("authority_tier") == "A"
        assert meta.get("evidence_status") == "verified_current"
        assert str(meta.get("source_url", "")).startswith("https://")
        dec = classify_document(f"curated_v2/{name}", body)
        assert dec.is_noisy_dump is False

    sources = json.loads((ROOT / "knowledge_base" / "sources.json").read_text(encoding="utf-8"))
    urls = {s["url"] for s in sources.get("sources", [])}
    assert "https://data.ncsc.org.cn/factories/index" in urls
    assert "https://lca.cityghg.com/" in urls


def test_k2_enterprise_ontology_v25_tariffs_weather_and_cpcd():
    from knowledge.enterprise_ontology import (
        CPCD_LIFESTYLE_LCA_CHINA,
        ENTERPRISE_VERSION,
        RESIDENTIAL_TARIFFS_2025,
        build_enterprise_graph,
        summarize_local_green_context,
    )

    assert ENTERPRISE_VERSION == "2.5.0"
    assert len(RESIDENTIAL_TARIFFS_2025) >= 15
    for prov in ("天津", "重庆", "湖北", "陕西", "山东", "湖南", "安徽", "河南", "福建"):
        assert prov in RESIDENTIAL_TARIFFS_2025
    assert "牛肉" in CPCD_LIFESTYLE_LCA_CHINA

    entities, relations = build_enterprise_graph()
    eids = {e.id for e in entities}
    assert "weather:严寒" in eids
    assert "weather:大风" in eids
    assert "device:纯电阻电暖器" in eids

    bj = summarize_local_green_context("beijing")
    assert bj["province"] == "北京"
    assert bj["grid_factor"]["factor_kg_per_kwh"] == 0.5554
    assert bj["tariff"]["tier1_price"] == 0.4883
    assert bj["carbon_platform"] is not None

    wh = summarize_local_green_context("武汉")
    assert wh["province"] == "湖北"
    assert wh["tariff"]["tier1_price"] == 0.558


def test_k3_profile_wiki_local_green_context_page(tmp_path):
    from user_profile.wiki_store import PAGE_PATHS, WikiStore

    assert "local.green_context" in PAGE_PATHS
    store = WikiStore(root=tmp_path / "wiki")
    profile = {
        "user_id": "u_wave21_test",
        "basic_info": {"region": "beijing"},
        "behavior_profile": {"home_energy_usage": {"city": "北京", "family_size": 3}},
    }
    store._load_profile = lambda uid: profile
    res = store.sync_user("u_wave21_test", profile=profile)
    assert res["ok"] is True
    page = store.read_page("u_wave21_test", "local.green_context")
    assert page is not None
    assert "0.5554" in page["content"]
    assert "0.4883" in page["content"]
    assert "北京绿色生活季" in page["content"]


def test_wave21r2_strips_leaked_deepseek_dsml_markup():
    from agent.tool_dispatcher import _strip_dsml_markup

    leaked = '<｜DSML｜calls><｜DSML｜invoke name="live_search"><｜DSML｜parameter name="q">武汉电价</｜DSML｜parameter></｜DSML｜invoke></｜DSML｜calls>'
    cleaned, had = _strip_dsml_markup(leaked)
    assert had is True
    assert cleaned == ""
    assert "DSML" not in cleaned

    mixed = "武汉一档电价 0.558 元/kWh。<｜DSML｜calls><｜DSML｜invoke name='x'></｜DSML｜invoke></｜DSML｜calls>"
    cleaned2, had2 = _strip_dsml_markup(mixed)
    assert had2 is True
    assert "0.558" in cleaned2
    assert "DSML" not in cleaned2
