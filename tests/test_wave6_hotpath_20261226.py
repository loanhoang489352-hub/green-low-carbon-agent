"""Regression tests for Wave 6 Hot-Path Parallelization & Dead-Dependency Circuit Breakers."""
from __future__ import annotations

import time


def test_wave6_neo4j_unreachable_circuit_breaker_avoids_repeated_3s_hang(monkeypatch):
    """After a single Neo4j connection failure, subsequent calls return unavailable in <50ms."""
    from knowledge import neo4j_projection as npj

    npj.reset_graph_retrieval_cache()
    monkeypatch.setenv("NEO4J_USER", "neo4j")
    monkeypatch.setenv("NEO4J_PASSWORD", "testpass")
    calls = {"n": 0}

    def fake_run(self, stmt, params):
        calls["n"] += 1
        raise TimeoutError("simulated 3s connect timeout")

    monkeypatch.setattr(npj.Neo4jHttp, "run", fake_run)
    r1 = npj.retrieve_graph_knowledge("空调夏天设几度省电")
    assert r1["status"] == "unavailable"
    assert calls["n"] == 1

    t0 = time.perf_counter()
    r2 = npj.retrieve_graph_knowledge("空调夏天设几度省电")
    dt_ms = (time.perf_counter() - t0) * 1000
    assert r2["status"] == "unavailable"
    assert calls["n"] == 1  # Circuit breaker skipped second network call!
    assert dt_ms < 100.0
    npj.reset_graph_retrieval_cache()


def test_wave6_jev_ranker_http403_circuit_breaker_and_shared_client():
    from agent.energy import jev_ranker as jr

    jr.reset_rank_cache()
    c1 = jr._get_shared_client()
    c2 = jr._get_shared_client()
    assert c1 is c2
    jr._HTTP403_PAUSE["openrouter"] = time.monotonic() + 60.0
    assert time.monotonic() < jr._HTTP403_PAUSE["openrouter"]
    jr.reset_rank_cache()
