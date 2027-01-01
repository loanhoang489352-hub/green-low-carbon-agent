"""Comprehensive Enterprise Evolution Verification Suite (2026-12-17).

Covers all 6 upgrade pillars in isolated temp storage with zero prod mutations:
  1. Curated KB v2 + Storage Router + Enterprise Ontology v2
  2. Redis RESP2 Cache + Offload Store + Rolling Summary + CoALA Memory + 3-Way RRF
  3. 2-Layer Retrieval & Generation Evaluation
  4. Win32/POSIX Sandbox v2 + ArtifactSandboxRunner + Security Hardening
  5. Domain Packs (pack.json + DAG + /api/packs) + Green Domain MCP (5 tools over stdio) + asyncio engine
  6. Interactive Travel & Household Energy HTML Reports + If-Then Contract
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import socket
import sys
import threading
import time

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


# ---------- 1. Curated KB + Storage Router + Enterprise Ontology v2 ----------

def test_curated_kb_routing_and_noise_filter():
    from knowledge.storage_router import classify_document, summarize_corpus_routing

    summary = summarize_corpus_routing(ROOT / "knowledge_base")
    counts = summary["counts"]
    assert counts["ontology_reasoning"] >= 4
    assert counts["hybrid"] >= 4
    assert counts["vector_text"] >= 10
    assert counts["skipped_noise"] >= 1

    # Portal mega-dump must be skipped
    noisy = classify_document("增量更新/giant_portal.md", "首页 导航 登录 注册 版权所有 " + ("A" * 70000))
    assert noisy.is_noisy_dump is True
    assert noisy.store_in_vector is False

    # Authoritative curated v2 factor file routes to ontology_reasoning
    ef_path = ROOT / "knowledge_base" / "curated_v2" / "electricity_emission_factors_2023_2024.md"
    ef_dec = classify_document("curated_v2/electricity_emission_factors_2023_2024.md", ef_path.read_text(encoding="utf-8"))
    assert ef_dec.storage_class == "ontology_reasoning"
    assert ef_dec.store_in_neo4j is True
    assert ef_dec.is_noisy_dump is False


def test_enterprise_ontology_v2_graph_and_reasoning():
    from knowledge.enterprise_ontology import (
        build_enterprise_graph,
        lookup_provincial_grid_factor,
        query_ontology_reasoning,
    )

    entities, rels = build_enterprise_graph()
    assert len(entities) >= 120
    assert len(rels) >= 80

    sh = lookup_provincial_grid_factor("上海")
    assert sh["factor_kg_per_kwh"] == pytest.approx(0.5737, rel=1e-4)
    sc = lookup_provincial_grid_factor("成都")
    assert sc["province"] == "四川"
    assert sc["factor_kg_per_kwh"] == pytest.approx(0.1564, rel=1e-4)

    q1 = query_ontology_reasoning("上海峰谷电价与电网排放因子", region="上海", prefer_neo4j=False)
    assert q1["status"] == "ok"
    assert any("0.617" in p["summary"] or "0.5737" in p["summary"] for p in q1["paths"])

    q2 = query_ontology_reasoning("行动阶段遇到家人反对怎么办", stage="行动", barrier="家人反对", prefer_neo4j=False)
    assert any("家人反对" in p["summary"] for p in q2["paths"])


# ---------- 2. Redis RESP + Offload + Rolling Summary + CoALA + 3-Way RRF ----------

def test_redis_resp_client_and_failover():
    from memory.redis_cache import TieredShortTermCache

    # Spin up tiny in-process RESP2 server on ephemeral loopback port
    store = {}
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    port = srv.getsockname()[1]
    srv.listen(5)
    stop = threading.Event()

    def _serve():
        srv.settimeout(0.2)
        while not stop.is_set():
            try:
                conn, _ = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                data = conn.recv(4096).decode("utf-8", errors="ignore")
                lines = [ln for ln in data.split("\r\n") if ln and not ln.startswith(("*", "$"))]
                cmd = (lines[0].upper() if lines else "")
                if cmd == "PING":
                    conn.sendall(b"+PONG\r\n")
                elif cmd == "SETEX" and len(lines) >= 4:
                    store[lines[1]] = lines[3]
                    conn.sendall(b"+OK\r\n")
                elif cmd == "GET" and len(lines) >= 2:
                    v = store.get(lines[1])
                    if v is None:
                        conn.sendall(b"$-1\r\n")
                    else:
                        b = v.encode("utf-8")
                        conn.sendall(f"${len(b)}\r\n".encode("utf-8") + b + b"\r\n")
                elif cmd == "DEL" and len(lines) >= 2:
                    existed = 1 if lines[1] in store else 0
                    store.pop(lines[1], None)
                    conn.sendall(f":{existed}\r\n".encode("utf-8"))
            finally:
                conn.close()

    t = threading.Thread(target=_serve, daemon=True)
    t.start()
    try:
        cache = TieredShortTermCache(redis_url=f"redis://127.0.0.1:{port}/0", namespace="test")
        assert cache.stats()["active_backend"] == "redis_resp"
        assert cache.set_json("sess1", {"turns": 3, "city": "上海"}, ttl_seconds=60)
        assert cache.get_json("sess1") == {"turns": 3, "city": "上海"}
        assert cache.delete("sess1") is True
    finally:
        stop.set()
        srv.close()

    # Fallback when Redis is absent
    local_only = TieredShortTermCache(redis_url="")
    assert local_only.stats()["active_backend"] == "local_lru_ttl"
    local_only.set_json("k1", {"ok": True}, ttl_seconds=30)
    assert local_only.get_json("k1") == {"ok": True}


def test_context_offload_store_and_isolation(tmp_path):
    from memory.offload_store import ContextOffloadStore

    store = ContextOffloadStore(db_path=tmp_path / "offload.db")
    small, ptr0 = store.maybe_offload(user_id="u1", label="short", payload="hello", threshold_chars=500)
    assert ptr0 is None and small == "hello"

    big_payload = "北京2023电力排放因子0.5554。" + ("数据段" * 800)
    handle, ptr = store.maybe_offload(user_id="u1", label="tool:rag", payload=big_payload, threshold_chars=500)
    assert ptr is not None and ptr.offloaded is True
    assert "外挂大内容" in handle and ptr.artifact_id in handle

    # Owner read succeeds
    sl = store.read_slice(user_id="u1", artifact_id=ptr.artifact_id, offset=0, limit=200)
    assert sl["ok"] is True and "0.5554" in sl["content"] and sl["has_more"] is True
    # Cross-account blocked
    denied = store.read_slice(user_id="u2", artifact_id=ptr.artifact_id, offset=0, limit=200)
    assert denied["ok"] is False and denied["error"] == "forbidden_cross_account"


def test_rolling_summary_preserves_assistant_commitments():
    from agent.context_compactor import prepare_history

    history = [
        {"role": "user", "content": "我在上海，不想调高空调温度，保持舒适优先。"},
        {"role": "assistant", "content": "已确认：为您保留舒适优先软降权方案，推荐优先清洗空调滤网并关闭待机插排，并生成 If-Then 执行意图卡。"},
        {"role": "user", "content": "第2轮：家里3口人"},
        {"role": "assistant", "content": "收到，3口人已记入家庭画像。"},
        {"role": "user", "content": "第3轮：月电费300元"},
        {"role": "assistant", "content": "收到，月电费300元。"},
        {"role": "user", "content": "第4轮：看看明天通勤路线"},
        {"role": "assistant", "content": "好的，为您查询地铁方案。"},
        {"role": "user", "content": "之前我们定的节能方案是什么？"},
    ]
    prepared = prepare_history(history, keep_turns=2, budget_tokens=900, query="节能方案 舒适")
    sys_msgs = [m["content"] for m in prepared if m["role"] == "system"]
    assert sys_msgs
    assert "assistant_commitments" in sys_msgs[0]
    assert "舒适优先" in sys_msgs[0]


def test_coala_cognitive_memory_hub(tmp_path):
    from memory.cognitive_memory import CognitiveMemoryHub

    hub = CognitiveMemoryHub(db_path=tmp_path / "cog.db")
    hub.record_episode(
        user_id="u1",
        domain="travel",
        event_type="barrier_adapted",
        summary="周二暴雨自动取消骑行并切换地铁2号线通勤成功",
        importance=0.9,
    )
    hub.upsert_semantic_fact(
        user_id="u1",
        key="household.city",
        field="city",
        value="上海",
        source_ref="conversation:c1",
        confidence=0.95,
    )
    with pytest.raises(ValueError):
        hub.register_procedural_routine(
            user_id="u1", routine_key="bad", domain="travel", rule={"a": 1}, verification_receipt=""
        )
    hub.register_procedural_routine(
        user_id="u1",
        routine_key="travel_rain_guard",
        domain="travel",
        rule={"on_rain": "switch_to_metro"},
        verification_receipt="harness:g1_verified_20261217",
    )
    recalled = hub.recall("u1", "下雨通勤上海怎么走", domain="travel")
    assert recalled["episodic"] and "地铁2号线" in recalled["episodic"][0]["content"]
    assert recalled["semantic"] and any("上海" in x["content"] for x in recalled["semantic"])
    assert recalled["procedural"] and "switch_to_metro" in recalled["procedural"][0]["content"]
    assert "情景记忆" in recalled["prompt_block"] and "语义记忆" in recalled["prompt_block"]


def test_three_way_rrf_retriever_and_evidence_window():
    from evaluation.two_layer_eval import _DeterministicHashEmbedder, _InMemoryVectorStore
    from rag.query_rewriter import rewrite_query
    from rag.retriever import HybridRetriever

    rw = rewrite_query("晚上谷电几毛钱？换新一级冰箱国补多少？")
    assert "峰谷分时电价" in rw.expanded_query
    assert "以旧换新" in rw.expanded_query

    docs = [
        {
            "id": "d1",
            "content": ("背景说明" * 70) + "\n上海居民峰谷分时电价低谷时段22:00-次日06:00约0.367元/kWh。\n",
            "metadata": {"source": "tariff.md", "authority_tier": "A"},
        },
        {
            "id": "d2",
            "content": "日常新闻简讯，提及多个城市天气与一般环保活动。",
            "metadata": {"source": "news.md", "authority_tier": "C"},
        },
    ]
    emb = _DeterministicHashEmbedder()
    vs = _InMemoryVectorStore(docs, emb)
    ret = HybridRetriever(vs, emb, bm25_documents=docs, fusion_mode="rrf", enable_query_rewrite=True)
    hits = ret.retrieve("上海晚上谷电多少钱", top_k=2, min_score=0.0)
    assert hits and hits[0].id == "d1"
    assert ret.last_trace["fusion_mode"] == "rrf"
    # Blind 200-char summary loses 0.367, while query-centered evidence window preserves it!
    assert "0.367" not in hits[0].get_summary(max_length=200)
    assert "0.367" in hits[0].get_evidence_window("上海晚上谷电多少钱", max_length=320)


# ---------- 3. Two-Layer Evaluation Harness ----------

def test_two_layer_eval_ablation_beats_baseline():
    from evaluation.two_layer_eval import run_two_layer_ablation

    res = run_two_layer_ablation(
        kb_root=ROOT / "knowledge_base",
        eval_file=ROOT / "tests" / "eval" / "green_two_layer_eval_v1.json",
    )
    arms = {a["arm"]: a for a in res["arms"]}
    old = arms["legacy_2way_200c_with_kb_v2"]
    new = arms["enterprise_3way_rrf_window_ontology_v2"]
    assert new["retrieval_layer"]["hit_at_5"] == 1.0
    assert new["retrieval_layer"]["evidence_completeness"] > old["retrieval_layer"]["evidence_completeness"]
    assert new["generation_layer"]["boundary_abstention_accuracy"] == 1.0
    assert new["generation_layer"]["scaffold_coverage"] == 1.0


# ---------- 4. Sandbox v2 & Security Hardening ----------

def test_sandbox_v2_and_html_audit():
    from agent.sandbox_runtime import audit_html_artifact, run_isolated_python_calc

    out = run_isolated_python_calc(
        "RESULT['kwh'] = round(PAYLOAD['bill'] / PAYLOAD['price'], 1)\nRESULT['co2'] = round(RESULT['kwh'] * PAYLOAD['factor'], 2)",
        {"bill": 200, "price": 0.4883, "factor": 0.5554},
    )
    assert out["ok"] is True
    assert out["result"]["kwh"] == pytest.approx(409.6, abs=0.2)
    assert out["sandbox"]["policy"] == "artifact_render"

    rejected = run_isolated_python_calc("import subprocess; RESULT['x']=1", {})
    assert rejected["ok"] is False and "sandbox_static_reject" in rejected["error"]

    bad_html = '<!doctype html><html><head></head><body><script src="https://evil.test/x.js"></script></body></html>'
    bad_audit = audit_html_artifact(bad_html)
    assert bad_audit.passed is False
    assert "external_remote_script_blocked" in bad_audit.violations
    assert "missing_csp_meta" in bad_audit.violations


def test_security_hardening_skill_route_and_report_csp():
    from skill_market.loader import MarketSkillAPI

    api = MarketSkillAPI(None, "demo_pkg")
    with pytest.raises(ValueError):
        api.add_route("GET", "/api/x", lambda h: None, auth_required=False)


# ---------- 5. Domain Packs + Green Domain MCP + asyncio Engine ----------

def test_domain_packs_catalog_and_dag_validation():
    from skill_market.packs import DomainPackCatalog, doctor_packs

    cat = DomainPackCatalog()
    packs = cat.list_packs()
    ids = {p["pack_id"] for p in packs}
    assert {"low-carbon-travel-pack", "household-energy-pack", "green-policy-audit-pack"} <= ids
    doc = doctor_packs()
    assert doc["total"] >= 3 and doc["unhealthy"] == 0


def test_green_domain_mcp_server_over_hardened_stdio_client():
    from mcp.client import MCPClient, MCPClientConfig

    cfg = MCPClientConfig(
        name="green_domain_test",
        command=sys.executable,
        args=[str(ROOT / "scripts" / "mcp_green_domain_server.py")],
        cwd=str(ROOT),
        connect_timeout_s=10.0,
        request_timeout_s=10.0,
    )
    client = MCPClient(cfg)
    assert client.connect() is True
    try:
        tools = client.list_tools()
        names = {t.name for t in tools}
        assert {"tariff_calculator", "subsidy_matcher", "carbon_inclusive_estimator", "ics_action_reminder", "ontology_reasoner"} <= names

        def _unwrap(res):
            c = res["content"]
            if isinstance(c, dict) and isinstance(c.get("content"), list):
                c = c["content"]
            if isinstance(c, dict):
                return c
            if isinstance(c, list) and c and isinstance(c[0], dict):
                return json.loads(c[0]["text"])
            return json.loads(str(c))

        r1 = client.call_tool("tariff_calculator", {"city": "上海", "monthly_kwh": 300, "valley_share": 0.45})
        assert r1["success"] is True
        d1 = _unwrap(r1)
        assert d1["province"] == "上海" and d1["tou_recommended"] is True

        r2 = client.call_tool("subsidy_matcher", {"category": "空调", "price_cny": 5000, "energy_grade": "1级"})
        d2 = _unwrap(r2)
        assert d2["eligible"] is True and d2["estimated_subsidy_cny"] == 750.0

        r3 = client.call_tool("ics_action_reminder", {"title": "断电待机", "if_cue": "睡前关主灯", "then_action": "按排插开关"})
        d3 = _unwrap(r3)
        assert "BEGIN:VCALENDAR" in d3["ics_content"]
    finally:
        client.disconnect()


def test_asyncio_concurrent_engine_speedup_and_isolation():
    from agent.async_runtime import AsyncTaskSpec, gather_bounded, run_async_safe

    async def slow_ok(val):
        await asyncio.sleep(0.08)
        return val

    async def boom():
        await asyncio.sleep(0.02)
        raise RuntimeError("isolated failure")

    async def too_slow():
        await asyncio.sleep(0.5)
        return "never"

    tasks = [
        AsyncTaskSpec("t1", lambda: slow_ok(1), timeout_seconds=1.0),
        AsyncTaskSpec("t2", lambda: slow_ok(2), timeout_seconds=1.0),
        AsyncTaskSpec("t3", lambda: slow_ok(3), timeout_seconds=1.0),
        AsyncTaskSpec("t4", boom, timeout_seconds=1.0),
        AsyncTaskSpec("t5", too_slow, timeout_seconds=0.06),
    ]
    report = run_async_safe(gather_bounded(tasks, max_concurrency=5))
    assert report.succeeded == 3 and report.failed == 2
    assert report.by_id()["t4"].status == "error"
    assert report.by_id()["t5"].status == "timeout"
    assert report.parallel_speedup >= 1.5


# ---------- 6. Interactive Travel & Energy HTML Reports + If-Then Contract ----------

def test_interactive_travel_and_energy_html_reports():
    from agent.behavior_closure import select_behavior_scaffold
    from agent.html_reporter import HTMLReporter
    from agent.sandbox_runtime import audit_html_artifact
    from agent.travel_reporter import TravelHTMLReporter

    scaffold = select_behavior_scaffold(
        stage="准备",
        primary_action_id="ac_clean_filter",
        primary_action_title="清洗空调过滤网",
    )
    # Fixed contract: BOTH implementation_intention AND if_then_plan populated!
    assert scaffold["implementation_intention"] is not None
    assert scaffold["if_then_plan"] is not None
    assert scaffold["if_then_plan"]["cue"] and scaffold["if_then_plan"]["action"]

    travel_html, travel_audit = TravelHTMLReporter().render_travel_plan(
        tool_result={
            "request_kind": "route",
            "origin": "陆家嘴",
            "destination": "虹桥火车站",
            "origin_city": "上海",
            "weather": {"description": "多云", "temp_c": 22},
            "recommended": {"type": "地铁", "line": "地铁2号线直达"},
            "routes": [
                {"type": "地铁", "line": "地铁2号线直达", "duration_min": 42, "cost_yuan": 5, "carbon_kg": 0.42, "distance_km": 21},
                {"type": "自驾", "line": "延安高架路", "duration_min": 38, "cost_yuan": 48, "carbon_kg": 3.78, "distance_km": 21},
                {"type": "公交+地铁", "line": "公交985转地铁2号线", "duration_min": 55, "cost_yuan": 6, "carbon_kg": 0.56, "distance_km": 22},
            ],
        },
        behavior_scaffold=scaffold,
        harness_report={"gates": {
            "G1_weather_safety": True, "G2_scoped_constraints": True, "G3_carbon_integrity": True,
            "G4_short_trip_walk": True, "G5_utility_consistency": True, "G6_behavior_scaffold": True,
        }},
        belief_summary={"excluded_targets": ["cycling"], "weights": {"carbon": 0.4, "time": 0.3, "cost": 0.2, "comfort": 0.1}},
    )
    assert travel_audit["passed"] is True
    assert "多属性效用排序" in travel_html
    assert "Gollwitzer If-Then" in travel_html
    assert "上海碳普惠" in travel_html

    energy_html = HTMLReporter().render_energy_plan(
        user_id="u_test_99",
        profile={"city": "上海", "family_size": 3, "monthly_electricity_bill": 280, "appliances": ["ac", "fridge", "water_heater"]},
        profile_sources={"city": "chat_explicit", "family_size": "chat_explicit"},
        plan={
            "id": "plan-ent-001",
            "actions": [
                {"id": "ac_clean_filter", "title": "清洗空调滤网", "category": "electricity", "difficulty": 1, "estimated_saving_cny": 120, "estimated_saving_co2_kg": 90, "source_ref": "GB 21455", "quantified": True},
                {"id": "ac_temp_up_1c", "title": "空调温度上调1℃", "category": "electricity", "difficulty": 2, "estimated_saving_cny": 180, "estimated_saving_co2_kg": 140, "source_ref": "GB 21455", "quantified": True},
            ],
        },
        behavior_scaffold=scaffold,
    )
    energy_audit = audit_html_artifact(energy_html)
    assert energy_audit.passed is True
    assert "utility_v2" in energy_html
    assert "0.5737" in energy_html
    assert "Gollwitzer If-Then" in energy_html
    assert "15%以旧换新补贴" in energy_html
